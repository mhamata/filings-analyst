#!/usr/bin/env python3
"""Capture exact reference outputs (fa-ingest-golden-v1) for the Python ingest stages.

Every pure ingest stage gets a reference output computed by the CURRENT Python
code on cached SEC bytes, so neither a Python change nor the Rust port
(rust/fa-ingest, phase 5) can silently change what a filing parses, splits or
chunks into. The database is not the reference for parse and chunk output: the
stored rows drifted from today's parser (docs/rust/INGEST-INVENTORY.md finding 1),
so drift against the stored rows is reported separately (--drift).

Usage (from the repository root):

    python scripts/capture_ingest_golden.py                 # tier S: rewrite tests/golden/ingest/*.json
    python scripts/capture_ingest_golden.py --check         # exit 1 naming each group that differs
    python scripts/capture_ingest_golden.py --groups chunking,chunking_edge
    python scripts/capture_ingest_golden.py --corpus        # re-record heading_diff queries (read-only)
    python scripts/capture_ingest_golden.py --corpus --refresh-inputs   # re-read tier S sources from the cache
    python scripts/capture_ingest_golden.py --tier M [--check] [--corpus] [--drift OUT.json]
    python scripts/capture_ingest_golden.py --dump DIR      # also write full text, sections and chunks per document

Tiers:
  S  committed in tests/golden/ingest/: inputs gzip-compressed under inputs/,
     outputs in one JSON file per group. Replays offline (no database, no cache).
  M  local: the 20 benchmark issuers' companyfacts, submissions, 8-K index files,
     ingested documents and 10-K risk-heading comparisons. Only the manifest
     (url sha256, content sha256, output digests) is committed, as
     tests/golden/ingest/manifest-tier-m.json. Needs the EDGAR cache, and for
     heading_diff either --corpus or a previous --corpus run's local export.

Every stage goes through the real Python function: facts.load_companyfacts with
a capturing cursor, ingest.register_filings with register_filing captured,
EdgarClient's own parsing and selection code over cached bytes, parse,
ingest.fiscal_label_for, chunking.SectionAwareSplitter, and
api.services.changes.changes_view over recorded query results. Nothing is
reimplemented except the database's own `on conflict do nothing` (first
occurrence wins on the facts unique key), which turns the emitted fact rows into
the rows a fresh table keeps.

The EDGAR cache is read only: bodies and .meta.json sidecars are opened for
reading, no .lock file is created, nothing is quarantined, nothing is fetched.

--check compares every line except the provenance lines "python",
"source_commit" and "libraries".
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import contextlib
import dataclasses
from datetime import date, datetime, timedelta
from decimal import Decimal
import fnmatch
import functools
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from types import SimpleNamespace
from typing import Any, Callable
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fa import facts, ingest, parse  # noqa: E402
from fa.chunking import SectionAwareSplitter  # noqa: E402
from fa.config import settings  # noqa: E402
from fa.edgar_client import SEC_DATA, SEC_WWW, EdgarClient  # noqa: E402

SCHEMA = "fa-ingest-golden-v1"
GENERATED_BY = "scripts/capture_ingest_golden.py"
GOLDEN_DIR = ROOT / "tests" / "golden" / "ingest"
INPUT_DIR = GOLDEN_DIR / "inputs"
SOURCES_FILE = INPUT_DIR / "sources.json"
LOCAL_DIR = GOLDEN_DIR / "local"  # tier M exports; ignored by tests/golden/ingest/.gitignore
MANIFEST_M = GOLDEN_DIR / "manifest-tier-m.json"

CAPTURED_PATHS = ("fa/edgar_client.py", "fa/facts.py", "fa/ingest.py", "fa/parse.py", "fa/chunking.py",
                  "fa/config.py", "fa/deltas.py", "fa/session_memory.py", "api/services/changes.py",
                  "api/services/documents.py", "api/change_schemas.py", "api/workspace_schemas.py",
                  "scripts/capture_ingest_golden.py")
METADATA_KEYS = ("python", "source_commit", "libraries")

# Splitter configuration the ingest uses (fa/config.py defaults). The capture
# refuses to run when the environment overrides them, so a golden never
# silently records a non-production chunk size.
SPLITTER = {"child_tokens": 350, "overlap_tokens": 50, "parent_tokens": 1500}

# Facts unique key (sql: unique nulls not distinct) as positions in the
# load_companyfacts row tuple (cik, taxonomy, concept, unit, val, start, end,
# fy, fp, frame, form, filed, accession).
FACT_COLUMNS = ("cik", "taxonomy", "concept", "unit", "val", "start", "end", "fy", "fp", "frame", "form", "filed",
                "accn")
FACT_KEY = (0, 1, 2, 3, 5, 6, 12)

# --------------------------------------------------------------- tier S picks --
# Chosen 2026-10-15 from the 20 benchmark issuers' ingested documents
# (docs/rust/INGEST-INVENTORY.md 5.3): 2 small ex99, 1 large ex99, 2 10-Q,
# 2 10-K (one over 4 MB) and a small 10-K/A. full=True keeps full text outputs.
# MU's 10-K is one of the 2 of 47 benchmark 10-Ks that current Python labels
# with a fiscal year, so the FY branch of fiscal_label_for is pinned offline.
TIER_S_DOCUMENTS = (
    ("0001628280-24-041816", "ex991.htm", True),                       # TSLA 8-K ex99, 11 KB
    ("0001783879-22-000219", "ex991606a_crfnx2022q3xfi.htm", True),    # HOOD 8-K ex99, 28 KB
    ("0001193125-26-380542", "gold-ex99_1.htm", False),                # GOLD 8-K ex99, 2.7 MB
    ("0000320193-26-000006", "aapl-20251227.htm", False),              # AAPL 10-Q, 0.8 MB
    ("0001628280-25-047240", "meta-20250930.htm", False),              # META 10-Q, 1.8 MB
    ("0000723125-25-000028", "mu-20250828.htm", False),                # MU 10-K, 2.4 MB, labelled FY2025
    ("0000037996-26-000015", "f-20251231.htm", False),                 # F 10-K, 5.3 MB
    ("0000886982-24-000012", "gs-20231231.htm", True),                 # GS 10-K/A, 0.1 MB
)
TIER_S_COMPANYFACTS = (("XOM", True), ("HOOD", False))  # (ticker, full rows)
TIER_S_SUBMISSIONS = ("XOM", "HOOD")                     # XOM: base only; HOOD: base plus one page
SUBMISSIONS_SINCE = (None, "2021-10-15")
# Real index.json files: the three tier S press releases' 8-Ks plus four per
# outcome observed across all 10,266 cached index files (ex99-1 name, other
# ex99 name, quarterly "qNfyNNpr" name, no exhibit).
TIER_S_INDEX_URLS = (
    "https://www.sec.gov/Archives/edgar/data/1001250/000100125023000110/index.json",
    "https://www.sec.gov/Archives/edgar/data/1097864/000114036125017228/index.json",
    "https://www.sec.gov/Archives/edgar/data/1262039/000126203924000006/index.json",
    "https://www.sec.gov/Archives/edgar/data/1067983/000119312525172579/index.json",
    "https://www.sec.gov/Archives/edgar/data/1674101/000162828025005006/index.json",
    "https://www.sec.gov/Archives/edgar/data/872589/000180422022000013/index.json",
    "https://www.sec.gov/Archives/edgar/data/849399/000084939922000010/index.json",
    "https://www.sec.gov/Archives/edgar/data/38777/000003877725000133/index.json",
    "https://www.sec.gov/Archives/edgar/data/1045810/000104581025000228/index.json",
    "https://www.sec.gov/Archives/edgar/data/766704/000076670425000037/index.json",
    "https://www.sec.gov/Archives/edgar/data/1964738/000196473826000005/index.json",
    "https://www.sec.gov/Archives/edgar/data/820027/000162828024017118/index.json",
    "https://www.sec.gov/Archives/edgar/data/1004980/000100498025000085/index.json",
)
# (ticker, selected accession): latest pair, an older selected pair, the oldest
# 10-K (no prior: insufficient_filings), and a second issuer.
TIER_S_HEADING_DIFF = (("AAPL", None), ("AAPL", "0000320193-24-000123"), ("AAPL", "0000320193-21-000105"),
                       ("F", None))
# (ticker, selected accession, form, item) for the scopes slice 5.3 added: 10-K Item 7 (latest, selected,
# second issuer) and 10-Q Part II Item 1A against the previous risk-factor disclosure: latest, an updates-only
# 10-Q against its 10-K, a nearer reference-only 10-Q passed over (COF), quarter against quarter (A),
# no_headings (KO), insufficient_filings (COF 2021) and missing_section (F).
TIER_S_HEADING_SCOPES = (("AAPL", None, "10-K", "7"), ("AAPL", "0000320193-24-000123", "10-K", "7"),
                         ("F", None, "10-K", "7"), ("AAPL", None, "10-Q", "1A"),
                         ("AAPL", "0000320193-25-000008", "10-Q", "1A"), ("COF", "0000927628-25-000247", "10-Q", "1A"),
                         ("A", "0001090872-25-000021", "10-Q", "1A"), ("KO", None, "10-Q", "1A"),
                         ("COF", "0000927628-21-000309", "10-Q", "1A"), ("F", None, "10-Q", "1A"))

TIER_M_TICKERS = ("AAPL", "AMZN", "DHI", "F", "GOLD", "GOOGL", "GS", "HD", "HOOD", "HPE", "JNJ", "JPM", "LOW",
                  "LULU", "META", "MSFT", "MU", "NVDA", "TSLA", "XOM")

GROUPS = ("facts_flatten", "submissions_filings", "press_release_pick", "html_to_text", "split_sections",
          "fiscal_label", "chunking", "chunking_edge", "heading_diff", "heading_diff_scopes")
TIER_M_GROUPS = tuple(group for group in GROUPS if group not in ("chunking_edge", "heading_diff_scopes"))


class GoldenError(Exception):
    """The capture cannot produce a faithful golden case."""


# ------------------------------------------------------------------ codec --

def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def digest(value) -> str:
    """sha256 of the compact JSON (dumps) of a value: the rule for every *_sha256 over records."""
    return sha256_text(dumps(value))


def rows_digest(rows: list[list]) -> str:
    """sha256 over one compact JSON array per row, each followed by a newline."""
    hasher = hashlib.sha256()
    for row in rows:
        hasher.update((dumps(row) + "\n").encode("utf-8"))
    return hasher.hexdigest()


def encode_db(value):
    """psycopg value -> JSON with $date/$datetime/$decimal tags (recorded query rows)."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, datetime):
        return {"$datetime": value.isoformat()}
    if isinstance(value, date):
        return {"$date": value.isoformat()}
    if isinstance(value, Decimal):
        return {"$decimal": str(value)}
    if isinstance(value, (list, tuple)):
        return [encode_db(item) for item in value]
    if isinstance(value, dict):
        return {key: encode_db(item) for key, item in value.items()}
    raise GoldenError(f"no recorded-row encoding for {type(value).__name__}")


