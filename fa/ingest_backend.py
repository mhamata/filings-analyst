"""Choose the ingest engine per stage: Python, Rust, or Rust shadowing Python.

``FA_INGEST`` is read on each call, like ``FA_DIFF`` (api/services/changes.py):

* ``python`` (the default): every stage runs the Python original, unchanged.
  Each wrapper below then calls the original exactly as the call site did.
* ``rust``: the selected stages run ``fa_ingest_native`` (built from
  ``rust/fa-ingest-py``). Any Rust error falls back to the Python stage after a
  ``fa_ingest_rust_failure`` warning.
* ``shadow``: the Python stage runs and its result is the only one returned,
  so it is the only one written to the database or the cache. Rust then runs
  on the same input and its canonical JSON is compared with the Python
  result's. A difference is logged as one ``fa_ingest_shadow_mismatch`` record
  (stage, source, both digests, the first differing offset and JSON path, the
  Python version). Rust output is discarded.

``FA_INGEST_STAGES`` selects stages one at a time: a comma list from
``STAGES`` (unset, empty or ``all`` means every stage). A stage left out runs
Python. ``rust``/``shadow`` without an importable ``fa_ingest_native`` runs
Python after one warning, and so does an unknown mode or stage name.

Rust never affects ingestion in shadow mode: an exception, a panic
(``pyo3_runtime.PanicException`` derives from ``BaseException``) or a missing
module is caught, counted and logged, and the Python result is returned. When
the Python stage raises, Rust is not run and the exception propagates as it
would in python mode.

Rust only runs on the genuine inputs the stage reads. A call site whose Python
function was replaced (a test's monkeypatch) or whose client is not an
``EdgarClient`` (a fake) runs Python and counts the call as ``skipped``.

The JSON stages (companyfacts, submissions, filing index) read the exact bytes
``EdgarClient.get_json`` parsed, through ``EdgarClient._json_tap``. The tap is
only installed outside python mode and only records bytes on the thread that
asked for them.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Iterator
import contextlib
from datetime import datetime
import functools
import hashlib
import json
import logging
import os
import re
import sys
import threading
import time
from typing import Any

from fa import parse
from fa.edgar_client import EdgarClient

ENV_VAR = "FA_INGEST"
STAGES_VAR = "FA_INGEST_STAGES"
MODES = ("python", "rust", "shadow")
STAGES = ("facts_flatten", "submissions_filings", "press_release_pick", "html_to_text",
          "split_sections", "fiscal_label", "chunking")
NATIVE_MODULE = "fa_ingest_native"
MISMATCH_EVENT = "fa_ingest_shadow_mismatch"
RUST_FAILURE_EVENT = "fa_ingest_rust_failure"
SUMMARY_EVENT = "fa_ingest_shadow_summary"
# S5.6 class P1: html.parser changed between CPython 3.12 and 3.14, and the
# Rust label tree follows 3.14. A fiscal-label mismatch under an older Python
# is tagged with it, and with the P1 constructs found before the dei header.
P1_CLASS = "P1-html.parser-3.12-vs-3.14"
_P1_MARKERS = {
    "iframe": re.compile(r"<iframe\b", re.I), "noembed": re.compile(r"<noembed\b", re.I),
    "noframes": re.compile(r"<noframes\b", re.I), "xmp": re.compile(r"<xmp\b", re.I),
    "textarea": re.compile(r"<textarea\b", re.I), "title": re.compile(r"<title\b", re.I),
    "cdata": re.compile(r"<!\[CDATA\[", re.I), "processing-instruction": re.compile(r"<\?"),
    "short-comment": re.compile(r"<!--->?|--!>"),
}
_IX_HEADER = re.compile(r"<ix:header\b", re.I)
_DIFFERENCE_PATH_LIMIT = 64 * 1024 * 1024  # characters; larger results report the offset only

log = logging.getLogger(__name__)
counters: Counter = Counter()  # keys: (stage, kind)
_counter_lock = threading.Lock()
_warned: set[str] = set()
_local = threading.local()


# ------------------------------------------------------------------ mode --

def _count(stage: str, kind: str, amount: float = 1) -> None:
    with _counter_lock:
        counters[(stage, kind)] += amount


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


def _selected_stages() -> set[str]:
    raw = os.environ.get(STAGES_VAR)
    names = {name.strip().lower() for name in (raw or "").split(",") if name.strip()}
    if not names or names == {"all"}:
        return set(STAGES)
    unknown = names - set(STAGES)
    if unknown:
        _warn_once(f"{STAGES_VAR} names unknown stages {sorted(unknown)}; they run python")
    return names & set(STAGES)


def stage_mode(stage: str) -> str:
    """The mode this call of ``stage`` runs: ``python``, ``rust`` or ``shadow``."""
    raw = os.environ.get(ENV_VAR)
    requested = (raw or "").strip().lower() or "python"
    if requested == "python":
        return "python"
    if requested not in MODES:
        _warn_once(f"{ENV_VAR}={raw!r} is not one of python, rust, shadow; using python")
        return "python"
    if stage not in _selected_stages():
        return "python"
    if _native() is None:
        _warn_once(f"{ENV_VAR}={requested} but {NATIVE_MODULE} is not importable; using python")
        return "python"
    return requested


def counts(kind: str) -> dict[str, float]:
    """Per-stage totals of one counter kind (calls, compared, matched, mismatches,
    rust_failures, skipped, python_seconds, rust_seconds)."""
    with _counter_lock:
        return {stage: value for (stage, counted), value in counters.items() if counted == kind and value}


def summary() -> dict[str, dict[str, float]]:
    with _counter_lock:
        result: dict[str, dict[str, float]] = {}
        for (stage, kind), value in sorted(counters.items()):
            result.setdefault(stage, {})[kind] = round(value, 6) if isinstance(value, float) else value
        return result


def log_summary(context: dict | None = None) -> None:
    """One ``fa_ingest_shadow_summary`` line with the per-stage counters (outside python mode)."""
    if os.environ.get(ENV_VAR, "").strip().lower() in ("", "python") or not counters:
        return
    record = {"context": context or {}, "python_version": _python_version(), "stages": summary()}
    log.warning("%s %s", SUMMARY_EVENT, json.dumps(record, sort_keys=True, default=str),
                extra={"ingest_shadow": record})


def reset_counters() -> None:
    with _counter_lock:
        counters.clear()


def snapshot_counters() -> Counter:
    with _counter_lock:
        return Counter(counters)


def restore_counters(saved: Counter) -> None:
    with _counter_lock:
        counters.clear()
        counters.update(saved)


def _before_314() -> bool:
    """True on the interpreters whose html.parser differs from the Rust label tree (class P1)."""
    return sys.version_info[:2] < (3, 14)


def _python_version() -> str:
    return ".".join(str(part) for part in sys.version_info[:3])


# --------------------------------------------------------------- compare --

def dumps(value: Any) -> str:
    """The golden canonical JSON both engines are compared on."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _first_offset(left: str, right: str) -> int:
    limit = min(len(left), len(right))
    low, high = 0, limit
    while low < high:  # the first index where the prefixes differ
        middle = (low + high) // 2
        if left[low:middle + 1] == right[low:middle + 1]:
            low = middle + 1
        else:
            high = middle
    return low


