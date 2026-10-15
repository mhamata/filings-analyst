"""Compare the existing engine's extracted heading candidates without generating text.

The workspace keeps both accessions and every matched source chunk. Its counts
describe the engine's candidate headings, not all risks or a complete redline.

Scopes, by (form, item):

* ``10-K`` ``1A``: the two latest indexed 10-K fiscal periods, or a selected
  10-K and the 10-K before it; Item 1A risk-heading candidates. This is the
  original comparison and its queries, rows and messages are unchanged.
* ``10-K`` ``7``: the same pair of 10-Ks; Item 7 (MD&A) single-sentence
  candidates (short headings and one-sentence explanations).
* ``10-Q`` ``1A``: a 10-Q's Part II Item 1A against the most recent earlier
  periodic report (10-Q Part II Item 1A or 10-K Item 1A) whose indexed
  risk-factor passages contain heading candidates: what changed since the last
  risk-factor disclosure a client read. Nearer reports that only refer to the
  annual report (no candidates) are passed over, at most ``LOOKBACK`` reports
  back, and the message says how many. docs/rust/S5.3-REPORT.md records why.

Gathering (database or demo sources) and the engine are separate. The engine,
``build_changes``, is a pure function of a ``ChangesInput`` and has two
implementations selected by ``FA_DIFF`` (read on each call):

* ``python`` (default): ``build_changes``.
* ``rust``: ``fa_ingest_native.heading_changes`` (built from
  ``rust/fa-ingest-py``); any Rust failure is logged and Python answers.
* ``shadow``: both run, Python answers, and a difference is logged once per
  comparison as ``fa_diff_shadow_mismatch`` and counted.

``rust`` or ``shadow`` without an importable ``fa_ingest_native`` runs Python
after one warning.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import functools
import hashlib
import json
import logging
import os
import threading

from api import runtime
from api.change_schemas import ChangeCounts, ChangeHeading, ChangeRow, ChangesOut
from api.services import documents
from api.workspace_schemas import FilingIdentity
from fa import deltas
from fa.session_memory import similarity

log = logging.getLogger(__name__)

MAX_CHUNKS = 2500
MAX_HEADINGS = 800
# Earlier periodic reports a 10-Q comparison may look back through for the
# previous risk-factor disclosure: three quarters and the annual report, plus one.
LOOKBACK = 4
METHOD = (
    "Compares single-sentence risk-heading candidates extracted from indexed Item 1A passages. "
    "Matching uses word overlap: at least 85% is grouped as similar or unchanged, 50–85% as reworded. "
    "This is a heading comparison, not a complete redline; added or removed wording does not prove a risk appeared or disappeared."
)


@dataclass(frozen=True)
class Scope:
    """What one (form, item) comparison reads and how its results are worded.

    ``sections`` maps a compared filing's form to the section label read from
    it. Every string here is mirrored by rust/fa-ingest/src/diff.rs.
    """

    form: str
    item: str
    sections: dict[str, str]
    method: str
    insufficient_selected: str
    insufficient_latest: str
    passage_limit: str
    missing_section: str
    no_headings: str
    heading_limit: str
    ready_selected: str
    ready_latest: str
    ready_suffix: str
    ready_synthetic: str


_REVIEW_RISKS = "Open the two filings to review their risk factors."
SCOPES: dict[tuple[str, str], Scope] = {
    ("10-K", "1A"): Scope(
        form="10-K", item="1A", sections={"10-K": "1A"}, method=METHOD,
        insufficient_selected="No earlier indexed annual fiscal period is available for this selected filing.",
        insufficient_latest="Changes need two indexed 10-Ks for different fiscal periods.",
        passage_limit=f"This comparison exceeds the bounded passage limit. {_REVIEW_RISKS}",
        missing_section="Item 1A passages are not indexed for both filings. No change counts can be inferred from missing text.",
        no_headings="The heading extractor could not identify comparable risk headings in both filings. Open their Item 1A text to review the wording.",
        heading_limit=f"This comparison exceeds the bounded heading limit. {_REVIEW_RISKS}",
        ready_selected="Compared the selected 10-K with the preceding indexed fiscal period filed by its filing date. ",
        ready_latest="Compared the two latest indexed 10-K fiscal periods. ",
        ready_suffix="Counts describe extracted Item 1A heading candidates only; indexed text may be incomplete and intervening filings may be missing.",
        ready_synthetic="Synthetic heading changes for demonstrating the workspace; not real SEC disclosures."),
    ("10-K", "7"): Scope(
        form="10-K", item="7", sections={"10-K": "7"},
        method=("Compares single-sentence paragraph candidates extracted from indexed Item 7 (MD&A) passages: short headings and "
                "one-sentence explanations. Matching uses word overlap: at least 85% is grouped as similar or unchanged, 50–85% as "
                "reworded. This is a sentence-candidate comparison, not a complete redline; changed figures or wording do not by "
                "themselves describe a trend, and added or removed wording does not prove a discussion appeared or disappeared."),
        insufficient_selected="No earlier indexed annual fiscal period is available for this selected filing.",
        insufficient_latest="Changes need two indexed 10-Ks for different fiscal periods.",
        passage_limit="This comparison exceeds the bounded passage limit. Open the two filings to review their MD&A.",
        missing_section="Item 7 (MD&A) passages are not indexed for both filings. No change counts can be inferred from missing text.",
        no_headings=("The extractor could not identify comparable single-sentence MD&A candidates in both filings. "
                     "Open their Item 7 text to review the wording."),
        heading_limit="This comparison exceeds the bounded sentence-candidate limit. Open the two filings to review their MD&A.",
        ready_selected="Compared the selected 10-K with the preceding indexed fiscal period filed by its filing date. ",
        ready_latest="Compared the two latest indexed 10-K fiscal periods. ",
        ready_suffix=("Counts describe extracted Item 7 sentence candidates only; indexed text may be incomplete and intervening "
                      "filings may be missing."),
        ready_synthetic="Synthetic MD&A sentence changes for demonstrating the workspace; not real SEC disclosures."),
    ("10-Q", "1A"): Scope(
        form="10-Q", item="1A", sections={"10-Q": "PII-1A", "10-K": "1A"},
        method=("Compares single-sentence risk-heading candidates extracted from indexed 10-Q Part II Item 1A passages with those of "
                "the most recent earlier periodic report (10-Q Part II Item 1A or 10-K Item 1A) whose indexed passages contain heading "
                "candidates. Matching uses word overlap: at least 85% is grouped as similar or unchanged, 50–85% as reworded. This is a "
                "heading comparison, not a complete redline; a 10-Q may present only changes to previously disclosed risk factors, so "
                "added or removed wording does not prove a risk appeared or disappeared."),
        insufficient_selected="No earlier indexed periodic report (10-Q or 10-K) is available for this selected filing.",
        insufficient_latest="Changes need an indexed 10-Q and an earlier indexed periodic report for a different fiscal period.",
        passage_limit=f"This comparison exceeds the bounded passage limit. {_REVIEW_RISKS}",
        missing_section=("Risk-factor passages (10-Q Part II Item 1A or 10-K Item 1A) are not indexed for both filings. "
                         "No change counts can be inferred from missing text."),
        no_headings=("The heading extractor could not identify comparable risk headings in both filings. A 10-Q often refers to "
                     "the annual report's risk factors instead of repeating them; open the risk-factor text to review the wording."),
        heading_limit=f"This comparison exceeds the bounded heading limit. {_REVIEW_RISKS}",
        ready_selected="Compared the selected 10-Q with the most recent earlier periodic report whose indexed risk factors contain heading candidates",
        ready_latest="Compared the latest indexed 10-Q with the most recent earlier periodic report whose indexed risk factors contain heading candidates",
        ready_suffix=("Counts describe extracted risk-heading candidates only; a 10-Q may list only changes to previously disclosed "
                      "risk factors, so a heading absent from the 10-Q does not show that a risk was removed. Indexed text may be incomplete."),
        ready_synthetic="Synthetic heading changes for demonstrating the workspace; not real SEC disclosures."),
}


@dataclass
class ChangesInput:
    """Everything the engine needs: the compared filings and their section passages.

    ``pair`` is newest first (0 to 2 filings); ``chunk_sets`` holds each
    filing's passages (dicts with ``id`` and ``content``) in reading order.
    ``skipped`` counts nearer reports a 10-Q comparison passed over.
    """

    ticker: str
    form: str
    item: str
    selected: bool
    synthetic: bool
    pair: list[FilingIdentity]
    chunk_sets: list[list[dict]]
    skipped: int = 0
    max_chunks: int = field(default_factory=lambda: MAX_CHUNKS)
    max_headings: int = field(default_factory=lambda: MAX_HEADINGS)

    def to_json(self) -> dict:
        """The engine input as JSON: the boundary the Rust engine reads."""
        return {"ticker": self.ticker, "form": self.form, "item": self.item, "selected": self.selected,
                "synthetic": self.synthetic, "skipped": self.skipped, "max_chunks": self.max_chunks,
                "max_headings": self.max_headings, "pair": [filing.model_dump(mode="json") for filing in self.pair],
                "chunks": [[{"id": int(chunk["id"]), "content": chunk["content"]} for chunk in chunks]
                           for chunks in self.chunk_sets]}


# ------------------------------------------------------------------ gather --

def _filing_identity(row: dict) -> FilingIdentity:
    return documents._identity(
        {key: row[key] for key in ("ticker", "company", "cik", "accession", "form", "filing_date", "report_date")},
        dict(id=row["document_id"], filename=row["filename"], doc_type=row["doc_type"], url=row["url"]),
        synthetic=False)


def _live_pair(connection, ticker: str) -> list[FilingIdentity]:
    # Repeated filings for one fiscal period are not a year-over-year pair.
    rows = documents._query(connection, f"""
        select distinct on (f.report_date)
               co.ticker, co.name as company, co.cik, f.accession, f.form,
               f.filing_date, f.report_date, d.id as document_id, d.filename, d.doc_type, d.url
        from filings f join companies co on co.cik = f.cik
        join documents d on d.accession = f.accession and d.doc_type = 'primary'
        where f.cik = {documents._COMPANY_CIK} and f.form = '10-K'
          and f.status = 'ingested' and f.report_date is not null
        order by f.report_date desc, f.filing_date desc, f.accession desc, d.id asc limit 2
    """, (ticker, ticker))
    return [_filing_identity(row) for row in rows]


def _risk_chunks(connection, filing: FilingIdentity) -> list[dict]:
    return documents._query(connection, """
        select id, ordinal, header, content from chunks
        where document_id = %s and accession = %s and section_label = '1A'
        order by ordinal, id limit %s
    """, (filing.document_id, filing.accession, MAX_CHUNKS + 1))


def _section_chunks(connection, filing: FilingIdentity, label: str) -> list[dict]:
    """One filing's passages for a section label, in reading order (Item 1A keeps its original query)."""
    if label == "1A":
        return _risk_chunks(connection, filing)
    return documents._query(connection, """
        select id, ordinal, header, content from chunks
        where document_id = %s and accession = %s and section_label = %s
        order by ordinal, id limit %s
    """, (filing.document_id, filing.accession, label, MAX_CHUNKS + 1))