def decode_db(value):
    if isinstance(value, list):
        return [decode_db(item) for item in value]
    if isinstance(value, dict):
        if len(value) == 1:
            ((key, item),) = value.items()
            if key == "$date":
                return date.fromisoformat(item)
            if key == "$datetime":
                return datetime.fromisoformat(item)
            if key == "$decimal":
                return Decimal(item)
        return {key: decode_db(item) for key, item in value.items()}
    return value


def write_gz(path: Path, data: bytes) -> None:
    """Deterministic gzip (mtime 0). An existing file with the same content is kept byte for byte."""
    if path.exists() and gzip.decompress(path.read_bytes()) == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(data, compresslevel=9, mtime=0))


def read_gz(path: Path) -> bytes:
    return gzip.decompress(path.read_bytes())


# ------------------------------------------------------------ cache access --

def main_checkout() -> Path:
    """The main checkout (worktrees share its git common dir)."""
    try:
        common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=ROOT,
                                capture_output=True, text=True, check=True).stdout.strip()
        return Path(common).parent
    except (OSError, subprocess.CalledProcessError):
        return ROOT


def default_cache_dir() -> Path:
    return main_checkout() / ".cache" / "edgar"


def url_sha256(url: str) -> str:
    return sha256_text(url)


def read_cache(cache_dir: Path, url: str) -> bytes:
    """One cached body, verified like EdgarClient._read_cache, opened read-only.

    No lock file is created and nothing is quarantined: an entry that fails
    verification stops the capture instead.
    """
    name = url_sha256(url)
    body = cache_dir / name
    if not body.is_file():
        raise GoldenError(f"not in the EDGAR cache: {url}")
    content = body.read_bytes()
    sidecar = cache_dir / f"{name}.meta.json"
    if sidecar.is_file():
        metadata = json.loads(sidecar.read_text(encoding="utf-8"))
        if (not isinstance(metadata, dict) or metadata.get("url") != url or metadata.get("status") != 200
                or metadata.get("sha256") != sha256_bytes(content)
                or not isinstance(metadata.get("fetched_at"), str)):
            raise GoldenError(f"cache entry fails EdgarClient verification (it would be quarantined): {url}")
    return content


class OfflineEdgarClient(EdgarClient):
    """EdgarClient's own JSON, filing, exhibit and document code over a fixed URL -> bytes source.

    Every cached entry counts as fresh (no TTL refetch). The network, cache
    writes, lock files and quarantine are unreachable: they raise.
    """

    def __init__(self, source: Callable[[str], bytes]):  # noqa: D107 - no super(): no session, no cache dir
        self._source = source
        self.cache = Path("/nonexistent/fa-ingest-golden-offline-cache")

    def get(self, url: str, ttl_seconds: int | None = None, retries: int = 4) -> bytes:
        return self._source(url)

    @staticmethod
    def _cache_lock(path):
        raise GoldenError(f"offline client never locks a cache file ({path.name})")

    def _quarantine_cache(self, path):
        raise GoldenError(f"offline client never quarantines a cache file ({path.name})")

    def _write_cache(self, *args, **kwargs):
        raise GoldenError("offline client never writes the cache")


def companyfacts_url(cik: int) -> str:
    return f"{SEC_DATA}/api/xbrl/companyfacts/CIK{int(cik):010d}.json"


def submissions_url(cik: int) -> str:
    return f"{SEC_DATA}/submissions/CIK{int(cik):010d}.json"


def submissions_page_urls(base: bytes) -> list[str]:
    return [f"{SEC_DATA}/submissions/{page['name']}" for page in json.loads(base)["filings"].get("files", [])]


def index_url(cik: int, accession: str) -> str:
    return f"{SEC_WWW}/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/index.json"


def index_identity(url: str) -> tuple[int, str]:
    parts = url.split("/")
    folder = parts[-2]
    return int(parts[-3]), f"{folder[:10]}-{folder[10:12]}-{folder[12:]}"


# ---------------------------------------------------------- stage runners --

class _CapturingCursor:
    def __init__(self, sink: list):
        self._sink = sink
        self.rowcount = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def executemany(self, sql, rows):
        self._sink.extend(rows)


class _CapturingConnection:
    """Stands in for psycopg in load_companyfacts / register_filings: captures, never writes."""

    def __init__(self):
        self.rows: list[tuple] = []

    def cursor(self):
        return _CapturingCursor(self.rows)

    def commit(self):
        pass

    def execute(self, *args, **kwargs):
        raise GoldenError("the stage issued SQL the capture does not stand in for")


def flatten_companyfacts(client: EdgarClient, cik: int) -> list[tuple]:
    """facts.load_companyfacts' executemany rows, in order (the real function, captured)."""
    connection = _CapturingConnection()
    inserted = facts.load_companyfacts(connection, client, cik)
    if inserted != 0:
        raise GoldenError("capturing cursor reported inserted rows")
    return connection.rows


def written_fact_rows(rows: list[tuple]) -> list[tuple]:
    """The rows `on conflict do nothing` keeps in an empty table: first occurrence per unique key."""
    seen: set[tuple] = set()
    kept = []
    for row in rows:
        key = tuple(row[index] for index in FACT_KEY)
        if key not in seen:
            seen.add(key)
            kept.append(row)
    return kept


def payload_fact_count(payload: bytes) -> int:
    data = json.loads(payload)
    return sum(len(values) for concepts in data.get("facts", {}).values() for body in concepts.values()
               for values in body.get("units", {}).values())


def facts_result(payload: bytes, rows: list[tuple], *, full: bool, per_concept: bool) -> dict:
    written = written_fact_rows(rows)
    total = payload_fact_count(payload)
    result = {"facts_in_payload": total, "skipped": total - len(rows),
              "emitted": len(rows), "emitted_sha256": rows_digest([list(row) for row in rows]),
              "written": len(written), "written_sha256": rows_digest([list(row) for row in written])}
    if per_concept:
        concepts: dict[tuple, dict] = {}
        for row in rows:
            entry = concepts.setdefault((row[1], row[2]), {"emitted": 0, "written": []})
            entry["emitted"] += 1
        for row in written:
            concepts[(row[1], row[2])]["written"].append(list(row))
        result["concepts"] = [{"taxonomy": taxonomy, "concept": concept, "emitted": entry["emitted"],
                               "written": len(entry["written"]), "written_sha256": rows_digest(entry["written"])}
                              for (taxonomy, concept), entry in concepts.items()]
    if full:
        result["emitted_rows"] = [list(row) for row in rows]
    return result


class _NoSqlConnection(_CapturingConnection):
    pass


def encode_filing(filing: dict) -> dict:
    value = filing.get("acceptance_datetime")
    return {**filing, "acceptance_datetime": value.isoformat() if value is not None else None}


def run_submissions(client: EdgarClient, cik: int, since: str | None) -> tuple[list[dict], list[str]]:
    """iter_filings output, and the accessions register_filings would register (the 8-K 2.02 rule)."""
    filings = [encode_filing(filing) for filing in client.iter_filings(cik, ingest.INGEST_FORMS, since=since)]
    registered: list[str] = []

    def capture(_connection, _cik, filing):
        registered.append(filing["accession"])
        return False  # nothing inserted, so no corpus version is advanced

    with mock.patch.object(ingest, "register_filing", capture):
        if ingest.register_filings(_NoSqlConnection(), client, cik, since) != 0:
            raise GoldenError("register_filings reported registrations under capture")
    return filings, registered


@dataclasses.dataclass(frozen=True)
class DocSource:
    key: str
    url: str
    cik: int
    ticker: str
    company: str
    fiscal_year_end: str | None
    accession: str
    filename: str
    doc_type: str
    form: str
    filing_date: str
    report_date: str | None
    full: bool = False

    def describe(self) -> dict:
        return {key: value for key, value in dataclasses.asdict(self).items()}


def doc_key(accession: str, filename: str) -> str:
    return f"{accession}_{filename}"


def doc_html(client: EdgarClient, doc: DocSource) -> str:
    return client.document(doc.cik, doc.accession, doc.filename)


def doc_sections(doc: DocSource, text: str) -> list:
    # The branch ingest_filing takes (fa/ingest.py): press releases by heading, filings by Item.
    return parse.split_press_release(text) if doc.doc_type == "ex99" else parse.split_items(text, doc.form)


def doc_fiscal_label(doc: DocSource, html: str, *, form: str | None = None, report_date=None,
                     cik: int | None = None) -> str | None:
    report = report_date if report_date is not None else (
        date.fromisoformat(doc.report_date) if doc.report_date else None)
    return ingest.fiscal_label_for(form or doc.form, report, doc.fiscal_year_end, source_html=html,
                                   cik=doc.cik if cik is None else cik)


@functools.cache
def splitter() -> SectionAwareSplitter:
    configured = {"child_tokens": settings.child_chunk_tokens, "overlap_tokens": settings.child_overlap_tokens,
                  "parent_tokens": settings.parent_window_tokens}
    if configured != SPLITTER:
        raise GoldenError(f"chunk settings are overridden in this environment: {configured}")
    return SectionAwareSplitter(**SPLITTER)


CHUNK_FIELDS = ("ordinal", "section_label", "section_title", "subsection", "parent_start", "parent_end",
                "token_count", "header")


def doc_chunks(doc: DocSource, sections: list, label: str | None) -> list[dict]:
    documents = splitter().split_filing(sections, company=doc.company, form=doc.form, report_date=doc.report_date,
                                        filing_date=doc.filing_date, fiscal_label=label)
    return [{**{field: item.metadata[field] for field in CHUNK_FIELDS}, "content": item.page_content}
            for item in documents]


