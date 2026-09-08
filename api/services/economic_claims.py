"""One bounded DOL PDF snapshot; never infer a measured year from publication.

Only seasonally adjusted initial claims and their four-week average are exposed.
The narrative, regular-program table and dated history must agree. PDF download
and extraction run in a resource-limited child, away from the API process.
"""
from __future__ import annotations

import calendar
import base64
import binascii
import hashlib
import io
import json
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from api.economic_release_schemas import EconomicComparison, EconomicReading, EconomicRelease

CLAIMS_URL = "https://www.dol.gov/ui/data.pdf"
MAX_PDF_BYTES = 2_000_000
MAX_PAGES = 12
MAX_TEXT_CHARS = 150_000
MAX_PAGE_STREAM_BYTES = 4_000_000
WORKER_TIMEOUT = 18
_PDF_SLOTS = threading.BoundedSemaphore(1)
EASTERN = ZoneInfo("America/New_York")
MONTH = "(?:" + "|".join(calendar.month_name[1:]) + ")"
NUMBER = r"(?:0|[1-9]\d{0,2}(?:,\d{3})*|[1-9]\d{0,8})"
HISTORY_TITLE = "Seasonally Adjusted US Weekly UI Claims (in thousands)"


@dataclass(frozen=True)
class ClaimsDocument:
    pages: tuple[str, ...]
    sha256: str
    retrieved_at: datetime
    source_updated_at: str | None = None
    # None marks legacy text-only inputs; extracted text cannot recover originals.
    source_bytes: bytes | None = None
    source_content_type: str | None = None


def _download_pdf() -> tuple[bytes, str | None, str]:
    import requests

    started = time.monotonic()
    with requests.get(CLAIMS_URL, timeout=(3, 6), stream=True, allow_redirects=False,
                      headers={"User-Agent": "FilingsAnalyst/0.1 official weekly claims reader"}) as response:
        if response.status_code != 200 or response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/pdf":
            raise ValueError("The fixed official claims PDF is unavailable.")
        length = response.headers.get("Content-Length")
        if length and (not length.isdigit() or int(length) > MAX_PDF_BYTES):
            raise ValueError("The official claims PDF exceeds the download limit.")
        chunks, size = [], 0
        for chunk in response.iter_content(16_384):
            size += len(chunk)
            if size > MAX_PDF_BYTES or time.monotonic() - started > 10:
                raise ValueError("The official claims PDF exceeds the download limits.")
            chunks.append(chunk)
        return (b"".join(chunks), (response.headers.get("Last-Modified") or "")[:200] or None,
                response.headers["Content-Type"])


def _extract_pdf(content: bytes, *, max_pages: int = MAX_PAGES,
                 max_text_chars: int = MAX_TEXT_CHARS,
                 extraction_mode: str = "layout") -> tuple[str, ...]:
    """Shared decoder safeguards; callers may set their own bounded text view.
    Claims retain the existing 12-page/150k-character/layout defaults."""
    from pypdf import PdfReader, filters

    if not content.startswith(b"%PDF-") or len(content) > MAX_PDF_BYTES:
        raise ValueError("The claims source is not a bounded PDF.")
    # Enforce decoder limits before reading any stream, including on platforms
    # that do not implement an address-space rlimit (notably macOS).
    for setting in ("MAX_DECLARED_STREAM_LENGTH", "MAX_ARRAY_BASED_STREAM_OUTPUT_LENGTH",
                    "JBIG2_MAX_OUTPUT_LENGTH", "LZW_MAX_OUTPUT_LENGTH", "RUN_LENGTH_MAX_OUTPUT_LENGTH",
                    "ZLIB_MAX_OUTPUT_LENGTH", "FLATE_MAX_BUFFER_SIZE", "FLATE_MAX_ROW_LENGTH"):
        setattr(filters, setting, MAX_PAGE_STREAM_BYTES)
    reader = PdfReader(io.BytesIO(content), strict=True, root_object_recovery_limit=1000)
    if reader.is_encrypted or not 1 <= len(reader.pages) <= max_pages:
        raise ValueError("The claims PDF has unsupported encryption or page count.")
    pages, size = [], 0
    for page in reader.pages:
        stream = page.get_contents()
        if stream is not None and len(stream.get_data()) > MAX_PAGE_STREAM_BYTES:
            raise ValueError("The claims PDF page exceeds the decoded stream limit.")
        text = page.extract_text(extraction_mode=extraction_mode) if stream is not None else ""
        size += len(text)
        if size > max_text_chars:
            raise ValueError("The claims PDF exceeds the extracted text limit.")
        pages.append(text)
    return tuple(pages)