def _selected_live_pair(connection, ticker: str, accession: str,
                        subject: str = "risk headings") -> list[FilingIdentity]:
    """An older reader selection cannot silently become the latest filing pair."""
    selected = documents._live_filing(connection, ticker, accession, None)
    if selected["form"] != "10-K" or selected.get("report_date") is None:
        raise LookupError(f"Select an indexed 10-K with a fiscal period to compare its {subject}.")
    primary = next((document for document in documents._live_documents(connection, accession)
                    if document["doc_type"] == "primary"), None)
    if primary is None:
        raise LookupError("The selected annual report has no indexed primary document.")
    pair = [documents._identity(selected, primary, synthetic=False)]
    rows = documents._query(connection, f"""
        select co.ticker, co.name as company, co.cik, f.accession, f.form,
               f.filing_date, f.report_date, d.id as document_id, d.filename, d.doc_type, d.url
        from filings f join companies co on co.cik = f.cik
        join documents d on d.accession = f.accession and d.doc_type = 'primary'
        where f.cik = {documents._COMPANY_CIK} and f.form = '10-K'
          and f.status = 'ingested' and f.report_date < %s and f.filing_date <= %s
        order by f.report_date desc, f.filing_date desc, f.accession desc, d.id asc limit 1
    """, (ticker, ticker, selected["report_date"], selected["filing_date"]))
    pair.extend(_filing_identity(row) for row in rows)
    return pair