def chunk_summary(chunk: dict, full: bool) -> dict:
    summary = {field: chunk[field] for field in CHUNK_FIELDS}
    summary.update(chars=len(chunk["content"]), sha256=sha256_text(chunk["content"]))
    if full:
        summary["content"] = chunk["content"]
    return summary


def section_full(section) -> dict:
    return {"label": section.label, "title": section.title, "ordinal": section.ordinal, "text": section.text}


def section_records(text: str, sections: list, full: bool) -> list[dict]:
    """Per section: identity, offsets of its text inside the input text (code points and UTF-8 bytes), digest."""
    records = []
    cursor = 0
    for section in sections:
        start = text.find(section.text, cursor)
        record = {"label": section.label, "title": section.title, "ordinal": section.ordinal}
        if start < 0:
            record.update(start=None, end=None, byte_start=None, byte_end=None)
            full_text = True
        else:
            end = start + len(section.text)
            byte_start = len(text[:start].encode("utf-8"))
            record.update(start=start, end=end, byte_start=byte_start,
                          byte_end=byte_start + len(section.text.encode("utf-8")))
            cursor = end
            full_text = full
        record.update(chars=len(section.text), sha256=sha256_text(section.text))
        if full_text:
            record["text"] = section.text
        records.append(record)
    return records


def text_summary(text: str, full: bool) -> dict:
    summary = {"chars": len(text), "utf8_bytes": len(text.encode("utf-8")), "lines": text.count("\n") + 1,
               "sha256": sha256_text(text)}
    if full:
        summary["text"] = text
    return summary


# ------------------------------------------------------------ heading diff --

def _fingerprint(sql: str) -> str:
    return sha256_text(" ".join(sql.split()))[:16]


class _RowsCursor:
    def __init__(self, rows: list[dict]):
        self._rows = rows

    def fetchall(self):
        return self._rows


class RecordingConnection:
    """A read-only psycopg connection whose every query result is recorded (and returned as recorded)."""

    def __init__(self, real):
        self.real = real
        self.calls: list[dict] = []

    def execute(self, sql, parameters=()):
        cursor = self.real.execute(sql, parameters)
        names = [column.name for column in cursor.description]
        rows = [dict(zip(names, row)) for row in cursor.fetchall()]
        call = {"sql": _fingerprint(sql), "params": encode_db(list(parameters)), "rows": encode_db(rows)}
        self.calls.append(call)
        return _RowsCursor(decode_db(call["rows"]))


class ReplayConnection:
    """Answers the same queries, in the same order, from recorded rows."""

    def __init__(self, calls: list[dict]):
        self.calls = calls
        self.position = 0

    def execute(self, sql, parameters=()):
        if self.position >= len(self.calls):
            raise GoldenError("heading_diff issued more queries than were recorded")
        call = self.calls[self.position]
        self.position += 1
        if call["sql"] != _fingerprint(sql) or call["params"] != encode_db(list(parameters)):
            raise GoldenError(f"heading_diff query {self.position} differs from the recording "
                              f"(re-record with --corpus)")
        return _RowsCursor(decode_db(call["rows"]))


def run_changes(ticker: str, accession: str | None, connection, form: str = "10-K", item: str = "1A",
                engine_inputs: list | None = None) -> dict:
    """api.services.changes.changes_view on a live (non-demo) runtime, over the given connection.

    The Python engine (build_changes) answers whatever FA_DIFF says; ``engine_inputs``
    collects the engine input it was given (``ChangesInput.to_json()``).
    """
    from api import runtime
    from api.services import changes, documents

    @contextlib.contextmanager
    def fake_connection():
        yield connection

    def python_engine(data):
        if engine_inputs is not None:
            engine_inputs.append(data.to_json())
        return changes.build_changes(data)

    status = SimpleNamespace(effective_mode=runtime.AppMode.LIVE)
    with mock.patch.object(documents, "_connection", fake_connection), \
            mock.patch.object(runtime, "runtime_status", lambda: status), \
            mock.patch.object(runtime, "require_live_backend", lambda *args, **kwargs: None), \
            mock.patch.object(changes, "run_engine", python_engine):
        result = changes.changes_view(ticker, accession=accession, form=form, item=item)
    if isinstance(connection, ReplayConnection) and connection.position != len(connection.calls):
        raise GoldenError("heading_diff issued fewer queries than were recorded (re-record with --corpus)")
    return result.model_dump(mode="json")


def record_changes(conn, ticker: str, accession: str | None) -> tuple[list[dict], dict]:
    recorder = RecordingConnection(conn)
    result = run_changes(ticker, accession, recorder)
    replayed = run_changes(ticker, accession, ReplayConnection(recorder.calls))
    if replayed != result:
        raise GoldenError(f"heading_diff {ticker} {accession}: replay of the recorded rows differs from the live run")
    return recorder.calls, result


def heading_case_tag(ticker: str, accession: str | None) -> str:
    return f"{ticker}_{accession or 'latest'}"


def changes_digest(result: dict) -> dict:
    return {"reason": result["reason"], "counts": result["counts"], "rows": len(result["rows"]),
            "latest": (result["latest"] or {}).get("accession"), "prior": (result["prior"] or {}).get("accession"),
            "sha256": digest(result)}


# ------------------------------------------------------------- corpus I/O --

def corpus_connection(env_file: Path | None):
    """A read-only connection to the local corpus copy. Never prints the URL."""
    from urllib.parse import urlparse

    from dotenv import dotenv_values
    import psycopg

    path = env_file or next((candidate for candidate in (ROOT / ".env", main_checkout() / ".env")
                             if candidate.is_file()), None)
    url = (dotenv_values(path).get("DATABASE_URL") if path else None) or os.environ.get("DATABASE_URL")
    if not url:
        raise GoldenError("DATABASE_URL is not set in the main checkout's .env")
    if urlparse(url).hostname not in ("127.0.0.1", "localhost", "::1"):
        raise GoldenError("--corpus reads only the local corpus copy; DATABASE_URL is not a local host")
    return psycopg.connect(url, options="-c default_transaction_read_only=on", connect_timeout=10)


def corpus_snapshot(conn) -> dict:
    counts = {table: conn.execute(f"select count(*) from {table}").fetchone()[0]  # noqa: S608 - fixed names
              for table in ("companies", "documents", "filings")}
    counts["max_filing_date"] = conn.execute("select max(filing_date) from filings").fetchone()[0].isoformat()
    return counts


def company_rows(conn, tickers) -> list[dict]:
    rows = conn.execute("""select ticker, cik, name, fiscal_year_end from companies
                           where ticker = any(%s) order by ticker""", (list(tickers),)).fetchall()
    return [{"ticker": row[0], "cik": int(row[1]), "company": row[2], "fiscal_year_end": row[3]} for row in rows]


DOCUMENT_SQL = """
    select co.ticker, co.cik, co.name, co.fiscal_year_end, d.accession, d.filename, d.doc_type, d.url,
           f.form, f.filing_date, f.report_date, d.id, d.content_sha256
    from documents d join filings f on f.accession = d.accession join companies co on co.cik = f.cik
    where {where}
    order by co.ticker, f.filing_date, d.accession, d.filename"""


def document_rows(conn, where: str, params) -> list[tuple[DocSource, dict]]:
    out = []
    for row in conn.execute(DOCUMENT_SQL.format(where=where), params).fetchall():
        doc = DocSource(key=doc_key(row[4], row[5]), url=row[7], cik=int(row[1]), ticker=row[0], company=row[2],
                        fiscal_year_end=row[3], accession=row[4], filename=row[5], doc_type=row[6], form=row[8],
                        filing_date=row[9].isoformat(), report_date=row[10].isoformat() if row[10] else None)
        out.append((doc, {"document_id": int(row[11]), "stored_content_sha256": row[12]}))
    return out


# ------------------------------------------------------------------ groups --

@dataclasses.dataclass
class Group:
    name: str
    inputs: Any
    cases: list[dict]


def case(case_id: str, fn: str, args: dict, result=None, error: str | None = None) -> dict:
    return {"id": case_id, "fn": fn, "args": args, "result": result, "error": error}


def blob_path(url: str) -> Path:
    return INPUT_DIR / "blobs" / f"{url_sha256(url)}.gz"


def text_path(key: str) -> Path:
    return INPUT_DIR / "text" / f"{key}.txt.gz"


def heading_path(tag: str) -> Path:
    return INPUT_DIR / "heading_diff" / f"{tag}.json.gz"


class TierS:
    """Tier S sources (inputs/sources.json) and the committed blobs behind them."""

    def __init__(self, sources: dict):
        self.sources = sources
        self.blobs = {entry["url"]: entry for entry in sources["blobs"]}
        self.documents = [DocSource(**entry) for entry in sources["documents"]]
        self.companies = {entry["ticker"]: entry for entry in sources["companies"]}

    @classmethod
    def load(cls) -> "TierS":
        if not SOURCES_FILE.exists():
            raise GoldenError(f"{SOURCES_FILE.relative_to(ROOT)} is missing; run with --corpus --refresh-inputs")
        return cls(json.loads(SOURCES_FILE.read_text()))

    @functools.cache
    def blob(self, url: str) -> bytes:
        entry = self.blobs.get(url)
        if entry is None:
            raise GoldenError(f"tier S has no recorded input for {url}")
        content = read_gz(ROOT / entry["blob"])
        if sha256_bytes(content) != entry["content_sha256"]:
            raise GoldenError(f"committed input {entry['blob']} does not match its recorded sha256")
        return content

    def client(self) -> OfflineEdgarClient:
        return OfflineEdgarClient(self.blob)

    def blob_inputs(self, urls) -> list[dict]:
        return [self.blobs[url] for url in urls]


