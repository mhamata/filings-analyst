"""FA_INGEST: the per-stage ingest engine switch and its shadow comparison (fa/ingest_backend.py).

These tests use a stand-in native module, so they run without fa_ingest_native.
tests/test_ingest_backend_native.py runs the real binding on the tier S inputs.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from fa import facts, ingest, ingest_backend, parse
from fa.edgar_client import EdgarClient


class Panic(BaseException):
    """Stands in for pyo3_runtime.PanicException, which derives from BaseException."""


class FakeNative:
    """A fa_ingest_native stand-in: each stage answers what a test sets, or raises it."""

    def __init__(self, **answers):
        self.answers = answers
        self.calls: list[str] = []

    def __getattr__(self, name):
        if name not in self.answers:
            raise AttributeError(name)

        def call(*_args, **_kwargs):
            self.calls.append(name)
            answer = self.answers[name]
            if isinstance(answer, BaseException):
                raise answer
            return answer
        return call


class OfflineClient(EdgarClient):
    """EdgarClient's own JSON and filing code over a fixed URL -> bytes map (no network, no cache)."""

    def __init__(self, blobs: dict[str, bytes]):  # noqa: D107 - no session, no cache dir
        self.blobs = blobs
        self.cache = Path("/nonexistent/fa-ingest-backend-test-cache")

    def get(self, url, ttl_seconds=None, retries=4):
        return self.blobs[url]


class Cursor:
    def __init__(self, connection):
        self.connection = connection
        self.rowcount = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def executemany(self, _statement, rows):
        self.connection.written.extend(rows)
        self.rowcount = 0  # nothing inserted, so no corpus version is advanced


class Connection:
    def __init__(self):
        self.written: list[tuple] = []

    def cursor(self):
        return Cursor(self)

    def execute(self, _statement, params):
        self.written.append(params)
        return type("Result", (), {"rowcount": 0})()

    def commit(self):
        pass


CIK = 320193
FACTS_URL = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{CIK:010d}.json"
FACTS = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
    {"val": 10, "end": "2024-09-28", "fy": 2024, "fp": "FY", "form": "10-K", "filed": "2024-11-01",
     "accn": "0000320193-24-000123"},
    {"val": None, "end": "2024-06-29"},
    {"val": 2.5, "start": "2024-01-01", "end": "2024-06-29", "frame": "CY2024Q2"}]}}}}}
PYTHON_ROWS = facts._companyfacts_rows(FACTS, CIK)
PYTHON_JSON = ingest_backend.dumps([list(row) for row in PYTHON_ROWS])
OTHER_JSON = ingest_backend.dumps([[CIK, "us-gaap", "Revenues", "USD", 11, None, "2024-09-28",
                                    2024, "FY", None, "10-K", "2024-11-01", "0000320193-24-000123"]])


@pytest.fixture
def engine(monkeypatch):
    """Set FA_INGEST (and optionally the stages) and install a native stand-in; counters start at zero."""
    saved = ingest_backend.snapshot_counters()
    ingest_backend.reset_counters()
    monkeypatch.delenv(ingest_backend.ENV_VAR, raising=False)
    monkeypatch.delenv(ingest_backend.STAGES_VAR, raising=False)
    monkeypatch.setattr(ingest_backend, "_warned", set())

    def set_engine(mode: str | None, native=None, stages: str | None = None):
        if mode is not None:
            monkeypatch.setenv(ingest_backend.ENV_VAR, mode)
        if stages is not None:
            monkeypatch.setenv(ingest_backend.STAGES_VAR, stages)
        monkeypatch.setattr(ingest_backend, "_native", lambda: native)
        return native
    yield set_engine
    ingest_backend.restore_counters(saved)


def _load(client: EdgarClient) -> Connection:
    connection = Connection()
    facts.load_companyfacts(connection, client, CIK)
    return connection


def _client() -> OfflineClient:
    return OfflineClient({FACTS_URL: json.dumps(FACTS).encode()})


# ------------------------------------------------------------------ modes --