def _first_path(left: Any, right: Any, path: str = "$") -> str | None:
    if type(left) is not type(right):
        return path
    if isinstance(left, list):
        for index, (a, b) in enumerate(zip(left, right)):
            found = _first_path(a, b, f"{path}[{index}]")
            if found:
                return found
        return f"{path}.length" if len(left) != len(right) else None
    if isinstance(left, dict):
        if list(left) != list(right):
            return f"{path}.keys"
        for key in left:
            found = _first_path(left[key], right[key], f"{path}.{key}")
            if found:
                return found
        return None
    return None if left == right else path


def first_difference(python_json: str, rust_json: str) -> dict:
    """Where two canonical JSON texts first differ: code-point offset and JSON path."""
    offset = _first_offset(python_json, rust_json)
    found: dict[str, Any] = {"offset": offset,
                             "python_context": python_json[max(0, offset - 40):offset + 40],
                             "rust_context": rust_json[max(0, offset - 40):offset + 40]}
    if max(len(python_json), len(rust_json)) <= _DIFFERENCE_PATH_LIMIT:
        try:
            found["path"] = _first_path(json.loads(python_json), json.loads(rust_json))
        except ValueError:
            found["path"] = None
    return found


def _p1_markers(html: str) -> list[str]:
    header = _IX_HEADER.search(html)
    head = html[:header.start()] if header else html
    return [name for name, pattern in _P1_MARKERS.items() if pattern.search(head)]