def refresh_tier_s_inputs(conn, cache_dir: Path) -> None:
    """Re-read every tier S source from the EDGAR cache (read-only) and its metadata from the corpus."""
    pairs = [(accession, filename) for accession, filename, _full in TIER_S_DOCUMENTS]
    found = {(doc.accession, doc.filename): doc for doc, _ in document_rows(
        conn, "(d.accession, d.filename) in (select * from unnest(%s::text[], %s::text[]))",
        ([accession for accession, _ in pairs], [filename for _, filename in pairs]))}
    documents = []
    for accession, filename, full in TIER_S_DOCUMENTS:
        if (accession, filename) not in found:
            raise GoldenError(f"tier S document {accession} {filename} is not in the corpus")
        documents.append(dataclasses.replace(found[(accession, filename)], full=full))
    tickers = sorted({ticker for ticker, _ in TIER_S_COMPANYFACTS} | set(TIER_S_SUBMISSIONS)
                     | {doc.ticker for doc in documents})
    companies = company_rows(conn, tickers)
    by_ticker = {entry["ticker"]: entry for entry in companies}
    urls = [doc.url for doc in documents]
    urls += [companyfacts_url(by_ticker[ticker]["cik"]) for ticker, _ in TIER_S_COMPANYFACTS]
    for ticker in TIER_S_SUBMISSIONS:
        base = submissions_url(by_ticker[ticker]["cik"])
        urls += [base, *submissions_page_urls(read_cache(cache_dir, base))]
    index_urls = [index_url(doc.cik, doc.accession) for doc in documents if doc.doc_type == "ex99"]
    urls += index_urls + [url for url in TIER_S_INDEX_URLS if url not in index_urls]
    blobs = []
    for url in urls:
        content = read_cache(cache_dir, url)
        write_gz(blob_path(url), content)
        blobs.append({"url": url, "url_sha256": url_sha256(url), "content_sha256": sha256_bytes(content),
                      "bytes": len(content), "blob": str(blob_path(url).relative_to(ROOT))})
    # Generated inputs no source refers to any more are removed (they are outputs of this script).
    keep_blobs = {blob_path(url).name for url in urls}
    keep_texts = {text_path(doc.key).name for doc in documents}
    for stale in [*(INPUT_DIR / "blobs").glob("*.gz"), *(INPUT_DIR / "text").glob("*.gz")]:
        if stale.name not in (keep_blobs if stale.parent.name == "blobs" else keep_texts):
            stale.unlink()
    sources = {"schema": SCHEMA, "note": "tier S sources: SEC bytes from the EDGAR cache, metadata from the corpus",
               "companies": companies, "documents": [doc.describe() for doc in documents], "blobs": blobs}
    SOURCES_FILE.parent.mkdir(parents=True, exist_ok=True)
    SOURCES_FILE.write_text(json.dumps(sources, ensure_ascii=False, indent=1) + "\n")


def build_facts(tier: TierS) -> Group:
    client = tier.client()
    cases, inputs = [], []
    for ticker, full in TIER_S_COMPANYFACTS:
        cik = tier.companies[ticker]["cik"]
        url = companyfacts_url(cik)
        inputs.append({"ticker": ticker, "cik": cik, **tier.blobs[url]})
        rows = flatten_companyfacts(client, cik)
        result = facts_result(tier.blob(url), rows, full=full, per_concept=True)
        cases.append(case(f"facts_flatten/{ticker.lower()}", "fa.facts.load_companyfacts",
                          {"cik": cik, "source": url}, result))
    synthetic = SYNTHETIC_COMPANYFACTS.encode("utf-8")
    rows = flatten_companyfacts(OfflineEdgarClient({companyfacts_url(1): synthetic}.__getitem__), 1)
    cases.append(case("facts_flatten/synthetic-edges", "fa.facts.load_companyfacts",
                      {"cik": 1, "payload_text": SYNTHETIC_COMPANYFACTS},
                      facts_result(synthetic, rows, full=True, per_concept=True)))
    return Group("facts_flatten", {"columns": FACT_COLUMNS, "unique_key": [FACT_COLUMNS[i] for i in FACT_KEY],
                                   "sources": inputs}, cases)


# Raw JSON text (number spellings matter): a duplicate unique key with a
# different value (the first row is the one written), duplicates whose key has
# a null accession and a null start (nulls not distinct), skipped facts (null
# val, empty or missing end), exponent and long float spellings, -0.0, and an
# integer beyond 64 bits.
SYNTHETIC_COMPANYFACTS = """{"cik":1,"entityName":"Synthetic Edge Corp","facts":{
"dei":{"EntityCommonStockSharesOutstanding":{"label":"Shares","units":{"shares":[
 {"end":"2026-06-30","val":1000000000,"accn":"0000000001-26-000001","fy":2026,"fp":"Q2","form":"10-Q","filed":"2026-07-30","frame":"CY2026Q2I"},
 {"end":"2026-06-30","val":1000000001,"accn":"0000000001-26-000001","fy":2026,"fp":"Q2","form":"10-Q","filed":"2026-07-30"},
 {"end":"2026-06-30","val":7},
 {"end":"2026-06-30","val":8}]}}},
"us-gaap":{"Revenues":{"label":"Revenues","units":{"USD":[
 {"start":"2026-01-01","end":"2026-03-31","val":1.5E7,"accn":"0000000001-26-000002","fy":2026,"fp":"Q1","form":"10-Q","filed":"2026-04-30","frame":"CY2026Q1"},
 {"start":"2026-01-01","end":"2026-03-31","val":15000000,"accn":"0000000001-26-000003","fy":2026,"fp":"Q1","form":"10-Q/A","filed":"2026-05-15"},
 {"start":"2026-01-01","end":"","val":5,"accn":"0000000001-26-000002"},
 {"start":"2026-01-01","val":6,"accn":"0000000001-26-000002"},
 {"start":"2026-01-01","end":"2026-03-31","val":null,"accn":"0000000001-26-000004"},
 {"start":"2025-01-01","end":"2025-12-31","val":-0.0,"accn":"0000000001-26-000002","fy":2025,"fp":"FY","form":"10-K"},
 {"start":"2025-10-01","end":"2025-12-31","val":0.1,"accn":"0000000001-26-000002"},
 {"start":"2025-07-01","end":"2025-09-30","val":1.0000000000000002,"accn":"0000000001-26-000002"},
 {"start":"2025-04-01","end":"2025-06-30","val":12345678901234567890123,"accn":"0000000001-26-000002"},
 {"start":"2025-01-01","end":"2025-03-31","val":-4.2e-05,"accn":"0000000001-26-000002"}]},
 "units_absent":{}},
"EarningsPerShareDiluted":{"units":{"USD/shares":[
 {"start":"2026-01-01","end":"2026-03-31","val":1.65,"accn":"0000000001-26-000002","fy":2026,"fp":"Q1","form":"10-Q","filed":"2026-04-30"}]}}},
"srt":{}}}"""


def build_submissions(tier: TierS) -> Group:
    client = tier.client()
    cases, inputs = [], []
    for ticker in TIER_S_SUBMISSIONS:
        cik = tier.companies[ticker]["cik"]
        base = submissions_url(cik)
        urls = [base, *submissions_page_urls(tier.blob(base))]
        inputs.append({"ticker": ticker, "cik": cik, "files": tier.blob_inputs(urls)})
        for since in SUBMISSIONS_SINCE:
            filings, registered = run_submissions(client, cik, since)
            cases.append(case(f"iter_filings/{ticker.lower()}-since-{since or 'all'}",
                              "fa.edgar_client.EdgarClient.iter_filings + fa.ingest.register_filings",
                              {"cik": cik, "forms": sorted(ingest.INGEST_FORMS), "since": since},
                              {"count": len(filings), "filings": filings, "registered": registered}))
    return Group("submissions_filings", inputs, cases)


def _synthetic_index(items: list[dict]) -> bytes:
    return dumps({"directory": {"item": items, "name": "synthetic"}}).encode("utf-8")


# Metadata ranks 0-2 never occur in the cached index files (they only carry
# name, type, size, last-modified), so these synthetic indexes pin them.
SYNTHETIC_INDEXES = (
    ("rank0-type-ex99.1", [{"name": "zz.htm", "type": "EX-99.1"}, {"name": "ex99-1.htm", "type": "text.gif"}]),
    ("rank1-description-exhibit-99", [{"name": "b.htm", "description": "Exhibit 99"},
                                      {"name": "ex99.htm", "type": "text.gif"}]),
    ("rank2-earnings-release", [{"name": "c.htm", "description": "Q3 Earnings Release"},
                                {"name": "q3fy26pr.htm"}]),
    ("rank0-documentType-key", [{"name": "d.htm", "documentType": "exhibit 99.1"}, {"name": "a.htm"}]),
    ("tie-same-rank-min-name", [{"name": "ex99-1b.htm"}, {"name": "ex99-1.htm"}, {"name": "ex99_1a.htm"}]),
    ("ex99-10-is-not-99-1", [{"name": "ex99-10.htm"}, {"name": "ex99-1.htm"}]),
    ("non-html-skipped", [{"name": "ex99-1.pdf"}, {"name": "ex99-1.txt"}]),
    ("type-text-html-without-extension", [{"name": "ex991", "type": "text/html"}]),
    ("empty-name-skipped", [{"name": "", "type": "EX-99.1"}, {"name": None, "description": "Exhibit 99.1"}]),
    ("quarterly-pr-vs-ex99", [{"name": "q3fy26pr.htm"}, {"name": "ex99.htm"}]),
    ("no-candidates", [{"name": "form8-k.htm"}, {"name": "R1.htm"}]),
)


def build_press_release(tier: TierS) -> Group:
    client = tier.client()
    cases = []
    index_urls = [entry["url"] for entry in tier.sources["blobs"] if entry["url"].endswith("/index.json")]
    for url in index_urls:
        cik, accession = index_identity(url)
        cases.append(case(f"find_press_release/{accession}", "fa.edgar_client.EdgarClient.find_press_release",
                          {"cik": cik, "accession": accession, "source": url},
                          client.find_press_release(cik, accession)))
    for number, (tag, items) in enumerate(SYNTHETIC_INDEXES, start=1):
        cik, accession = 1, f"0000000001-26-{number:06d}"
        body = _synthetic_index(items)
        synthetic = OfflineEdgarClient({index_url(cik, accession): body}.__getitem__)
        cases.append(case(f"find_press_release/synthetic-{tag}", "fa.edgar_client.EdgarClient.find_press_release",
                          {"cik": cik, "accession": accession, "index": json.loads(body)},
                          synthetic.find_press_release(cik, accession)))
    return Group("press_release_pick", tier.blob_inputs(index_urls), cases)