def _latest_quarterly(connection, ticker: str) -> list[FilingIdentity]:
    rows = documents._query(connection, f"""
        select co.ticker, co.name as company, co.cik, f.accession, f.form,
               f.filing_date, f.report_date, d.id as document_id, d.filename, d.doc_type, d.url
        from filings f join companies co on co.cik = f.cik
        join documents d on d.accession = f.accession and d.doc_type = 'primary'
        where f.cik = {documents._COMPANY_CIK} and f.form = '10-Q'
          and f.status = 'ingested' and f.report_date is not null
        order by f.report_date desc, f.filing_date desc, f.accession desc, d.id asc limit 1
    """, (ticker, ticker))
    return [_filing_identity(row) for row in rows]


def _selected_quarterly(connection, ticker: str, accession: str) -> list[FilingIdentity]:
    selected = documents._live_filing(connection, ticker, accession, None)
    if selected["form"] != "10-Q" or selected.get("report_date") is None:
        raise LookupError("Select an indexed 10-Q with a fiscal period to compare its risk headings.")
    primary = next((document for document in documents._live_documents(connection, accession)
                    if document["doc_type"] == "primary"), None)
    if primary is None:
        raise LookupError("The selected quarterly report has no indexed primary document.")
    return [documents._identity(selected, primary, synthetic=False)]