def _record_mismatch(stage: str, source: dict, python_json: str, rust_json: str,
                     tags: dict | None = None) -> None:
    record = {"stage": stage, "source": source, "python_version": _python_version(),
              "python_sha256": _sha256(python_json), "rust_sha256": _sha256(rust_json),
              "python_chars": len(python_json), "rust_chars": len(rust_json),
              "first_difference": first_difference(python_json, rust_json), **(tags or {})}
    log.warning("%s %s", MISMATCH_EVENT, json.dumps(record, sort_keys=True, default=str),
                extra={"ingest_shadow": record})


def _record_failure(stage: str, mode: str, source: dict, error: BaseException) -> None:
    _count(stage, "rust_failures")
    record = {"stage": stage, "mode": mode, "source": source, "python_version": _python_version(),
              "error": type(error).__name__, "message": str(error)[:500]}
    log.warning("%s %s", RUST_FAILURE_EVENT, json.dumps(record, sort_keys=True, default=str),
                extra={"ingest_shadow": record})


def _as_text(value: Any) -> str:
    """A compared value as text: canonical JSON and plain text as they are, None as ``null``."""
    return value if isinstance(value, str) else dumps(value)


def _fatal(error: BaseException) -> bool:
    return isinstance(error, (KeyboardInterrupt, SystemExit, GeneratorExit))


def run_stage(stage: str, *, source: dict, python: Callable[[], Any],
              rust: Callable[[Any], str | None] | None,
              canonical: Callable[[Any], str | None],
              from_rust: Callable[[str | None], Any],
              tags: Callable[[], dict] | None = None) -> Any:
    """One stage call through the engine ``FA_INGEST`` selects.

    ``python()`` is the original call. ``rust(native)`` returns the native
    result (canonical JSON, a str or None), or ``rust`` is None when Rust
    cannot see this input (``skipped``). ``canonical(python_result)`` renders
    the Python result like Rust; ``from_rust(native_result)`` builds the
    Python value rust mode returns.
    """
    mode = stage_mode(stage)
    if mode == "python":
        return python()
    _count(stage, "calls")
    if rust is None:
        _count(stage, "skipped")
        return python()
    if mode == "rust":
        try:
            started = time.perf_counter()
            result = from_rust(rust(_native()))
            _count(stage, "rust_seconds", time.perf_counter() - started)
            return result
        except BaseException as error:  # noqa: BLE001 - any Rust failure falls back to the reference
            if _fatal(error):
                raise
            _record_failure(stage, mode, source, error)
            return python()
    started = time.perf_counter()
    expected = python()
    _count(stage, "python_seconds", time.perf_counter() - started)
    try:
        started = time.perf_counter()
        actual = rust(_native())
        _count(stage, "rust_seconds", time.perf_counter() - started)
        reference = canonical(expected)
    except BaseException as error:  # noqa: BLE001 - shadow never affects ingestion
        if _fatal(error):
            raise
        _record_failure(stage, mode, source, error)
        return expected
    _count(stage, "compared")
    if actual == reference:
        _count(stage, "matched")
        return expected
    _count(stage, "mismatches")
    try:
        _record_mismatch(stage, source, _as_text(reference), _as_text(actual), tags() if tags else None)
    except BaseException as error:  # noqa: BLE001 - logging a mismatch never affects ingestion
        if _fatal(error):
            raise
        log.warning("%s %s", MISMATCH_EVENT, json.dumps({"stage": stage, "source": source,
                                                         "record_error": type(error).__name__}, default=str))
    return expected


# ------------------------------------------------------------ JSON source --

def _tap(url: str, raw: bytes) -> None:
    collector = getattr(_local, "collector", None)
    if collector is not None:
        collector.append((url, raw))


@contextlib.contextmanager
def _captured_json(client: EdgarClient) -> Iterator[list[tuple[str, bytes]]]:
    """The (url, bytes) of every JSON document ``client.get_json`` parses on this thread."""
    client._json_tap = _tap
    previous = getattr(_local, "collector", None)
    _local.collector = collected = []
    try:
        yield collected
    finally:
        _local.collector = previous


def _genuine_client(client: Any, *methods: str) -> bool:
    return isinstance(client, EdgarClient) and all(
        getattr(type(client), name) is getattr(EdgarClient, name) for name in ("get_json", *methods))


# ---------------------------------------------------------------- stages --