class DocumentStages:
    """Per tier S document: html (from the blob), Python text, sections, label, chunks. Computed once per run."""

    def __init__(self, tier: TierS, recompute_text: bool):
        self.tier = tier
        self.client = tier.client()
        self.recompute_text = recompute_text

    @functools.cache
    def html(self, key: str) -> str:
        return doc_html(self.client, self.doc(key))

    def doc(self, key: str) -> DocSource:
        return next(doc for doc in self.tier.documents if doc.key == key)

    @functools.cache
    def computed_text(self, key: str) -> str:
        return parse.html_to_text(self.html(key))

    @functools.cache
    def input_text(self, key: str) -> str:
        """The split and chunk input: recomputed when capturing, the committed text when checking."""
        if self.recompute_text or not text_path(key).exists():
            return self.computed_text(key)
        return read_gz(text_path(key)).decode("utf-8")

    @functools.cache
    def sections(self, key: str) -> list:
        return doc_sections(self.doc(key), self.input_text(key))

    @functools.cache
    def label(self, key: str) -> str | None:
        return doc_fiscal_label(self.doc(key), self.html(key))


def document_inputs(tier: TierS) -> list[dict]:
    return [{**doc.describe(), **{k: v for k, v in tier.blobs[doc.url].items() if k != "url"}}
            for doc in tier.documents]


def build_html_to_text(stages: DocumentStages, check: bool) -> Group:
    cases = []
    for doc in stages.tier.documents:
        text = stages.computed_text(doc.key)
        if not check:
            write_gz(text_path(doc.key), text.encode("utf-8"))
        committed = text_path(doc.key)
        stale = check and (not committed.exists() or read_gz(committed) != text.encode("utf-8"))
        # A stale committed text (the split and chunk input) shows up as a difference here.
        result = {**text_summary(text, doc.full),
                  "text_file": "STALE: " * stale + str(committed.relative_to(ROOT))}
        cases.append(case(f"html_to_text/{doc.key}", "fa.parse.html_to_text",
                          {"document": doc.key, "decode": "utf-8, errors=replace (EdgarClient.document)"}, result))
    return Group("html_to_text", document_inputs(stages.tier), cases)


def build_split(stages: DocumentStages) -> Group:
    cases = []
    for doc in stages.tier.documents:
        fn = "fa.parse.split_press_release" if doc.doc_type == "ex99" else "fa.parse.split_items"
        args = {"document": doc.key, "text_file": str(text_path(doc.key).relative_to(ROOT))}
        if doc.doc_type != "ex99":
            args["form"] = doc.form
        text = stages.input_text(doc.key)
        sections = stages.sections(doc.key)
        cases.append(case(f"split/{doc.key}", fn, args,
                          {"count": len(sections), "sha256": digest([section_full(s) for s in sections]),
                           "sections": section_records(text, sections, doc.full)}))
    return Group("split_sections", {"text_inputs": "html_to_text text_file of each document"}, cases)


def build_fiscal_label(stages: DocumentStages) -> Group:
    cases = []
    for doc in stages.tier.documents:
        args = {"document": doc.key, "form": doc.form, "report_date": doc.report_date, "cik": doc.cik,
                "fiscal_year_end": doc.fiscal_year_end}
        cases.append(case(f"fiscal_label/{doc.key}", "fa.ingest.fiscal_label_for", args, stages.label(doc.key)))
    # Variants on the AAPL 10-Q: each proof condition broken once.
    base = next(doc for doc in stages.tier.documents if doc.accession == "0000320193-26-000006")
    report = date.fromisoformat(base.report_date)
    variants = (("wrong-cik", {"cik": base.cik + 1}), ("report-date-off-by-one", {"report_date": report - timedelta(days=1)}), ("form-10-Q-A", {"form": "10-Q/A"}),
        ("form-8-K", {"form": "8-K"}), ("report-date-string", {"report_date": base.report_date}))
    html = stages.html(base.key)
    for tag, change in variants:
        args = {"document": base.key, "form": change.get("form", base.form),
                "report_date": str(change.get("report_date", base.report_date)),
                "cik": change.get("cik", base.cik), "fiscal_year_end": base.fiscal_year_end}
        if tag == "report-date-string":
            args["report_date_type"] = "str"
        cases.append(case(f"fiscal_label/{base.key}-{tag}", "fa.ingest.fiscal_label_for", args,
                          doc_fiscal_label(base, html, **change)))
    return Group("fiscal_label", {"report_date_type": "date unless report_date_type says str"}, cases)


def build_chunking(stages: DocumentStages) -> Group:
    cases = []
    for doc in stages.tier.documents:
        label = stages.label(doc.key)
        args = {"document": doc.key, "sections": f"split/{doc.key}", "company": doc.company, "form": doc.form,
                "report_date": doc.report_date, "filing_date": doc.filing_date, "fiscal_label": label}
        chunks = doc_chunks(doc, stages.sections(doc.key), label)
        cases.append(case(f"chunking/{doc.key}", "fa.chunking.SectionAwareSplitter.split_filing", args,
                          {"count": len(chunks), "sha256": digest(chunks),
                           "chunks": [chunk_summary(chunk, doc.full) for chunk in chunks]}))
    return Group("chunking", {"splitter": SPLITTER, "chunk_fields": [*CHUNK_FIELDS, "content"]}, cases)


def build_heading_diff(tier: TierS, conn) -> Group:
    cases, inputs = [], []
    for ticker, accession in TIER_S_HEADING_DIFF:
        tag = heading_case_tag(ticker, accession)
        path = heading_path(tag)
        if conn is not None:
            calls, result = record_changes(conn, ticker, accession)
            write_gz(path, dumps(calls).encode("utf-8"))
        else:
            if not path.exists():
                raise GoldenError(f"{path.relative_to(ROOT)} is missing; record it with --corpus")
            calls = json.loads(read_gz(path))
            result = run_changes(ticker, accession, ReplayConnection(calls))
        recorded = read_gz(path) if path.exists() else dumps(calls).encode("utf-8")
        inputs.append({"case": tag, "file": str(path.relative_to(ROOT)), "queries": len(calls),
                       "sha256": sha256_bytes(recorded)})
        cases.append(case(f"changes_view/{tag}", "api.services.changes.changes_view",
                          {"ticker": ticker, "accession": accession, "queries": str(path.relative_to(ROOT))},
                          result))
    return Group("heading_diff", inputs, cases)


def build_heading_diff_scopes(conn) -> Group:
    """10-K Item 7 and 10-Q Part II Item 1A comparisons: recorded queries plus the engine input they produce."""
    cases, inputs = [], []
    for ticker, accession, form, item in TIER_S_HEADING_SCOPES:
        tag = f"{heading_case_tag(ticker, accession)}_{form}_{item}"
        path = INPUT_DIR / "heading_diff_scopes" / f"{tag}.json.gz"
        engine_path = INPUT_DIR / "heading_diff_scopes" / f"{tag}.input.json.gz"
        live = None
        if conn is not None:
            recorder = RecordingConnection(conn)
            live = run_changes(ticker, accession, recorder, form, item)
            write_gz(path, dumps(recorder.calls).encode("utf-8"))
        if not path.exists():
            raise GoldenError(f"{path.relative_to(ROOT)} is missing; record it with --corpus")
        calls = json.loads(read_gz(path))
        engine_inputs: list = []
        result = run_changes(ticker, accession, ReplayConnection(calls), form, item, engine_inputs)
        if live is not None and live != result:
            raise GoldenError(f"heading_diff_scopes {tag}: replay of the recorded rows differs from the live run")
        engine_text = dumps(engine_inputs[0]).encode("utf-8")
        if conn is not None:
            write_gz(engine_path, engine_text)
        elif not engine_path.exists() or read_gz(engine_path) != engine_text:
            raise GoldenError(f"{engine_path.relative_to(ROOT)} differs from the engine input the recorded queries "
                              f"produce (re-record with --corpus)")
        inputs.append({"case": tag, "file": str(path.relative_to(ROOT)), "queries": len(calls),
                       "sha256": sha256_bytes(read_gz(path)), "engine_input": str(engine_path.relative_to(ROOT)),
                       "engine_input_sha256": sha256_bytes(engine_text)})
        cases.append(case(f"changes_view/{tag}", "api.services.changes.changes_view",
                          {"ticker": ticker, "accession": accession, "form": form, "item": item,
                           "queries": str(path.relative_to(ROOT)), "engine_input": str(engine_path.relative_to(ROOT))},
                          result))
    return Group("heading_diff_scopes", inputs, cases)


# --------------------------------------------------------- chunking edges --

def _edge_sections(*texts: str, titles: tuple[str, ...] | None = None) -> list[dict]:
    return [{"label": f"S{index}", "title": (titles or ())[index] if titles else f"Section {index}",
             "text": text, "ordinal": index} for index, text in enumerate(texts)]


def _table(header_rows: list[str], body_rows: int, *, numeric: bool = True) -> str:
    rows = list(header_rows)
    for index in range(body_rows):
        value = f"{1000 + index * 37:,}" if numeric else f"Exhibit {index}.1 Description of instrument {index}"
        rows.append(f"Line item number {index} | {value} | ({index * 3}) | {index % 7}%")
    return "\n".join(rows)