def _worker() -> None:
    import resource

    # Some optional PDF image decoders can launch an external helper. A worker
    # deadline must not leave a descendant running after the worker is killed.
    sys.addaudithook(_forbid_nested_processes)
    # Bound hostile compression/page trees before opening the PDF. The parent
    # also kills and reaps the child at a fixed wall deadline, including HTTP.
    resource.setrlimit(resource.RLIMIT_CPU, (8, 8))
    try:
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
    except (OSError, ValueError):
        try:
            resource.setrlimit(resource.RLIMIT_DATA, (512 * 1024 * 1024, 512 * 1024 * 1024))
        except (OSError, ValueError):
            # macOS can reject memory rlimits; decoder/input/output caps and
            # the separate process's CPU/wall deadlines still apply there.
            pass
    if sys.argv[-1] == "--download":
        content, updated, content_type = _download_pdf()
    elif sys.argv[-1] == "--extract":
        content, updated, content_type = sys.stdin.buffer.read(MAX_PDF_BYTES + 1), None, None
    else:
        raise ValueError("Unsupported claims worker operation.")
    result = {"source": "jobless_claims", "pages": _extract_pdf(content), "sha256": hashlib.sha256(content).hexdigest(),
              "retrieved_at": datetime.now(timezone.utc).isoformat(), "source_updated_at": updated,
              "source_bytes_base64": base64.b64encode(content).decode("ascii"), "source_content_type": content_type}
    sys.stdout.write(json.dumps(result))


def _forbid_nested_processes(event: str, _arguments: tuple) -> None:
    if event in {"subprocess.Popen", "os.system", "os.posix_spawn", "os.fork", "os.forkpty", "os.exec"}:
        raise ValueError("External decoder processes are not supported by the claims PDF reader.")