def companyfacts_rows(client: EdgarClient, cik: int,
                      flatten: Callable[[dict, int], list[tuple]]) -> list[tuple]:
    """``flatten(client.companyfacts(cik), cik)``: the companyfacts rows ``load_companyfacts`` writes."""
    stage = "facts_flatten"
    if stage_mode(stage) == "python":
        return flatten(client.companyfacts(cik), cik)
    from fa import facts  # noqa: PLC0415 - fa.facts imports this module

    genuine = flatten is facts._companyfacts_rows and _genuine_client(client, "companyfacts")
    raw: list[tuple[str, bytes]] = []
    if genuine:
        with _captured_json(client) as raw:
            payload = client.companyfacts(cik)
    else:
        payload = client.companyfacts(cik)
    data = raw[-1][1] if raw else None
    source = {"cik": cik, "url": raw[-1][0] if raw else None}
    return run_stage(
        stage, source=source,
        python=lambda: flatten(payload, cik),
        rust=(lambda native: native.facts_flatten(data, cik)) if data is not None and type(cik) is int else None,
        canonical=lambda rows: dumps([list(row) for row in rows]),
        from_rust=lambda text: [tuple(row) for row in json.loads(text)])


def _encode_filing(filing: dict) -> dict:
    value = filing.get("acceptance_datetime")
    return {**filing, "acceptance_datetime": value.isoformat() if value is not None else None}


def _decode_filing(filing: dict) -> dict:
    value = filing["acceptance_datetime"]
    return {**filing, "acceptance_datetime": datetime.fromisoformat(value) if value is not None else None}


def iter_filings(client: EdgarClient, cik: int, forms: Iterable[str], since: str | None) -> Iterable[dict]:
    """``client.iter_filings(cik, forms, since=since)``; a list outside python mode."""
    stage = "submissions_filings"
    if stage_mode(stage) == "python":
        return client.iter_filings(cik, forms, since=since)
    genuine = _genuine_client(client, "iter_filings", "submissions")
    raw: list[tuple[str, bytes]] = []
    if genuine:
        with _captured_json(client) as raw:
            filings = list(client.iter_filings(cik, forms, since=since))
    else:
        filings = list(client.iter_filings(cik, forms, since=since))
    base_url = f"/submissions/CIK{EdgarClient.cik10(cik)}.json" if type(cik) is int else None
    bases = [index for index, (url, _) in enumerate(raw) if base_url and url.endswith(base_url)]
    usable = genuine and len(bases) == 1 and bases[0] == 0 and (since is None or isinstance(since, str))
    source = {"cik": cik, "since": since, "documents": [url for url, _ in raw]}
    return run_stage(
        stage, source=source,
        python=lambda: filings,
        rust=(lambda native: native.submissions_filings(
            cik, raw[0][1], [body for _, body in raw[1:]], sorted(forms), since)) if usable else None,
        canonical=lambda records: dumps([_encode_filing(record) for record in records]),
        from_rust=lambda text: [_decode_filing(record) for record in json.loads(text)])


def find_press_release(client: EdgarClient, cik: int, accession: str) -> str | None:
    """``client.find_press_release(cik, accession)``."""
    stage = "press_release_pick"
    if stage_mode(stage) == "python":
        return client.find_press_release(cik, accession)
    genuine = _genuine_client(client, "find_press_release", "filing_index")
    raw: list[tuple[str, bytes]] = []
    if genuine:
        with _captured_json(client) as raw:
            picked = client.find_press_release(cik, accession)
    else:
        picked = client.find_press_release(cik, accession)
    usable = genuine and len(raw) == 1 and raw[0][0].endswith("/index.json")
    return run_stage(
        stage, source={"cik": cik, "accession": accession, "url": raw[0][0] if raw else None},
        python=lambda: picked,
        rust=(lambda native: native.press_release_pick(raw[0][1])) if usable else None,
        canonical=lambda value: value,
        from_rust=lambda value: value)


def html_to_text(html: str, *, python: Callable[[str], str], source: dict) -> str:
    """``python(html)``, the ``fa.parse.html_to_text`` the call site resolved."""
    stage = "html_to_text"
    if stage_mode(stage) == "python":
        return python(html)
    genuine = python is parse.html_to_text and isinstance(html, str)
    return run_stage(
        stage, source=source, python=lambda: python(html),
        rust=(lambda native: native.html_to_text(html)) if genuine else None,
        canonical=lambda text: text, from_rust=lambda text: text)