def chunking_edge_inputs() -> list[tuple[str, dict]]:
    """Synthetic inputs (no real filing pins these paths reliably). Each tag names the behaviour."""
    fraktur = "𝔘𝔫𝔦𝔠𝔬𝔡𝔢 "  # 4-byte characters: cl100k splits them into byte-level tokens
    emoji = "🧾📈🏦 "
    long_prose = " ".join(f"Sentence {index} explains a revenue driver in plain words." for index in range(90))
    header_rows = ["Segment | Three Months Ended | Nine Months Ended | Change",
                   "(in millions) | 2026 | 2025 | percent"]
    long_headers = [" | ".join(f"Column heading word{n} number {k}" for k in range(6)) for n in range(3)]
    base = {"company": "Example Corp", "form": "10-Q", "report_date": "2026-06-27", "filing_date": "2026-07-30",
            "fiscal_label": "Q3 FY2026"}
    return [
        ("replacement-char-hard-split", {**base, "sections": _edge_sections(fraktur * 120)}),
        ("replacement-char-overlap-seed", {**base, "sections": _edge_sections(
            "Opening paragraph " + emoji * 60 + "\n\n" + "Next paragraph " + "word " * 120)}),
        ("replacement-char-cjk-table", {**base, "sections": _edge_sections(
            "\n".join(f"収益 項目 {index} | 売上高 {index * 11} | 前年同期比 {index}%" for index in range(160)))}),
        ("special-token-endoftext", {**base, "sections": _edge_sections("A filing that quotes <|endoftext|> text.")}),
        ("special-token-fim", {**base, "sections": _edge_sections("Safe first section text.",
                                                                  "Second section <|fim_middle|> marker.")}),
        ("table-over-350-repeats-headers", {**base, "sections": _edge_sections(
            "Results by segment\n\n" + _table(header_rows, 120))}),
        ("table-over-350-headers-too-long", {**base, "sections": _edge_sections(_table(long_headers, 120))}),
        ("table-over-350-no-numeric-cell", {**base, "sections": _edge_sections(_table(["Exhibit | Description"], 90,
                                                                                      numeric=False))}),
        ("table-with-blank-line-inside", {**base, "sections": _edge_sections(
            "Intro paragraph that is long enough to matter for packing.\n\n" + _table(header_rows, 10)
            + "\n\n" + _table([], 10) + "\n\nClosing paragraph.")}),
        ("prose-over-350-hard-split", {**base, "sections": _edge_sections(long_prose)}),
        ("packing-overlap-subsections-parent-windows", {**base, "sections": _edge_sections(
            "\n\n".join(("Services" if index % 9 == 0 else f"Paragraph {index}: " + "Revenue grew because demand "
                         "rose across regions and channels. " * 6) for index in range(60)),
            "Products\n\nShort body.",
            titles=("Services", "Risk Factors"))}),
        ("report-date-none-header-filed", {**base, "report_date": None, "fiscal_label": None,
                                          "sections": _edge_sections("A short paragraph.\n\nAnother one.")}),
        ("whitespace-only-section", {**base, "sections": _edge_sections("   \n\n  \n", "Real text follows here.")}),
    ]


def build_chunking_edge() -> Group:
    cases = []
    for tag, args in chunking_edge_inputs():
        doc = DocSource(key=tag, url="", cik=0, ticker="", company=args["company"], fiscal_year_end=None,
                        accession="", filename="", doc_type="primary", form=args["form"],
                        filing_date=args["filing_date"], report_date=args["report_date"])
        sections = [parse.Section(**section) for section in args["sections"]]
        try:
            result, error = doc_chunks(doc, sections, args["fiscal_label"]), None
        except Exception as caught:  # noqa: BLE001 - the error class is the golden
            result, error = None, type(caught).__name__
        if tag.startswith("replacement-char") and not any("�" in chunk["content"] for chunk in result):
            raise GoldenError(f"chunking_edge {tag} no longer produces a replacement character")
        if tag.startswith("special-token") and error is None:
            raise GoldenError(f"chunking_edge {tag} no longer raises")
        cases.append(case(f"split_filing/{tag}", "fa.chunking.SectionAwareSplitter.split_filing", args, result, error))
    return Group("chunking_edge", {"splitter": SPLITTER, "note": "synthetic inputs"}, cases)


# ----------------------------------------------------------------- output --