def _earlier_periodic(connection, ticker: str, filing: FilingIdentity) -> list[FilingIdentity]:
    """Earlier 10-Q and 10-K fiscal periods filed by the filing's date, newest first."""
    rows = documents._query(connection, f"""
        select distinct on (f.report_date)
               co.ticker, co.name as company, co.cik, f.accession, f.form,
               f.filing_date, f.report_date, d.id as document_id, d.filename, d.doc_type, d.url
        from filings f join companies co on co.cik = f.cik
        join documents d on d.accession = f.accession and d.doc_type = 'primary'
        where f.cik = {documents._COMPANY_CIK} and f.form in ('10-K', '10-Q')
          and f.status = 'ingested' and f.report_date < %s and f.filing_date <= %s
        order by f.report_date desc, f.filing_date desc, f.accession desc, d.id asc limit %s
    """, (ticker, ticker, filing.report_date, filing.filing_date, LOOKBACK))
    return [_filing_identity(row) for row in rows]


def _previous_disclosure(candidates: list, chunks_of) -> tuple[list, list[list[dict]], int]:
    """The first candidate whose risk passages hold heading candidates.

    Returns ``([filing], [chunks], skipped)``. When none qualifies the nearest
    candidate is compared anyway (skipped 0), so the engine reports why
    (missing section, no headings or the passage limit); no candidates at all
    leave the comparison with one filing.
    """
    nearest = None
    for index, candidate in enumerate(candidates):
        chunks = chunks_of(candidate)
        if 0 < len(chunks) <= MAX_CHUNKS and deltas.headings_of(chunks, candidate.accession):
            return [candidate], [chunks], index
        if nearest is None:
            nearest = (candidate, chunks)
    if nearest is None:
        return [], [], 0
    return [nearest[0]], [nearest[1]], 0


def _quarterly_live(connection, ticker: str, accession: str | None) -> tuple[list, list[list[dict]], int]:
    latest = _selected_quarterly(connection, ticker, accession) if accession else _latest_quarterly(connection, ticker)
    if not latest:
        return [], [], 0
    sections = SCOPES[("10-Q", "1A")].sections
    chunks = _section_chunks(connection, latest[0], sections["10-Q"])
    prior, prior_chunks, skipped = _previous_disclosure(
        _earlier_periodic(connection, ticker, latest[0]),
        lambda filing: _section_chunks(connection, filing, sections[filing.form]))
    return latest + prior, [chunks] + prior_chunks, skipped