def test_python_is_the_default_and_never_loads_the_native_module(engine):
    native = engine(None, FakeNative(facts_flatten=AssertionError("rust must not run")))
    assert _load(_client()).written == PYTHON_ROWS
    assert native.calls == [] and ingest_backend.summary() == {}


@pytest.mark.parametrize("mode", ["rust", "shadow"])
def test_a_missing_native_module_runs_python_after_one_warning(engine, mode, caplog):
    engine(mode, None)
    with caplog.at_level(logging.WARNING, logger="fa.ingest_backend"):
        assert _load(_client()).written == PYTHON_ROWS
        assert _load(_client()).written == PYTHON_ROWS
    assert [record.getMessage() for record in caplog.records] == [
        f"FA_INGEST={mode} but fa_ingest_native is not importable; using python"]


def test_an_unknown_mode_runs_python_after_one_warning(engine, caplog):
    native = engine("fortran", FakeNative(facts_flatten=OTHER_JSON))
    with caplog.at_level(logging.WARNING, logger="fa.ingest_backend"):
        assert _load(_client()).written == PYTHON_ROWS
    assert native.calls == [] and "is not one of python, rust, shadow" in caplog.text


def test_the_mode_is_read_on_each_call(engine, monkeypatch):
    native = engine("python", FakeNative(facts_flatten=OTHER_JSON))
    assert _load(_client()).written == PYTHON_ROWS
    monkeypatch.setenv(ingest_backend.ENV_VAR, "rust")
    assert _load(_client()).written == [tuple(row) for row in json.loads(OTHER_JSON)]
    assert native.calls == ["facts_flatten"]


def test_stages_left_out_of_fa_ingest_stages_run_python(engine):
    native = engine("rust", FakeNative(facts_flatten=OTHER_JSON), stages="html_to_text,chunking")
    assert _load(_client()).written == PYTHON_ROWS
    assert native.calls == []


def test_unknown_stage_names_are_warned_about_and_ignored(engine, caplog):
    native = engine("rust", FakeNative(facts_flatten=OTHER_JSON), stages="facts_flatten,fortran")
    with caplog.at_level(logging.WARNING, logger="fa.ingest_backend"):
        assert _load(_client()).written == [tuple(row) for row in json.loads(OTHER_JSON)]
    assert native.calls == ["facts_flatten"] and "unknown stages ['fortran']" in caplog.text


def test_rust_mode_writes_the_rust_rows(engine):
    engine("rust", FakeNative(facts_flatten=PYTHON_JSON))
    written = _load(_client()).written
    assert written == PYTHON_ROWS and all(type(row) is tuple for row in written)
    assert ingest_backend.counts("calls") == {"facts_flatten": 1}


@pytest.mark.parametrize("failure", [ValueError("EngineError: KeyError: 'facts'"), Panic("rust panicked")])
def test_rust_mode_falls_back_to_python_on_a_rust_error_or_panic(engine, failure, caplog):
    engine("rust", FakeNative(facts_flatten=failure))
    with caplog.at_level(logging.WARNING, logger="fa.ingest_backend"):
        assert _load(_client()).written == PYTHON_ROWS
    assert ingest_backend.counts("rust_failures") == {"facts_flatten": 1}
    assert ingest_backend.RUST_FAILURE_EVENT in caplog.text


# ----------------------------------------------------------------- shadow --

def test_shadow_writes_only_the_python_rows_when_rust_agrees(engine):
    native = engine("shadow", FakeNative(facts_flatten=PYTHON_JSON))
    assert _load(_client()).written == PYTHON_ROWS
    assert native.calls == ["facts_flatten"]
    assert ingest_backend.counts("matched") == {"facts_flatten": 1}
    assert ingest_backend.counts("mismatches") == {}


def test_shadow_writes_only_the_python_rows_when_rust_differs(engine):
    engine("shadow", FakeNative(facts_flatten=OTHER_JSON))
    assert _load(_client()).written == PYTHON_ROWS
    assert ingest_backend.counts("mismatches") == {"facts_flatten": 1}