def split_sections(text: str, doc_type: str, form: str, *, split_items: Callable,
                   split_press_release: Callable, source: dict) -> list:
    """The split ``ingest_filing`` applies: press releases by heading, filings by Item."""
    stage = "split_sections"
    if stage_mode(stage) == "python":
        return split_press_release(text) if doc_type == "ex99" else split_items(text, form)
    genuine = (split_items is parse.split_items and split_press_release is parse.split_press_release
               and isinstance(text, str) and isinstance(doc_type, str) and isinstance(form, str))
    return run_stage(
        stage, source=source,
        python=lambda: split_press_release(text) if doc_type == "ex99" else split_items(text, form),
        rust=(lambda native: native.split_sections(text, doc_type, form)) if genuine else None,
        canonical=lambda sections: dumps([{"label": s.label, "title": s.title, "ordinal": s.ordinal,
                                           "text": s.text} for s in sections]),
        from_rust=lambda text_json: [parse.Section(label=s["label"], title=s["title"], text=s["text"],
                                                   ordinal=s["ordinal"]) for s in json.loads(text_json)])


def fiscal_label(form: str, report_date: Any, fiscal_year_end: str | None, *, source_html: str | None,
                 cik: Any, python: Callable[..., str | None], source: dict) -> str | None:
    """``python(form, report_date, fiscal_year_end, source_html=..., cik=...)`` (``fiscal_label_for``)."""
    stage = "fiscal_label"
    if stage_mode(stage) == "python":
        return python(form, report_date, fiscal_year_end, source_html=source_html, cik=cik)
    from fa import ingest  # noqa: PLC0415 - fa.ingest imports this module

    genuine = (python is ingest.fiscal_label_for and isinstance(form, str)
               and (source_html is None or isinstance(source_html, str)))
    native_cik = cik if type(cik) is int and 0 < cik < 10_000_000_000 else None
    native_report = None if report_date is None else str(report_date)
    return run_stage(
        stage, source=source,
        python=lambda: python(form, report_date, fiscal_year_end, source_html=source_html, cik=cik),
        rust=(lambda native: native.fiscal_label(form, native_report, source_html, native_cik)) if genuine else None,
        canonical=lambda value: value, from_rust=lambda value: value,
        tags=lambda: ({"accepted_class_candidate": P1_CLASS, "p1_markers": _p1_markers(source_html or "")}
                      if _before_314() else {"accepted_class_candidate": None}))


_CHUNK_FIELDS = ("ordinal", "section_label", "section_title", "subsection", "parent_start", "parent_end",
                 "token_count", "header")


def split_filing(splitter: Any, sections: list, *, company: str, form: str, report_date: str | None,
                 filing_date: str, fiscal_label: str | None, source: dict) -> list:
    """``splitter.split_filing(sections, company=..., ...)``: the chunk Documents."""
    stage = "chunking"
    call = functools.partial(splitter.split_filing, sections, company=company, form=form,
                             report_date=report_date, filing_date=filing_date, fiscal_label=fiscal_label)
    if stage_mode(stage) == "python":
        return call()
    from fa.chunking import SectionAwareSplitter  # noqa: PLC0415 - keeps langchain out of import time

    genuine = (type(splitter) is SectionAwareSplitter
               and all(isinstance(section, parse.Section) for section in sections)
               and all(isinstance(value, str) for value in (company, form, filing_date))
               and all(value is None or isinstance(value, str) for value in (report_date, fiscal_label)))

    def rust(native) -> str:
        return native.chunk_filing([(s.label, s.title, s.text) for s in sections], company, form,
                                   report_date, filing_date, fiscal_label, splitter.child_tokens,
                                   splitter.overlap_tokens, splitter.parent_tokens)

    def documents(text: str) -> list:
        from langchain_core.documents import Document  # noqa: PLC0415

        return [Document(page_content=row["content"], metadata={
            "header": row["header"], "section_label": row["section_label"],
            "section_title": row["section_title"], "subsection": row["subsection"], "form": form,
            "ordinal": row["ordinal"], "token_count": row["token_count"],
            "parent_start": row["parent_start"], "parent_end": row["parent_end"]}) for row in json.loads(text)]

    return run_stage(
        stage, source=source, python=call, rust=rust if genuine else None,
        canonical=lambda docs: dumps([{**{field: d.metadata[field] for field in _CHUNK_FIELDS},
                                       "content": d.page_content} for d in docs]),
        from_rust=documents)