def source_commit() -> str:
    try:
        sha = subprocess.run(["git", "log", "-1", "--format=%H", "--", *CAPTURED_PATHS], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", *CAPTURED_PATHS], cwd=ROOT,
                               capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return (sha or "unknown") + ("+dirty" if dirty else "")


def libraries() -> dict:
    from importlib.metadata import version

    import lxml.etree

    return {"beautifulsoup4": version("beautifulsoup4"), "lxml": version("lxml"),
            "libxml2": ".".join(map(str, lxml.etree.LIBXML_VERSION)), "tiktoken": version("tiktoken")}


def render(group: Group, commit: str) -> str:
    head = {"schema": SCHEMA, "group": group.name, "generated_by": GENERATED_BY, "python": platform.python_version(),
            "source_commit": commit, "libraries": libraries(), "inputs": group.inputs}
    lines = ["{"] + [f" {json.dumps(key)}: {dumps(value)}," for key, value in head.items()] + [' "cases": [']
    body = ",\n".join(dumps(item) for item in group.cases)
    return "\n".join(lines) + "\n" + (body + "\n" if body else "") + " ]\n}\n"


def comparable(text: str) -> str:
    """File text without the provenance lines (interpreter, commit, library versions)."""
    return "\n".join(line for line in text.splitlines()
                     if not any(line.startswith(f' "{key}": ') for key in METADATA_KEYS))


def describe_difference(old_text: str, new_text: str) -> str:
    try:
        old, new = json.loads(old_text), json.loads(new_text)
    except json.JSONDecodeError as error:
        return f"unreadable file ({error})"
    for key in ("inputs", "sources"):
        if old.get(key) != new.get(key):
            return f"{key} changed"
    old_cases = {item["id"]: item for item in old["cases"]}
    new_ids = [item["id"] for item in new["cases"]]
    if list(old_cases) != new_ids:
        missing = [case_id for case_id in old_cases if case_id not in new_ids][:3]
        added = [case_id for case_id in new_ids if case_id not in old_cases][:3]
        return f"case list changed (removed {missing}, added {added})"
    changed = [item["id"] for item in new["cases"] if item != old_cases[item["id"]]]
    if changed:
        return f"{len(changed)} case(s) differ, first {changed[0]}"
    return "formatting differs"


def tier_s_groups(wanted: list[str], *, check: bool, conn=None) -> list[Group]:
    tier = TierS.load()
    stages = DocumentStages(tier, recompute_text=not check)
    builders: dict[str, Callable[[], Group]] = {
        "facts_flatten": lambda: build_facts(tier),
        "submissions_filings": lambda: build_submissions(tier),
        "press_release_pick": lambda: build_press_release(tier),
        "html_to_text": lambda: build_html_to_text(stages, check),
        "split_sections": lambda: build_split(stages),
        "fiscal_label": lambda: build_fiscal_label(stages),
        "chunking": lambda: build_chunking(stages),
        "chunking_edge": build_chunking_edge,
        "heading_diff": lambda: build_heading_diff(tier, conn),
        "heading_diff_scopes": lambda: build_heading_diff_scopes(conn),
    }
    return [builders[name]() for name in GROUPS if name in wanted]


def check_or_write(groups: list[Group], *, check: bool, out: Path) -> list[str]:
    commit = source_commit()
    failures = []
    for group in groups:
        text = render(group, commit)
        path = out / f"{group.name}.json"
        if check:
            if not path.exists():
                failures.append(f"{group.name}: missing {path}")
            elif comparable(path.read_text()) != comparable(text):
                failures.append(f"{group.name}: {describe_difference(path.read_text(), text)}")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return failures


def dump_document(dump_dir: Path, key: str, text: str, sections: list, chunks: list[dict] | None) -> None:
    dump_dir.mkdir(parents=True, exist_ok=True)
    (dump_dir / f"{key}.text.txt").write_text(text, encoding="utf-8")
    (dump_dir / f"{key}.sections.json").write_text(dumps([section_full(s) for s in sections]), encoding="utf-8")
    if chunks is not None:
        (dump_dir / f"{key}.chunks.jsonl").write_text("".join(dumps(c) + "\n" for c in chunks), encoding="utf-8")


# ------------------------------------------------------------------ tier M --

def _tier_m_document(job: tuple[dict, str, bool, str | None]) -> dict:
    """One tier M document through every document stage (runs in a worker process)."""
    describe, cache_dir, want_chunks, dump_dir = job
    doc = DocSource(**describe)
    raw = read_cache(Path(cache_dir), doc.url)
    html = raw.decode("utf-8", errors="replace")  # EdgarClient.document
    if OfflineEdgarClient({doc.url: raw}.__getitem__).document(doc.cik, doc.accession, doc.filename) != html:
        raise GoldenError("EdgarClient.document disagrees with the documented decode")
    text = parse.html_to_text(html)
    sections = doc_sections(doc, text)
    label = doc_fiscal_label(doc, html)
    try:
        chunks, error = doc_chunks(doc, sections, label), None
    except Exception as caught:  # noqa: BLE001 - recorded like any golden error
        chunks, error = None, type(caught).__name__
    if dump_dir:
        dump_document(Path(dump_dir), doc.key, text, sections, chunks)
    source_text = "".join(section.text for section in sections)
    out = {
        "key": doc.key,
        "html_sha256_utf8": sha256_text(html),
        "html_to_text": {"chars": len(text), "sha256": sha256_text(text)},
        "split_sections": {"fn": "split_press_release" if doc.doc_type == "ex99" else "split_items",
                           "count": len(sections), "sha256": digest([section_full(s) for s in sections]),
                           "labels": [section.label for section in sections]},
        "fiscal_label": {"result": label},
        "chunking": ({"error": error} if error else
                     {"count": len(chunks), "sha256": digest(chunks),
                      "tokens": sum(chunk["token_count"] for chunk in chunks)}),
        "replacement_chars_introduced": (0 if chunks is None or "�" in source_text else
                                         sum(1 for chunk in chunks if "�" in chunk["content"])),
    }
    if want_chunks:
        out["chunks"] = chunks
    return out


def build_tier_m_sources(conn, cache_dir: Path) -> dict:
    companies = company_rows(conn, TIER_M_TICKERS)
    missing = sorted(set(TIER_M_TICKERS) - {entry["ticker"] for entry in companies})
    if missing:
        raise GoldenError(f"tier M issuers missing from the corpus: {missing}")
    sources = {"companies": companies, "documents": [], "companyfacts": [], "submissions": [], "index": []}

    def entry(kind: str, url: str, **meta) -> dict:
        content = read_cache(cache_dir, url)
        return {"kind": kind, **meta, "url": url, "url_sha256": url_sha256(url),
                "content_sha256": sha256_bytes(content), "bytes": len(content)}

    for company in companies:
        sources["companyfacts"].append(entry("companyfacts", companyfacts_url(company["cik"]),
                                             ticker=company["ticker"], cik=company["cik"]))
        base = submissions_url(company["cik"])
        for url in [base, *submissions_page_urls(read_cache(cache_dir, base))]:
            sources["submissions"].append(entry("submissions", url, ticker=company["ticker"], cik=company["cik"]))
    for doc, extra in document_rows(conn, "co.ticker = any(%s)", (list(TIER_M_TICKERS),)):
        sources["documents"].append({**entry("document", doc.url), **doc.describe(), **extra})
    rows = conn.execute("""
        select co.ticker, f.cik, f.accession, f.status, f.error_code,
               (select d.filename from documents d where d.accession = f.accession and d.doc_type = 'ex99'
                order by d.id limit 1)
        from filings f join companies co on co.cik = f.cik
        where co.ticker = any(%s) and f.form = '8-K'
        order by co.ticker, f.filing_date, f.accession""", (list(TIER_M_TICKERS),)).fetchall()
    uncached = 0
    for ticker, cik, accession, status, error_code, stored in rows:
        url = index_url(cik, accession)
        if not (cache_dir / url_sha256(url)).is_file():
            uncached += 1
            continue
        sources["index"].append(entry("index", url, ticker=ticker, cik=int(cik), accession=accession,
                                      status=status, error_code=error_code, stored_ex99=stored))
    sources["uncached_index"] = uncached
    return sources


def tier_m_cases(sources: dict, cache_dir: Path, wanted: list[str], *, conn, workers: int,
                 drift: dict | None, dump_dir: Path | None, progress: Callable[[str], None]) -> list[dict]:
    cases: list[dict] = []
    reader = functools.partial(read_cache, cache_dir)
    client = OfflineEdgarClient(reader)
    if "facts_flatten" in wanted or drift is not None:
        for source in sources["companyfacts"]:
            rows = flatten_companyfacts(client, source["cik"])
            if "facts_flatten" in wanted:
                cases.append({"id": f"facts_flatten/{source['ticker'].lower()}", "group": "facts_flatten",
                              "result": facts_result(reader(source["url"]), rows, full=False, per_concept=False)})
            if drift is not None:
                drift["facts"].append(facts_drift(conn, source, written_fact_rows(rows)))
        progress("facts done")
    if "submissions_filings" in wanted or drift is not None:
        for company in sources["companies"]:
            filings, registered = run_submissions(client, company["cik"], None)
            if "submissions_filings" in wanted:
                cases.append({"id": f"submissions_filings/{company['ticker'].lower()}", "group": "submissions_filings",
                              "result": {"since": None, "count": len(filings), "sha256": digest(filings),
                                         "registered": len(registered), "registered_sha256": digest(registered)}})
            if drift is not None:
                drift["submissions"].append(submissions_drift(conn, company, filings))
        progress("submissions done")
    if "press_release_pick" in wanted or drift is not None:
        picks = []
        for source in sources["index"]:
            pick = client.find_press_release(source["cik"], source["accession"])
            picks.append((source, pick))
            if "press_release_pick" in wanted:
                cases.append({"id": f"press_release_pick/{source['accession']}", "group": "press_release_pick",
                              "result": pick})
        if drift is not None:
            drift["press_release_pick"] = pick_drift(picks)
        progress("press release picks done")
    document_groups = [group for group in ("html_to_text", "split_sections", "fiscal_label", "chunking")
                       if group in wanted]
    if document_groups or drift is not None:
        jobs = [({key: source[key] for key in DocSource.__dataclass_fields__ if key in source}, str(cache_dir),
                 drift is not None, str(dump_dir) if dump_dir else None) for source in sources["documents"]]
        per_group: dict[str, list[dict]] = {group: [] for group in document_groups}
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for index, (source, result) in enumerate(zip(sources["documents"], pool.map(_tier_m_document, jobs))):
                for group in document_groups:
                    per_group[group].append({"id": f"{group}/{source['key']}", "group": group,
                                             "result": result[group]})
                if drift is not None:
                    drift["chunks"].append(chunk_drift(conn, source, result))
                if (index + 1) % 25 == 0:
                    progress(f"documents {index + 1}/{len(jobs)}")
        for group in document_groups:
            cases.extend(per_group[group])
    if "heading_diff" in wanted:
        cases.extend(tier_m_heading_cases(sources, conn))
        progress("heading_diff done")
    order = {group: index for index, group in enumerate(TIER_M_GROUPS)}
    return sorted(cases, key=lambda item: order[item["group"]])  # stable: source order within a group


def tier_m_heading_cases(sources: dict, conn) -> list[dict]:
    cases = []
    pairs = []
    for company in sources["companies"]:
        pairs.append((company["ticker"], None))
        pairs.extend((company["ticker"], doc["accession"]) for doc in sources["documents"]
                     if doc["ticker"] == company["ticker"] and doc["form"] == "10-K")
    for ticker, accession in pairs:
        tag = heading_case_tag(ticker, accession)
        path = LOCAL_DIR / "heading_diff" / f"{tag}.json.gz"
        if conn is not None:
            calls, result = record_changes(conn, ticker, accession)
            write_gz(path, dumps(calls).encode("utf-8"))
        else:
            if not path.exists():
                raise GoldenError(f"tier M heading_diff input {path.relative_to(ROOT)} is missing; run with --corpus")
            calls = json.loads(read_gz(path))
            result = run_changes(ticker, accession, ReplayConnection(calls))
        cases.append({"id": f"heading_diff/{tag}", "group": "heading_diff",
                      "inputs_sha256": sha256_text(dumps(calls)), "result": changes_digest(result)})
    return cases


def render_manifest(sources: dict, cases: list[dict], snapshot: dict | None, commit: str) -> str:
    head = {"schema": SCHEMA, "tier": "M", "generated_by": GENERATED_BY, "python": platform.python_version(),
            "source_commit": commit, "libraries": libraries(),
            "inputs": {"issuers": [company["ticker"] for company in sources["companies"]],
                       "companies": sources["companies"], "splitter": SPLITTER,
                       "uncached_index": sources.get("uncached_index", 0),
                       "counts": {kind: len(sources[kind]) for kind in ("companyfacts", "submissions", "index",
                                                                         "documents")},
                       "corpus_snapshot": snapshot,
                       "digest_rules": {
                           "facts *_sha256": "sha256 over dumps(row) + newline per row, row = load_companyfacts tuple",
                           "other *_sha256": "sha256 of dumps(value), compact JSON, ensure_ascii=False",
                           "html_sha256_utf8": "sha256 of EdgarClient.document(...).encode('utf-8')"}},
            }
    lines = ["{"] + [f" {json.dumps(key)}: {dumps(value)}," for key, value in head.items()]
    lines.append(' "sources": [')
    source_lines = [dumps(item) for kind in ("companyfacts", "submissions", "index", "documents")
                    for item in sources[kind]]
    lines.append(",\n".join(source_lines))
    lines.append(" ],")
    lines.append(' "cases": [')
    lines.append(",\n".join(dumps(item) for item in cases))
    lines.append(" ]")
    lines.append("}")
    return "\n".join(lines) + "\n"


def sources_from_manifest(text: str) -> dict:
    manifest = json.loads(text)
    sources: dict[str, Any] = {"companies": manifest["inputs"]["companies"],
                               "uncached_index": manifest["inputs"].get("uncached_index", 0)}
    for kind, item_kind in (("companyfacts", "companyfacts"), ("submissions", "submissions"), ("index", "index"),
                            ("documents", "document")):
        sources[kind] = [item for item in manifest["sources"] if item["kind"] == item_kind]
    return sources


# ------------------------------------------------------------------- drift --

def _python_val(value) -> Decimal:
    return Decimal(repr(value)) if isinstance(value, float) else Decimal(value)


def facts_drift(conn, source: dict, written: list[tuple]) -> dict:
    stored = {}
    for row in conn.execute("""select taxonomy, concept, unit, start_date, end_date, accession, val, fy, fp, frame,
                                      form, filed from facts where cik = %s""", (source["cik"],)).fetchall():
        key = (row[0], row[1], row[2], row[3].isoformat() if row[3] else None, row[4].isoformat(), row[5])
        stored[key] = row[6:]
    python = {}
    for row in written:
        python[(row[1], row[2], row[3], row[5], row[6], row[12])] = row
    common = python.keys() & stored.keys()
    val_differs, other_differs, examples = 0, Counter(), []
    for key in sorted(common, key=repr):
        row, (val, fy, fp, frame, form, filed) = python[key], stored[key]
        if _python_val(row[4]) != val:
            val_differs += 1
            if len(examples) < 3:
                examples.append({"key": list(key), "python_val": row[4], "stored_val": str(val)})
        for name, mine, theirs in (("fy", row[7], fy), ("fp", row[8], fp), ("frame", row[9], frame),
                                   ("form", row[10], form),
                                   ("filed", row[11], filed.isoformat() if filed else None)):
            if mine != theirs:
                other_differs[name] += 1
    only_python = sorted(python.keys() - stored.keys(), key=repr)
    only_stored = sorted(stored.keys() - python.keys(), key=repr)
    return {"ticker": source["ticker"], "cik": source["cik"], "python_written": len(python), "stored": len(stored),
            "keys_equal": not only_python and not only_stored, "only_python": len(only_python),
            "only_stored": len(only_stored), "only_python_examples": [list(key) for key in only_python[:3]],
            "only_stored_examples": [list(key) for key in only_stored[:3]], "val_differs": val_differs,
            "val_examples": examples, "other_field_differs": dict(other_differs)}


def submissions_drift(conn, company: dict, filings: list[dict]) -> dict:
    python = {filing["accession"]: filing for filing in filings}
    rows = conn.execute("""select accession, form, filing_date, report_date, items, primary_doc, acceptance_datetime
                           from filings where cik = %s order by accession""", (company["cik"],)).fetchall()
    missing, differs, examples = 0, Counter(), []
    for accession, form, filing_date, report_date, items, primary_doc, accepted in rows:
        mine = python.get(accession)
        if mine is None:
            missing += 1
            continue
        stored = {"form": form, "filing_date": filing_date.isoformat(),
                  "report_date": report_date.isoformat() if report_date else None, "items": items,
                  "primary_doc": primary_doc, "acceptance_datetime": accepted.isoformat() if accepted else None}
        for name, value in stored.items():
            if mine[name] != value:
                differs[name] += 1
                if len(examples) < 3:
                    examples.append({"accession": accession, "field": name, "python": mine[name], "stored": value})
    return {"ticker": company["ticker"], "stored_filings": len(rows), "missing_from_python": missing,
            "field_differs": dict(differs), "examples": examples}


def pick_drift(picks: list[tuple[dict, str | None]]) -> dict:
    outcome = Counter()
    examples = []
    for source, pick in picks:
        stored = source.get("stored_ex99")
        if stored is not None:
            label = "stored ex99 equals pick" if stored == pick else "stored ex99 differs from pick"
        elif source.get("status") == "skipped":
            label = "skipped and pick is None" if pick is None else "skipped but pick found"
        else:
            label = f"no stored ex99 (status {source.get('status')}), pick {'None' if pick is None else 'found'}"
        outcome[label] += 1
        if "differs" in label or "but" in label:
            if len(examples) < 5:
                examples.append({"accession": source["accession"], "status": source.get("status"),
                                 "stored": stored, "pick": pick})
    return {"total": len(picks), "outcomes": dict(sorted(outcome.items())), "examples": examples}


STORED_CHUNK_SQL = """select ordinal, section_label, section_title, parent_start, parent_end, header, content,
                             token_count from chunks where document_id = %s order by ordinal"""


def chunk_drift(conn, source: dict, result: dict) -> dict:
    stored = conn.execute(STORED_CHUNK_SQL, (source["document_id"],)).fetchall()
    chunks = result.get("chunks") or []
    entry = {"key": source["key"], "ticker": source["ticker"], "form": source["form"], "doc_type": source["doc_type"],
             "stored": len(stored), "python": len(chunks),
             "content_sha256_matches_db": result["html_sha256_utf8"] == source.get("stored_content_sha256"),
             "replacement_chars_introduced": result["replacement_chars_introduced"]}
    if result["chunking"].get("error"):
        entry.update(cls="python_error", error=result["chunking"]["error"])
        return entry
    same_count = len(stored) == len(chunks)
    fields = Counter()
    first = None
    for row, mine in zip(stored, chunks):
        theirs = dict(zip(("ordinal", "section_label", "section_title", "parent_start", "parent_end", "header",
                           "content", "token_count"), row))
        for name, value in theirs.items():
            if mine[name] != value:
                fields[name] += 1
                if first is None:
                    first = {"ordinal": theirs["ordinal"], "field": name,
                             "stored": str(value)[:160], "python": str(mine[name])[:160]}
    if same_count and not fields:
        cls = "exact"
    elif same_count and set(fields) <= {"header"}:
        cls = "text_equal_header_differs"
    else:
        cls = "different"
    entry.update(cls=cls, field_differs=dict(fields), first_difference=first)
    return entry


def summarize_drift(drift: dict) -> dict:
    chunk_classes = Counter(entry["cls"] for entry in drift["chunks"])
    by_form = Counter((entry["form"], entry["doc_type"], entry["cls"]) for entry in drift["chunks"])
    return {
        "chunks": {"documents": len(drift["chunks"]), "classes": dict(sorted(chunk_classes.items())),
                   "by_form": {f"{form} {doc_type} {cls}": count for (form, doc_type, cls), count in sorted(by_form.items())},
                   "stored_chunks": sum(entry["stored"] for entry in drift["chunks"]),
                   "python_chunks": sum(entry["python"] for entry in drift["chunks"]),
                   "source_sha_matches": sum(1 for entry in drift["chunks"] if entry["content_sha256_matches_db"]),
                   "chunks_with_introduced_replacement_chars": sum(entry["replacement_chars_introduced"]
                                                                   for entry in drift["chunks"])},
        "facts": {"issuers": len(drift["facts"]), "keys_equal": sum(1 for entry in drift["facts"] if entry["keys_equal"]),
                  "python_written": sum(entry["python_written"] for entry in drift["facts"]),
                  "stored": sum(entry["stored"] for entry in drift["facts"]),
                  "val_differs": sum(entry["val_differs"] for entry in drift["facts"])},
        "submissions": {"issuers": len(drift["submissions"]),
                        "stored_filings": sum(entry["stored_filings"] for entry in drift["submissions"]),
                        "missing_from_python": sum(entry["missing_from_python"] for entry in drift["submissions"])},
    }


# -------------------------------------------------------------------- main --

def run_tier_m(options, wanted: list[str]) -> int:
    cache_dir = options.cache_dir or default_cache_dir()
    if not cache_dir.is_dir():
        raise GoldenError(f"tier M needs the EDGAR cache; {cache_dir} does not exist")
    if options.drift and not options.corpus:
        raise GoldenError("--drift compares with stored rows and needs --corpus")
    conn = corpus_connection(options.env_file) if options.corpus else None
    started = datetime.now()

    def progress(message: str) -> None:
        print(f"[{(datetime.now() - started).total_seconds():7.1f}s] {message}", file=sys.stderr, flush=True)

    try:
        snapshot = corpus_snapshot(conn) if conn is not None else None
        if conn is not None:
            sources = build_tier_m_sources(conn, cache_dir)
        elif MANIFEST_M.exists():
            sources = sources_from_manifest(MANIFEST_M.read_text())
            snapshot = json.loads(MANIFEST_M.read_text())["inputs"].get("corpus_snapshot")
        else:
            raise GoldenError("no tier M manifest yet; run with --corpus once")
        progress(f"sources: {', '.join(f'{kind} {len(sources[kind])}' for kind in ('companyfacts', 'submissions', 'index', 'documents'))}")
        drift = {"facts": [], "submissions": [], "chunks": [], "press_release_pick": None} if options.drift else None
        cases = tier_m_cases(sources, cache_dir, wanted, conn=conn, workers=options.workers, drift=drift,
                             dump_dir=options.dump, progress=progress)
    finally:
        if conn is not None:
            conn.close()
    if drift is not None:
        drift["summary"] = summarize_drift(drift)
        drift["corpus_snapshot"] = snapshot
        options.drift.write_text(json.dumps(drift, ensure_ascii=False, indent=1, default=str) + "\n")
        progress(f"drift written to {options.drift}")
    if set(wanted) != set(TIER_M_GROUPS) and MANIFEST_M.exists():
        kept = [item for item in json.loads(MANIFEST_M.read_text())["cases"] if item["group"] not in wanted]
        order = {group: index for index, group in enumerate(TIER_M_GROUPS)}
        cases = sorted(kept + cases, key=lambda item: order[item["group"]])
    text = render_manifest(sources, cases, snapshot, source_commit())
    if options.check:
        if not MANIFEST_M.exists():
            print(f"golden mismatch: manifest missing {MANIFEST_M}", file=sys.stderr)
            return 1
        old = MANIFEST_M.read_text()
        if comparable(old) != comparable(text):
            print(f"golden mismatch: tier M: {describe_manifest_difference(old, text)}", file=sys.stderr)
            return 1
        print(f"checked tier M: {len(cases)} cases, {sum(len(sources[k]) for k in ('companyfacts', 'submissions', 'index', 'documents'))} sources: 0 differ")
        return 0
    MANIFEST_M.write_text(text)
    print(f"wrote tier M manifest: {len(cases)} cases to {MANIFEST_M.relative_to(ROOT)}")
    return 0


def describe_manifest_difference(old_text: str, new_text: str) -> str:
    old, new = json.loads(old_text), json.loads(new_text)
    if old["sources"] != new["sources"]:
        return "sources changed"
    if old["inputs"] != new["inputs"]:
        return "inputs changed"
    old_cases = {item["id"]: item for item in old["cases"]}
    changed = [item["id"] for item in new["cases"] if old_cases.get(item["id"]) != item]
    removed = [case_id for case_id in old_cases if case_id not in {item["id"] for item in new["cases"]}]
    return f"{len(changed)} case(s) differ (first {changed[:3]}), {len(removed)} removed"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="compare with the committed files; write nothing")
    parser.add_argument("--tier", choices=("S", "M"), default="S")
    parser.add_argument("--groups", default="*", help="comma-separated group names or shell patterns")
    parser.add_argument("--corpus", action="store_true", help="read the local corpus copy (read-only)")
    parser.add_argument("--refresh-inputs", action="store_true",
                        help="tier S: re-read sources from the EDGAR cache (needs --corpus for metadata)")
    parser.add_argument("--cache-dir", type=Path, default=None, help="EDGAR cache (default: main checkout .cache/edgar)")
    parser.add_argument("--drift", type=Path, default=None, help="tier M: write the drift comparison JSON here")
    parser.add_argument("--dump", type=Path, default=None, help="also write full text, sections and chunks per document")
    parser.add_argument("--workers", type=int, default=4, help="tier M document worker processes")
    parser.add_argument("--out", type=Path, default=GOLDEN_DIR, help="tier S output directory")
    parser.add_argument("--env-file", type=Path, default=None, help="file holding DATABASE_URL")
    options = parser.parse_args(argv)
    names = TIER_M_GROUPS if options.tier == "M" else GROUPS
    patterns = [pattern.strip() for pattern in options.groups.split(",") if pattern.strip()]
    wanted = [name for name in names if any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)]
    if not wanted:
        parser.error(f"no group matches {options.groups!r}; groups: {', '.join(names)}")
    if options.tier == "M":
        return run_tier_m(options, wanted)

    if options.refresh_inputs and not options.corpus:
        parser.error("--refresh-inputs needs --corpus (document metadata comes from the corpus)")
    conn = corpus_connection(options.env_file) if options.corpus else None
    try:
        if options.refresh_inputs:
            refresh_tier_s_inputs(conn, options.cache_dir or default_cache_dir())
        groups = tier_s_groups(wanted, check=options.check, conn=conn)
    finally:
        if conn is not None:
            conn.close()
    if options.dump:
        tier = TierS.load()
        stages = DocumentStages(tier, recompute_text=True)
        for doc in tier.documents:
            dump_document(options.dump, doc.key, stages.computed_text(doc.key), stages.sections(doc.key),
                          doc_chunks(doc, stages.sections(doc.key), stages.label(doc.key)))
    failures = check_or_write(groups, check=options.check, out=options.out)
    if options.check:
        for failure in failures:
            print(f"golden mismatch: {failure}", file=sys.stderr)
        print(f"checked {len(groups)} groups, {sum(len(group.cases) for group in groups)} cases: "
              f"{len(failures)} differ", file=sys.stderr if failures else sys.stdout)
        return 1 if failures else 0
    print(f"wrote {len(groups)} groups, {sum(len(group.cases) for group in groups)} cases to {options.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