def test_shadow_logs_a_structured_mismatch_record(engine, caplog):
    engine("shadow", FakeNative(facts_flatten=OTHER_JSON))
    with caplog.at_level(logging.WARNING, logger="fa.ingest_backend"):
        _load(_client())
    [record] = [r for r in caplog.records if r.getMessage().startswith(ingest_backend.MISMATCH_EVENT)]
    body = json.loads(record.getMessage().split(" ", 1)[1])
    assert body == record.ingest_shadow
    assert body["stage"] == "facts_flatten"
    assert body["source"] == {"cik": CIK, "url": FACTS_URL}
    assert body["python_sha256"] == ingest_backend._sha256(PYTHON_JSON)
    assert body["rust_sha256"] == ingest_backend._sha256(OTHER_JSON)
    assert body["first_difference"]["path"] == "$[0][4]"
    assert body["first_difference"]["offset"] == PYTHON_JSON.index("10,") + 1
    assert body["python_version"].count(".") == 2


@pytest.mark.parametrize("failure", [ValueError("EngineError: Unsupported"), Panic("rust panicked")])
def test_shadow_ignores_a_rust_error_or_panic(engine, failure, caplog):
    engine("shadow", FakeNative(facts_flatten=failure))
    with caplog.at_level(logging.WARNING, logger="fa.ingest_backend"):
        assert _load(_client()).written == PYTHON_ROWS
    assert ingest_backend.counts("rust_failures") == {"facts_flatten": 1}
    assert ingest_backend.counts("compared") == {}
    assert ingest_backend.RUST_FAILURE_EVENT in caplog.text


def test_shadow_lets_a_python_error_propagate_without_running_rust(engine):
    native = engine("shadow", FakeNative(facts_flatten=PYTHON_JSON))
    client = OfflineClient({FACTS_URL: b'{"facts": {"us-gaap": {"Revenues": {"units": []}}}}'})
    with pytest.raises(AttributeError):
        _load(client)
    assert native.calls == []