def _demo_pair(ticker: str, accession: str | None = None, label: str = "1A") -> tuple[list[FilingIdentity], list[list[dict]]]:
    sources = sorted((source for source in documents._demo_sources()
                      if source[0]["ticker"] == ticker and source[0]["form"] == "10-K"),
                     key=lambda source: source[0]["report_date"], reverse=True)
    if accession is not None:
        selected = next((source for source in sources if source[0]["accession"] == accession), None)
        if selected is None:
            raise LookupError("The selected annual report is unavailable for this company.")
        sources = [selected, *(source for source in sources
            if source[0]["report_date"] < selected[0]["report_date"]
            and source[0]["filing_date"] <= selected[0]["filing_date"])]
    sources = sources[:2]
    pair = [documents._identity(filing, document, synthetic=True) for filing, document, _text, _chunks in sources]
    chunks = [[chunk for chunk in values if chunk["section_label"] == label]
              for _filing, _document, _text, values in sources]
    return pair, chunks


def _demo_quarterly(ticker: str, accession: str | None = None) -> tuple[list, list[list[dict]], int]:
    sources = sorted((source for source in documents._demo_sources()
                      if source[0]["ticker"] == ticker and source[0]["form"] in ("10-K", "10-Q")),
                     key=lambda source: source[0]["report_date"], reverse=True)
    quarterly = [source for source in sources if source[0]["form"] == "10-Q"]
    if accession is not None:
        selected = next((source for source in quarterly if source[0]["accession"] == accession), None)
        if selected is None:
            raise LookupError("The selected quarterly report is unavailable for this company.")
    else:
        selected = quarterly[0] if quarterly else None
    if selected is None:
        return [], [], 0
    sections = SCOPES[("10-Q", "1A")].sections
    by_accession = {source[0]["accession"]: source for source in sources}
    candidates = [documents._identity(filing, document, synthetic=True) for filing, document, _text, _chunks in sources
                  if filing["report_date"] < selected[0]["report_date"]
                  and filing["filing_date"] <= selected[0]["filing_date"]][:LOOKBACK]

    def chunks_of(filing: FilingIdentity) -> list[dict]:
        return [chunk for chunk in by_accession[filing.accession][3] if chunk["section_label"] == sections[filing.form]]

    latest = documents._identity(selected[0], selected[1], synthetic=True)
    prior, prior_chunks, skipped = _previous_disclosure(candidates, chunks_of)
    return [latest] + prior, [chunks_of(latest)] + prior_chunks, skipped


# ------------------------------------------------------------------ engine --

def _heading(heading: deltas.Heading, filing: FilingIdentity, item: str = "1A") -> ChangeHeading:
    return ChangeHeading(text=heading.text, accession=filing.accession,
                         document_id=filing.document_id, chunk_id=heading.chunk_id,
                         item=item, source_url=filing.source_url)


def _row(status: str, newest: deltas.Heading | None, older: deltas.Heading | None,
         latest: FilingIdentity, prior: FilingIdentity, score: float | None = None,
         items: tuple[str, str] = ("1A", "1A")) -> ChangeRow:
    identity = f"{latest.accession}:{prior.accession}:{status}:{newest.text if newest else ''}:{older.text if older else ''}"
    return ChangeRow(id=hashlib.sha256(identity.encode()).hexdigest()[:16], status=status,
                     latest=_heading(newest, latest, items[0]) if newest else None,
                     prior=_heading(older, prior, items[1]) if older else None, similarity=score)


def _compare(latest: FilingIdentity, prior: FilingIdentity,
             newest: list[deltas.Heading], older: list[deltas.Heading],
             items: tuple[str, str] = ("1A", "1A")) -> tuple[list[ChangeRow], ChangeCounts]:
    added, removed, reworded, kept = deltas.compare(newest, older)
    rows = [_row("added", heading, None, latest, prior, items=items) for heading in added]
    rows.extend(_row("removed", None, heading, latest, prior, items=items) for heading in removed)
    rows.extend(_row("reworded", current, previous, latest, prior, score, items=items)
                for previous, current, score in reworded)
    excluded_latest = {id(heading) for heading in added} | {id(current) for _, current, _ in reworded}
    excluded_prior = {id(heading) for heading in removed} | {id(previous) for previous, _, _ in reworded}
    # compare() returns a count for retained headings. Recover only its retained
    # pairings from the remaining headings, preserving its greedy order/ties.
    remaining = [heading for heading in older if id(heading) not in excluded_prior]
    for current in newest:
        if id(current) in excluded_latest:
            continue
        best = max(range(len(remaining)), key=lambda index: similarity(current.normalized, remaining[index].normalized))
        previous = remaining.pop(best)
        score = similarity(current.normalized, previous.normalized)
        rows.append(_row("unchanged", current, previous, latest, prior, round(score, 3), items=items))
    counts = ChangeCounts(added=len(added), removed=len(removed), reworded=len(reworded), unchanged=kept,
                          latest_headings=len(newest), prior_headings=len(older))
    return rows, counts