def _load_worker_json(output: bytes, *, max_text_chars: int) -> dict:
    # JSON escaping can use six bytes per text character; base64 has an exact
    # upper bound from the unchanged two-megabyte PDF admission limit.
    if len(output) > max_text_chars * 6 + 4 * ((MAX_PDF_BYTES + 2) // 3) + 5000:
        raise ValueError("The PDF worker exceeded the output limit.")
    def unique_fields(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("The PDF worker repeated a source field.")
            result[key] = value
        return result
    return json.loads(output, object_pairs_hook=unique_fields)


def _validated_source_bytes(value: dict, original: bytes | None) -> bytes:
    encoded, digest = value["source_bytes_base64"], value["sha256"]
    if not isinstance(encoded, str) or len(encoded) > 4 * ((MAX_PDF_BYTES + 2) // 3):
        raise ValueError("The PDF worker returned unbounded source bytes.")
    try:
        content = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValueError("The PDF worker returned invalid source byte encoding.") from error
    if (len(content) > MAX_PDF_BYTES or not content.startswith(b"%PDF-")
            or base64.b64encode(content).decode("ascii") != encoded):
        raise ValueError("The PDF worker returned unsupported or noncanonical source bytes.")
    if (not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or hashlib.sha256(content).hexdigest() != digest
            or original is not None and content != original):
        raise ValueError("The PDF source fingerprint or original input is invalid.")
    content_type = value["source_content_type"]
    # A successful download already required a PDF response header. Only an
    # explicit offline extraction has no original HTTP content type to retain.
    if original is None and content_type is None:
        raise ValueError("The downloaded PDF source content type is missing.")
    if content_type is not None and (not isinstance(content_type, str) or len(content_type) > 200
            or "\r" in content_type or "\n" in content_type
            or content_type.split(";", 1)[0].strip().lower() != "application/pdf"):
        raise ValueError("The PDF source content type is invalid.")
    return content


def _document(output: bytes, content: bytes | None) -> ClaimsDocument:
    value = _load_worker_json(output, max_text_chars=MAX_TEXT_CHARS)
    if (not isinstance(value, dict) or set(value) != {"source", "pages", "sha256", "retrieved_at", "source_updated_at", "source_bytes_base64", "source_content_type"}
            or value["source"] != "jobless_claims"):
        raise ValueError("The claims PDF worker returned an unsupported or mismatched source result.")
    pages, updated = value["pages"], value["source_updated_at"]
    if (not isinstance(pages, list) or not 1 <= len(pages) <= MAX_PAGES
            or any(not isinstance(page, str) for page in pages) or sum(map(len, pages)) > MAX_TEXT_CHARS):
        raise ValueError("The claims PDF worker returned unsupported text.")
    source_bytes = _validated_source_bytes(value, content)
    if updated is not None and (not isinstance(updated, str) or len(updated) > 200):
        raise ValueError("The claims PDF source update header is invalid.")
    if not isinstance(value["retrieved_at"], str):
        raise ValueError("The claims PDF retrieval clock is invalid.")
    retrieved = datetime.fromisoformat(value["retrieved_at"])
    if retrieved.utcoffset() is None or retrieved > datetime.now(timezone.utc):
        raise ValueError("The claims PDF retrieval clock is invalid.")
    return ClaimsDocument(tuple(pages), value["sha256"], retrieved, updated, source_bytes, value["source_content_type"])


def read_claims_pdf(content: bytes | None = None) -> ClaimsDocument:
    """Fixed source only; optional already-fetched bytes support offline checks."""
    if content is not None and (not isinstance(content, bytes) or len(content) > MAX_PDF_BYTES):
        raise ValueError("The claims PDF exceeds the input limit.")
    if not _PDF_SLOTS.acquire(blocking=False):
        raise RuntimeError("The claims source reader is busy. Retry shortly.")
    try:
        project = str(Path(__file__).resolve().parents[2])
        script = "import runpy,sys;sys.path.insert(0," + repr(project) + ");runpy.run_module('api.services.economic_claims',run_name='__main__')"
        result = subprocess.run([sys.executable, "-I", "-c", script, "--extract" if content is not None else "--download"],
            input=content, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=WORKER_TIMEOUT,
            check=True, cwd=project)
        # Parent validation now retains and verifies the exact child input;
        # the previous text/hash-only wire response could not preserve it.
        return _document(result.stdout, content)
    finally:
        _PDF_SLOTS.release()


def _compact(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _number(text: str) -> int:
    value = int(text.replace(",", ""))
    if not 0 <= value <= 100_000_000:
        raise ValueError("The claims count is outside the supported range.")
    return value


def _measure(text: str, *, average: bool) -> tuple[dict, str]:
    name = "average" if average else "level"
    prefix = "The 4-week moving average" if average else "the advance figure for seasonally adjusted initial claims"
    match = re.match(rf"{prefix} was (?P<current>{NUMBER}), (?:(?:an increase|a decrease) of (?P<delta>{NUMBER})|unchanged) from the previous week's (?P<basis>revised|unrevised) {name}(?: of (?P<prior>{NUMBER}))?\.\s*", text)
    if not match:
        raise ValueError("The initial claims statement has an unsupported value or comparison basis.")
    change = _number(match["delta"]) if match["delta"] else 0
    if "a decrease of" in match[0]:
        change = -change
    rest = text[match.end():]
    revision = re.match(rf"The previous week's {name} was revised (?P<direction>up|down) by (?P<delta>{NUMBER}) from (?P<before>{NUMBER}) to (?P<after>{NUMBER})\.\s*", rest)
    explicit = re.match(rf"The previous week's {name} was unrevised at (?P<prior>{NUMBER})\.\s*", rest)
    before = prior = None
    if revision:
        if match["basis"] != "revised":
            raise ValueError("A prior-week revision contradicts its stated basis.")
        before, prior = _number(revision["before"]), _number(revision["after"])
        revision_delta = _number(revision["delta"]) * (1 if revision["direction"] == "up" else -1)
        if prior - before != revision_delta or revision_delta == 0:
            raise ValueError("The prior-week revision arithmetic disagrees.")
        rest = rest[revision.end():]
    elif explicit:
        if match["basis"] != "unrevised":
            raise ValueError("A prior-week value contradicts its revision label.")
        prior = _number(explicit["prior"])
        rest = rest[explicit.end():]
    elif match["basis"] == "revised":
        raise ValueError("A revised prior-week reading has no explicit revision values.")
    if match["prior"]:
        printed_prior = _number(match["prior"])
        if prior is not None and prior != printed_prior:
            raise ValueError("The narrative has conflicting prior-week values.")
        prior = printed_prior
    return {"value": _number(match["current"]), "change": change, "prior": prior,
            "before": before, "basis": match["basis"], "excerpt": text[:len(text) - len(rest)].strip()}, rest


def _publication(first: str, now: datetime, retrieved: datetime) -> datetime:
    pattern = rf"TRANSMISSION OF MATERIALS IN THIS RELEASE IS EMBARGOED UNTIL (?P<hour>\d{{1,2}}):(?P<minute>\d{{2}}) (?P<meridiem>A\.M\.|P\.M\.) \(Eastern\) (?P<weekday>Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), (?P<month>{MONTH}) (?P<day>\d{{1,2}}), (?P<year>20\d{{2}})"
    matches = list(re.finditer(pattern, _compact(first)))
    if len(matches) != 1 or first.count("EMBARGOED UNTIL") != 1:
        raise ValueError("The claims PDF needs one explicit full publication date and Eastern time.")
    match = matches[0]
    clock_line = match[0].split("EMBARGOED UNTIL ", 1)[1]
    publication_block = _compact(first).split("EMBARGOED UNTIL", 1)[1].split("UNEMPLOYMENT INSURANCE WEEKLY CLAIMS", 1)[0].strip()
    if publication_block != clock_line:
        raise ValueError("The claims publication block has an unsupported qualifier or layout.")
    hour, minute = int(match["hour"]), int(match["minute"])
    if not 1 <= hour <= 12 or not 0 <= minute <= 59:
        raise ValueError("The claims publication clock is invalid.")
    hour = hour % 12 + (12 if match["meridiem"] == "P.M." else 0)
    published = datetime(int(match["year"]), list(calendar.month_name).index(match["month"]), int(match["day"]), hour, minute, tzinfo=EASTERN)
    if published.strftime("%A") != match["weekday"] or published > now or published > retrieved or published.replace(fold=1).utcoffset() != published.utcoffset():
        raise ValueError("The claims publication date is inconsistent or still in the future.")
    return published


def _history(pages: tuple[str, ...]) -> tuple[list[dict], int]:
    candidates = [(index, page) for index, page in enumerate(pages) if HISTORY_TITLE in page]
    if len(candidates) != 1:
        raise ValueError("The claims PDF needs one full-date seasonally adjusted history table.")
    index, page = candidates[0]
    if page.count(HISTORY_TITLE) != 1:
        raise ValueError("The claims history table is duplicated.")
    rows, header = [], []
    for line in page.splitlines():
        match = re.fullmatch(rf"\s*({MONTH}) (\d{{1,2}}), (20\d{{2}})\s+(.+?)\s*", line)
        if match:
            values = match[4].split()
            if len(values) not in (3, 7) or any(not re.fullmatch(r"-?\d[\d,]*(?:\.\d{1,2})?", value) for value in values):
                raise ValueError("The claims history row has unsupported columns.")
            counts = [Decimal(value.replace(",", "")) * 1000 for value in values[:3]]
            if any(value != value.to_integral() or abs(value) > 100_000_000 for value in counts) or counts[0] < 0 or counts[2] < 0:
                raise ValueError("The claims history units or values are invalid.")
            rows.append({"date": date(int(match[3]), list(calendar.month_name).index(match[1]), int(match[2])),
                         "claims": int(counts[0]), "change": int(counts[1]), "average": int(counts[2]), "text": _compact(line)})
        elif not rows:
            header.append(line)
        elif line.strip() and not re.fullmatch(r"\d{1,2}", line.strip()):
            raise ValueError("The claims history includes an unsupported row or qualifier.")
    expected = HISTORY_TITLE + " Change Change from from Initial Prior 4-Week Insured Prior 4-Week Week Ending Claims Week Average Unemployment Week Average IUR"
    if _compact(" ".join(header)) != expected or not 5 <= len(rows) <= 70:
        raise ValueError("The claims history column identities are unsupported.")
    if any(current["date"] <= prior["date"] for prior, current in zip(rows, rows[1:])):
        raise ValueError("The claims history contains duplicate or unordered dates.")
    return rows, index + 1


def _summary_table(pages: tuple[str, ...], current: dict, prior: dict, measured: date) -> None:
    title = "UNEMPLOYMENT INSURANCE DATA FOR REGULAR STATE PROGRAMS"
    candidates = [page for page in pages if title in page]
    if len(candidates) != 1:
        raise ValueError("The regular-program claims table is missing or duplicated.")
    parts = re.split(r"\bWEEK ENDING\b", _compact(candidates[0]))
    if len(parts) < 3 or parts[0].count(title) != 1:
        raise ValueError("The claims summary table has unsupported weekly groups.")
    section = parts[1].strip()
    dates = re.match(rf"({MONTH}) (\d{{1,2}}) ({MONTH}) (\d{{1,2}}) Change ({MONTH}) (\d{{1,2}}) Prior Year(?:\s*1)?\s+", section)
    if not dates or (list(calendar.month_name).index(dates[1]), int(dates[2]), list(calendar.month_name).index(dates[3]), int(dates[4])) != (measured.month, measured.day, prior["date"].month, prior["date"].day):
        raise ValueError("The claims summary dates disagree with the full-date table.")
    for label, field in (("Initial Claims (SA)", "claims"), ("4-Wk Moving Average (SA)", "average")):
        matches = list(re.finditer(re.escape(label) + rf" ({NUMBER}) ({NUMBER}) ([+-]?{NUMBER}) (?={NUMBER})", section))
        if len(matches) != 1:
            raise ValueError("The claims summary has missing or ambiguous seasonally adjusted values.")
        match = matches[0]
        values = [int(value.replace(",", "")) for value in match.groups()]
        if values != [current[field], prior[field], current[field] - prior[field]]:
            raise ValueError("The claims narrative and regular-program table disagree.")


def parse_claims(document: ClaimsDocument, *, now: datetime) -> EconomicRelease:
    if not document.pages or len(document.pages) > MAX_PAGES or sum(map(len, document.pages)) > MAX_TEXT_CHARS:
        raise ValueError("The claims PDF text exceeds the supported limits.")
    if not re.fullmatch(r"[0-9a-f]{64}", document.sha256) or document.retrieved_at.tzinfo is None or now.tzinfo is None:
        raise ValueError("The claims snapshot lacks a verified fingerprint or retrieval clock.")
    if re.search(r"\b(?:CORRECTED|CORRECTION|ERRATUM|WITHDRAWN|SUPERSEDED|REISSUED|REVISED RELEASE)\b", " ".join(document.pages), re.I):
        raise ValueError("A corrected or qualified claims release needs separate source review.")
    whole = _compact(" ".join(document.pages))
    if whole.count("EMBARGOED UNTIL") != 1 or len(re.findall(r"advance figure for seasonally adjusted initial claims", whole, re.I)) != 1:
        raise ValueError("The claims PDF contains duplicate publication or initial-claims statements.")
    first = _compact(document.pages[0])
    average_roots = r"The 4-week moving average was"
    if len(re.findall(average_roots, whole, re.I)) != len(re.findall(average_roots, first, re.I)) or len(re.findall(average_roots, first, re.I)) > 2:
        raise ValueError("The claims PDF contains an additional moving-average statement.")
    published = _publication(document.pages[0], now, document.retrieved_at)
    if first.count("UNEMPLOYMENT INSURANCE WEEKLY CLAIMS") != 1 or first.count("SEASONALLY ADJUSTED DATA") != 1:
        raise ValueError("The first page does not identify the expected claims release.")
    section = first.split("SEASONALLY ADJUSTED DATA", 1)[1]
    sections = section.split("The advance seasonally adjusted insured", 1)
    if len(sections) != 2:
        raise ValueError("The initial-claims narrative boundary is unsupported.")
    opening = re.fullmatch(rf"\s*In the week ending ({MONTH}) (\d{{1,2}}), (.+)", sections[0].strip())
    if not opening:
        raise ValueError("The initial claims reference week is missing or ambiguous.")
    initial, rest = _measure(opening[3], average=False)
    average, rest = _measure(rest, average=True)
    if rest.strip():
        raise ValueError("The initial claims narrative contains conflicting or unsupported statements.")
    rows, history_page = _history(document.pages)
    current, prior = rows[-1], rows[-2]
    measured = current["date"]
    if (measured.month, measured.day) != (list(calendar.month_name).index(opening[1]), int(opening[2])) or not 0 < (published.date() - measured).days <= 14:
        raise ValueError("The full-date history does not identify the published reference week.")
    window = rows[-5:]
    if any((right["date"] - left["date"]).days != 7 or right["claims"] - left["claims"] != right["change"] for left, right in zip(window, window[1:])):
        raise ValueError("The source weeks or initial claims changes do not reconcile.")
    if sum(row["claims"] for row in window[1:]) != current["average"] * 4 or sum(row["claims"] for row in window[:4]) != prior["average"] * 4:
        raise ValueError("The printed current or prior four-week average does not reconcile.")
    readings = []
    for key, label, field, basis, reading in (("initial_claims", "Initial jobless claims", "claims", "weekly_level", initial),
            ("initial_claims_four_week_average", "Initial claims · four-week moving average", "average", "four_week_average", average)):
        prior_value = prior[field]
        if reading["value"] != current[field] or reading["value"] - prior_value != reading["change"] or (reading["prior"] is not None and reading["prior"] != prior_value):
            raise ValueError("The narrative and dated claims history disagree.")
        period_label = f"Week ending {prior['date']:%B} {prior['date'].day}, {prior['date'].year}"
        readings.append(EconomicReading(id=key, label=label, value=reading["value"], unit="claims", change_basis=basis,
            seasonal_adjustment="seasonally_adjusted", change_from_prior_period=reading["change"],
            prior_period=EconomicComparison(value=prior_value, period_label=period_label, estimate_stage=reading["basis"],
                note=f"Prior week's {reading['basis']} {field}, as printed in this release. " + reading["excerpt"]),
            prior_period_unrevised=EconomicComparison(value=reading["before"], period_label=period_label, estimate_stage="before_revision",
                note="Earlier reading for the prior week, quoted in this release's revision statement; not an earlier estimate for the current week.") if reading["before"] is not None else None,
            source_excerpt=reading["excerpt"] + f" Full-date history, page {history_page}, in thousands: " + current["text"] + "; " + prior["text"]))
    _summary_table(document.pages, current, prior, measured)
    return EconomicRelease(id=f"dol-initial-claims-{published.date()}-{document.sha256[:16]}", family="jobless_claims",
        title="Unemployment Insurance Weekly Claims", published_at=published.astimezone(timezone.utc),
        reference_period_label=f"Week ending {measured:%B} {measured.day}, {measured.year}", reference_period_basis="week_ending",
        reference_period_end=measured, estimate_stage="weekly_release", is_latest_release=True, readings=readings,
        source_url=CLAIMS_URL, release_url=CLAIMS_URL, retrieved_at=document.retrieved_at, source_updated_at=document.source_updated_at,
        vintage_note="Snapshot of the latest available DOL PDF when retrieved. Current advance readings and the prior week's revisions are printed together; this is not an immutable original release vintage or a complete revised time series.",
        notes=["The source URL is mutable and can later serve a different weekly release. This snapshot is identified by retrieval time and the downloaded PDF's hash.",
               "PDF SHA-256: " + document.sha256,
               f"Measured year and week-ending dates come from the full-date table on page {history_page}; no week-start dates are inferred.",
               "Only seasonally adjusted initial claims and their four-week average are covered. Insured unemployment and unadjusted claims are excluded.",
               "Current and prior four-week averages reconcile the same snapshot's five most recent weekly initial-claims rows. No consensus forecasts or historical release archive are supplied."])


if __name__ == "__main__":
    _worker()