def test_shadow_never_stops_on_keyboard_interrupt_handling(engine):
    engine("shadow", FakeNative(facts_flatten=KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        _load(_client())


def test_a_fake_client_or_replaced_stage_is_skipped(engine):
    native = engine("shadow", FakeNative(facts_flatten=OTHER_JSON, html_to_text="rust text"))

    class Fake:
        def companyfacts(self, _cik):
            return FACTS
    assert _load(Fake()).written == PYTHON_ROWS
    assert ingest_backend.html_to_text("<p>x</p>", python=lambda html: "replaced", source={}) == "replaced"
    assert native.calls == []
    assert ingest_backend.counts("skipped") == {"facts_flatten": 1, "html_to_text": 1}


def test_the_json_tap_sees_the_parsed_bytes_only_inside_a_capture(engine):
    engine("shadow", FakeNative(facts_flatten=PYTHON_JSON))
    client = _client()
    _load(client)
    assert client._json_tap is ingest_backend._tap
    assert client.companyfacts(CIK) == FACTS  # outside a capture the tap records nothing
    assert getattr(ingest_backend._local, "collector", None) is None


# ----------------------------------------------------------- other stages --

SUBMISSIONS_URL = f"https://data.sec.gov/submissions/CIK{CIK:010d}.json"
SUBMISSIONS = {"name": "Apple Inc.", "filings": {"recent": {
    "accessionNumber": ["0000320193-24-000123", "0000320193-24-000100"], "form": ["10-K", "8-K"],
    "filingDate": ["2024-11-01", "2024-08-01"], "reportDate": ["2024-09-28", ""],
    "acceptanceDateTime": ["2024-11-01T06:01:36.000Z", None], "primaryDocument": ["a.htm", "b.htm"],
    "items": ["", "2.02,9.01"], "isXBRL": [1, 0]}}}


def test_register_filings_registers_the_python_filings_in_shadow(engine):
    client = OfflineClient({SUBMISSIONS_URL: json.dumps(SUBMISSIONS).encode()})
    python = list(client.iter_filings(CIK, ingest.INGEST_FORMS))
    native = engine("shadow", FakeNative(submissions_filings=ingest_backend.dumps(
        [ingest_backend._encode_filing(filing) for filing in python])))
    connection = Connection()
    ingest.register_filings(connection, client, CIK, "")
    assert [params[0] for params in connection.written if len(params) == 8] == ["0000320193-24-000123", "0000320193-24-000100"]
    assert native.calls == ["submissions_filings"]
    assert ingest_backend.counts("matched") == {"submissions_filings": 1}


def test_rust_filings_decode_to_the_python_filings(engine):
    client = OfflineClient({SUBMISSIONS_URL: json.dumps(SUBMISSIONS).encode()})
    python = list(client.iter_filings(CIK, ingest.INGEST_FORMS))
    engine("rust", FakeNative(submissions_filings=ingest_backend.dumps(
        [ingest_backend._encode_filing(filing) for filing in python])))
    assert ingest_backend.iter_filings(client, CIK, ingest.INGEST_FORMS, None) == python


def test_document_stages_return_python_values_in_shadow(engine):
    html = "<html><body><p>Item 1A. Risk Factors</p><p>Text.</p></body></html>"
    native = engine("shadow", FakeNative(html_to_text="different", split_sections="[]", fiscal_label="FY2024"))
    source = {"accession": "x"}
    text = ingest_backend.html_to_text(html, python=parse.html_to_text, source=source)
    assert text == parse.html_to_text(html)
    sections = ingest_backend.split_sections(text, "primary", "10-K", split_items=parse.split_items,
                                             split_press_release=parse.split_press_release, source=source)
    assert sections == parse.split_items(text, "10-K")
    assert ingest_backend.fiscal_label("10-K", "2024-09-28", None, source_html=html, cik=CIK,
                                       python=ingest.fiscal_label_for, source=source) is None
    assert native.calls == ["html_to_text", "split_sections", "fiscal_label"]
    assert ingest_backend.counts("mismatches") == {"html_to_text": 1, "split_sections": 1, "fiscal_label": 1}


def test_fiscal_label_mismatches_carry_the_python_version_class(engine, monkeypatch, caplog):
    engine("shadow", FakeNative(fiscal_label="FY2024"))
    monkeypatch.setattr(ingest_backend, "_before_314", lambda: True)
    html = "<html><head><title>10-K</title></head><iframe><ix:header></ix:header></html>"
    with caplog.at_level(logging.WARNING, logger="fa.ingest_backend"):
        ingest_backend.fiscal_label("10-K", "2024-09-28", None, source_html=html, cik=CIK,
                                    python=ingest.fiscal_label_for, source={"accession": "x"})
    [record] = [r.ingest_shadow for r in caplog.records if r.getMessage().startswith(ingest_backend.MISMATCH_EVENT)]
    assert record["accepted_class_candidate"] == ingest_backend.P1_CLASS
    assert record["p1_markers"] == ["iframe", "title"]
    assert record["first_difference"]["offset"] == 0


def test_the_summary_line_lists_each_stage(engine, caplog):
    engine("shadow", FakeNative(facts_flatten=PYTHON_JSON))
    _load(_client())
    with caplog.at_level(logging.WARNING, logger="fa.ingest_backend"):
        ingest_backend.log_summary({"ticker": "AAPL"})
    [record] = [r.ingest_shadow for r in caplog.records if r.getMessage().startswith(ingest_backend.SUMMARY_EVENT)]
    assert record["context"] == {"ticker": "AAPL"}
    assert record["stages"]["facts_flatten"]["matched"] == 1


def test_first_difference_reports_the_offset_and_the_json_path():
    found = ingest_backend.first_difference('[{"a":1,"b":[1,2]}]', '[{"a":1,"b":[1,3]}]')
    assert (found["offset"], found["path"]) == (15, "$[0].b[1]")
    assert ingest_backend.first_difference('[1]', '[1,2]')["path"] == "$.length"