def _ready_message(scope: Scope, data: ChangesInput) -> str:
    if data.synthetic:
        return scope.ready_synthetic
    if scope.form != "10-Q":
        return (scope.ready_selected if data.selected else scope.ready_latest) + scope.ready_suffix
    prior = data.pair[1]
    period = prior.report_date.isoformat() if prior.report_date else "an unreported period"
    passed = ""
    if data.skipped:
        plural = data.skipped != 1
        passed = (f"{data.skipped} nearer periodic report{'s' if plural else ''} without risk-heading candidates "
                  f"{'were' if plural else 'was'} passed over. ")
    return ((scope.ready_selected if data.selected else scope.ready_latest)
            + f" (the {prior.form} for the period ended {period}). " + passed + scope.ready_suffix)


def build_changes(data: ChangesInput) -> ChangesOut:
    """The comparison result for gathered passages: the Python reference engine."""
    scope = SCOPES[(data.form, data.item)]
    pair, chunk_sets, synthetic = data.pair, data.chunk_sets, data.synthetic
    result = ChangesOut(ticker=data.ticker, form=data.form, item=data.item,
        latest=pair[0] if pair else None, prior=pair[1] if len(pair) > 1 else None,
        comparison_available=False, reason="insufficient_filings", counts=None, rows=[],
        source="DEMO · SYNTHETIC" if synthetic else "SEC · INDEXED HEADINGS", is_synthetic=synthetic,
        availability=runtime.Availability.DEGRADED, coverage="synthetic" if synthetic else "indexed_headings",
        message=scope.insufficient_selected if data.selected else scope.insufficient_latest, method=scope.method)
    if len(pair) < 2:
        return result
    if any(len(chunks) > data.max_chunks for chunks in chunk_sets):
        return result.model_copy(update={"reason": "limit_exceeded", "message": scope.passage_limit})
    if any(not chunks for chunks in chunk_sets):
        return result.model_copy(update={"reason": "missing_section", "message": scope.missing_section})
    newest, older = [deltas.headings_of(chunks, filing.accession) for filing, chunks in zip(pair, chunk_sets)]
    if not newest or not older:
        return result.model_copy(update={"reason": "no_headings", "message": scope.no_headings})
    if max(len(newest), len(older)) > data.max_headings:
        return result.model_copy(update={"reason": "limit_exceeded", "message": scope.heading_limit})
    items = (scope.sections[pair[0].form], scope.sections[pair[1].form])
    rows, counts = _compare(pair[0], pair[1], newest, older, items)
    return result.model_copy(update={"comparison_available": True, "reason": "ready", "counts": counts, "rows": rows,
        "availability": runtime.Availability.HEALTHY, "message": _ready_message(scope, data)})


# ------------------------------------------------------------- FA_DIFF mode --

ENV_VAR = "FA_DIFF"
MODES = ("python", "rust", "shadow")
NATIVE_MODULE = "fa_ingest_native"
MISMATCH_EVENT = "fa_diff_shadow_mismatch"
RUST_FAILURE_EVENT = "fa_diff_rust_failure"
counters: Counter = Counter()
_counter_lock = threading.Lock()
_warned: set[str] = set()


def _count(kind: str) -> None:
    with _counter_lock:
        counters[kind] += 1


def _warn_once(message: str) -> None:
    if message not in _warned:
        _warned.add(message)
        log.warning(message)


@functools.cache
def _native():
    try:
        import fa_ingest_native
    except ImportError:
        return None
    return fa_ingest_native


def active_mode() -> str:
    """The engine mode this call runs: ``python``, ``rust`` or ``shadow``."""
    raw = os.environ.get(ENV_VAR)
    requested = (raw or "").strip().lower() or "python"
    if requested not in MODES:
        _warn_once(f"{ENV_VAR}={raw!r} is not one of python, rust, shadow; using python")
        return "python"
    if requested != "python" and _native() is None:
        _warn_once(f"{ENV_VAR}={requested} but {NATIVE_MODULE} is not importable; using python")
        return "python"
    return requested


def canonical(result: ChangesOut) -> str:
    """The compact JSON both engines are compared on (the golden `dumps`)."""
    return json.dumps(result.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _rust_json(data: ChangesInput) -> str:
    return _native().heading_changes(json.dumps(data.to_json(), ensure_ascii=False, separators=(",", ":")))


def _describe(data: ChangesInput) -> dict:
    return {"ticker": data.ticker, "form": data.form, "item": data.item,
            "accessions": [filing.accession for filing in data.pair]}


def _log_event(event: str, record: dict) -> None:
    """One warning whose message is the event name and the record as JSON, as FA_INGEST logs.

    The JSON is in the message because production's default handler prints only
    the message; ``extra`` keeps the record for handlers that read it.
    """
    log.warning("%s %s", event, json.dumps(record, sort_keys=True, default=str), extra={"diff": record})


def _record_failure(data: ChangesInput, mode: str, error: BaseException) -> None:
    _count("rust_failures")
    _log_event(RUST_FAILURE_EVENT, {**_describe(data), "mode": mode, "error": type(error).__name__,
                                    "message": str(error)[:500]})


def run_engine(data: ChangesInput) -> ChangesOut:
    """``build_changes`` through the engine ``FA_DIFF`` selects."""
    mode = active_mode()
    if mode == "python":
        return build_changes(data)
    _count("calls")
    if mode == "rust":
        try:
            return ChangesOut.model_validate_json(_rust_json(data))
        except Exception as error:  # noqa: BLE001 - any Rust failure falls back to the reference
            _record_failure(data, mode, error)
            return build_changes(data)
    expected = build_changes(data)
    try:
        actual = _rust_json(data)
    except Exception as error:  # noqa: BLE001
        _record_failure(data, mode, error)
        return expected
    _count("compared")
    reference = canonical(expected)
    if actual != reference:
        _count("mismatches")
        _log_event(MISMATCH_EVENT, {
            **_describe(data), "python_sha256": hashlib.sha256(reference.encode()).hexdigest(),
            "rust_sha256": hashlib.sha256(actual.encode()).hexdigest()})
    return expected


# --------------------------------------------------------------------- view --

def gather(ticker: str, accession: str | None = None, form: str = "10-K", item: str = "1A") -> ChangesInput:
    """The compared filings and their passages, from the demo sources or the read-only database."""
    scope = SCOPES[(form, item)]
    synthetic = runtime.runtime_status().effective_mode is runtime.AppMode.DEMO
    skipped = 0
    if synthetic:
        if form == "10-Q":
            pair, chunk_sets, skipped = _demo_quarterly(ticker, accession)
        else:
            pair, chunk_sets = _demo_pair(ticker, accession, label=item) if accession else _demo_pair(ticker, label=item)
    else:
        runtime.require_live_backend("filing changes")
        with documents._connection() as connection:
            if form == "10-Q":
                pair, chunk_sets, skipped = _quarterly_live(connection, ticker, accession)
            else:
                subject = "risk headings" if item == "1A" else "MD&A sentences"
                pair = (_selected_live_pair(connection, ticker, accession, subject) if accession
                        else _live_pair(connection, ticker))
                chunk_sets = [_section_chunks(connection, filing, scope.sections["10-K"]) for filing in pair]
    return ChangesInput(ticker=ticker, form=form, item=item, selected=bool(accession), synthetic=synthetic,
                        pair=pair, chunk_sets=chunk_sets, skipped=skipped)


def changes_view(ticker: str, accession: str | None = None, form: str = "10-K", item: str = "1A") -> ChangesOut:
    if (form, item) not in SCOPES:
        raise ValueError(f"Item {item} is not compared for a {form}.")
    return run_engine(gather(ticker, accession, form, item))
