"""MD&A and 10-Q risk-factor comparisons, and the FA_DIFF engine switch.

The original 10-K Item 1A comparison is covered by test_changes_api.py and the
heading_diff goldens; these tests cover the scopes added in slice 5.3.
"""
from contextlib import contextmanager
from datetime import date
import hashlib
import json
import logging

import pytest
from fastapi.testclient import TestClient

from api import runtime
from api.main import create_app
from api.routes.changes import router
from api.services import changes, documents
from api.workspace_schemas import FilingIdentity

FULL_RISKS = ("Global economic conditions may materially affect demand for our products.\n\n"
              "Supplier concentration may disrupt the manufacture of our products.\n\n"
              "Cybersecurity incidents could harm our reputation and operations.")
REFERENCE_ONLY = ("There have been no material changes to the risk factors disclosed in our annual report. "
                  "See Part I, Item 1A of the annual report for a discussion of those risks.")


@pytest.fixture
def changes_client(monkeypatch):
    monkeypatch.setenv("APP_MODE", "demo")
    application = create_app()
    if "/api/companies/{ticker}/changes" not in application.openapi()["paths"]:
        application.router.routes[0:0] = router.routes
    with TestClient(application) as client:
        yield client


def quarterly(params=None, client=None):
    return client.get("/api/companies/AAPL/changes", params={"form": "10-Q", **(params or {})})


# ------------------------------------------------------------------ demo --

def test_demo_quarterly_comparison_sets_the_latest_10q_against_the_previous_quarter(changes_client):
    result = quarterly(client=changes_client).json()

    assert (result["latest"]["accession"], result["prior"]["accession"], result["reason"]) == (
        "demo-AAPL-10-Q-2026-Q2", "demo-AAPL-10-Q-2026-Q1", "ready")


def test_first_quarter_risk_factors_are_compared_with_the_annual_report(changes_client):
    result = quarterly({"accession": "demo-AAPL-10-Q-2026-Q1"}, changes_client).json()

    assert result["prior"]["accession"] == "demo-AAPL-10-K-2025"


def test_quarterly_headings_name_the_section_that_carries_them(changes_client):
    result = quarterly({"accession": "demo-AAPL-10-Q-2026-Q1"}, changes_client).json()

    assert {(side, row[side]["item"]) for row in result["rows"] for side in ("latest", "prior") if row[side]} == {
        ("latest", "PII-1A"), ("prior", "1A")}


def test_quarterly_response_echoes_its_scope_and_stays_labelled_synthetic(changes_client):
    result = quarterly(client=changes_client).json()

    assert (result["form"], result["item"], result["is_synthetic"], result["coverage"]) == ("10-Q", "1A", True, "synthetic")


def test_every_quarterly_heading_is_present_in_its_exact_reader_source(changes_client):
    result = quarterly({"accession": "demo-AAPL-10-Q-2026-Q1"}, changes_client).json()
    verified = []
    for row in result["rows"]:
        for side in ("latest", "prior"):
            heading = row[side]
            if heading is None:
                continue
            page = documents.document_view("AAPL", heading["accession"], item=heading["item"],
                document_id=heading["document_id"], chunk_id=heading["chunk_id"])
            verified.append(page.filing.accession == heading["accession"] and
                            page.focus_anchor is not None and heading["text"] in page.focus_text)

    assert verified and all(verified)


def test_quarterly_counts_account_for_every_row(changes_client):
    result = quarterly({"accession": "demo-AAPL-10-Q-2026-Q1"}, changes_client).json()

    assert {status: sum(row["status"] == status for row in result["rows"])
            for status in ("added", "removed", "reworded", "unchanged")} == {
                status: result["counts"][status] for status in ("added", "removed", "reworded", "unchanged")}


@pytest.mark.parametrize("parameters", [
    {"form": "10-Q", "accession": "demo-AAPL-10-K-2025"},
    {"form": "10-K", "item": "7", "accession": "demo-AAPL-10-Q-2026-Q2"},
    {"form": "10-Q", "accession": "demo-MSFT-10-Q-2026-Q2"},
])
def test_a_selection_outside_the_scope_or_company_is_not_substituted(changes_client, parameters):
    assert changes_client.get("/api/companies/AAPL/changes", params=parameters).status_code == 404


def test_demo_mdna_without_sentence_candidates_reports_no_headings_instead_of_zero_changes(changes_client):
    result = changes_client.get("/api/companies/AAPL/changes", params={"item": "7"}).json()

    assert (result["item"], result["reason"], result["counts"], result["rows"]) == ("7", "no_headings", None, [])


def test_missing_demo_company_has_no_invented_quarterly_comparison(changes_client):
    result = changes_client.get("/api/companies/UNKNOWN/changes", params={"form": "10-Q"}).json()

    assert (result["reason"], result["latest"], result["counts"]) == ("insufficient_filings", None, None)


# ------------------------------------------------------------------ live --

def _filing(accession: str, form: str, report: str, filed: str, document_id: int) -> FilingIdentity:
    return FilingIdentity(ticker="AAPL", company="Apple Inc.", cik=320193, accession=accession, form=form,
                          filing_date=date.fromisoformat(filed), report_date=date.fromisoformat(report),
                          document_id=document_id, filename=f"{accession}.htm", doc_type="primary",
                          source_url=f"https://www.sec.gov/Archives/{accession}.htm")


@pytest.fixture
def live(monkeypatch):
    """A live runtime whose gathering reads these filings and passages."""
    q3 = _filing("0000320193-25-000300", "10-Q", "2025-06-28", "2025-08-01", 3)
    q2 = _filing("0000320193-25-000200", "10-Q", "2025-03-29", "2025-05-02", 2)
    k = _filing("0000320193-24-000123", "10-K", "2024-09-28", "2024-11-01", 1)
    k_prior = _filing("0000320193-23-000106", "10-K", "2023-09-30", "2023-11-03", 0)
    state = {
        "latest_quarterly": [q3], "earlier": [q2, k], "annual_pair": [k, k_prior], "reads": [],
        "chunks": {q3.accession: [dict(id=31, ordinal=0, header="", content=FULL_RISKS + "\n\nTariffs may raise our costs and reduce demand for products.")],
                   q2.accession: [dict(id=21, ordinal=0, header="", content=REFERENCE_ONLY)],
                   k.accession: [dict(id=11, ordinal=0, header="", content=FULL_RISKS)],
                   k_prior.accession: [dict(id=1, ordinal=0, header="", content="Net sales increased during 2023 compared to 2022 due to iPhone.")]},
        "filings": {"q3": q3, "q2": q2, "k": k, "k_prior": k_prior},
    }
    status = runtime.RuntimeStatus(runtime.AppMode.LIVE, runtime.AppMode.LIVE,
                                   runtime.Availability.HEALTHY, "LIVE", "ready", False)
    monkeypatch.setattr(runtime, "runtime_status", lambda: status)
    monkeypatch.setattr(runtime, "require_live_backend", lambda service: object())

    @contextmanager
    def connection():
        yield object()

    def section_chunks(connection, filing, label):
        state["reads"].append((filing.accession, label))
        return state["chunks"][filing.accession]

    monkeypatch.setattr(documents, "_connection", connection)
    monkeypatch.setattr(changes, "_latest_quarterly", lambda connection, ticker: state["latest_quarterly"])
    monkeypatch.setattr(changes, "_earlier_periodic", lambda connection, ticker, filing: state["earlier"])
    monkeypatch.setattr(changes, "_live_pair", lambda connection, ticker: state["annual_pair"])
    monkeypatch.setattr(changes, "_section_chunks", section_chunks)
    return state


def test_reference_only_quarter_is_passed_over_for_the_previous_risk_factor_disclosure(changes_client, live):
    result = quarterly(client=changes_client).json()

    assert result["prior"]["accession"] == live["filings"]["k"].accession


def test_message_states_how_many_nearer_reports_were_passed_over(changes_client, live):
    result = quarterly(client=changes_client).json()

    assert "1 nearer periodic report without risk-heading candidates was passed over." in result["message"]


def test_each_filing_is_read_at_its_own_risk_factor_section(changes_client, live):
    quarterly(client=changes_client)
    filings = live["filings"]

    assert live["reads"] == [(filings["q3"].accession, "PII-1A"), (filings["q2"].accession, "PII-1A"),
                             (filings["k"].accession, "1A")]


def test_a_new_quarterly_risk_is_added_against_the_annual_report(changes_client, live):
    result = quarterly(client=changes_client).json()

    assert [row["latest"]["text"] for row in result["rows"] if row["status"] == "added"] == [
        "Tariffs may raise our costs and reduce demand for products."]


def test_no_qualifying_earlier_report_compares_the_nearest_one_and_reports_why(changes_client, live):
    live["chunks"][live["filings"]["k"].accession] = [dict(id=11, ordinal=0, header="", content=REFERENCE_ONLY)]
    result = quarterly(client=changes_client).json()

    assert (result["prior"]["accession"], result["reason"], result["rows"]) == (
        live["filings"]["q2"].accession, "no_headings", [])


def test_quarter_without_earlier_reports_is_insufficient(changes_client, live):
    live["earlier"] = []
    result = quarterly(client=changes_client).json()

    assert (result["reason"], result["prior"], result["counts"]) == ("insufficient_filings", None, None)


def test_reference_only_latest_quarter_reports_no_headings_instead_of_removals(changes_client, live):
    live["chunks"][live["filings"]["q3"].accession] = [dict(id=31, ordinal=0, header="", content=REFERENCE_ONLY)]
    result = quarterly(client=changes_client).json()

    assert (result["reason"], result["counts"], result["rows"]) == ("no_headings", None, [])


def test_live_mdna_comparison_reads_item_7_passages(changes_client, live):
    changes_client.get("/api/companies/AAPL/changes", params={"item": "7"})

    assert {label for _accession, label in live["reads"]} == {"7"}


def test_live_mdna_rows_open_item_7(changes_client, live):
    k = live["filings"]["k"]
    live["chunks"][k.accession] = [dict(id=11, ordinal=0, header="", content="Net sales increased during 2024 compared to 2023 due to Services.")]
    result = changes_client.get("/api/companies/AAPL/changes", params={"item": "7"}).json()

    assert {row[side]["item"] for row in result["rows"] for side in ("latest", "prior") if row[side]} == {"7"}


def test_annual_risk_comparison_keeps_its_original_message(changes_client, live):
    live["chunks"][live["filings"]["k_prior"].accession] = live["chunks"][live["filings"]["k"].accession]
    result = changes_client.get("/api/companies/AAPL/changes").json()

    assert result["message"] == ("Compared the two latest indexed 10-K fiscal periods. Counts describe extracted Item 1A "
                                 "heading candidates only; indexed text may be incomplete and intervening filings may be missing.")


# --------------------------------------------------------------- FA_DIFF --

def _demo_input() -> changes.ChangesInput:
    pair, chunk_sets = changes._demo_pair("AAPL")
    return changes.ChangesInput(ticker="AAPL", form="10-K", item="1A", selected=False, synthetic=True,
                                pair=pair, chunk_sets=chunk_sets)


class FakeNative:
    def __init__(self, answer):
        self.answer = answer
        self.inputs = []

    def heading_changes(self, text):
        self.inputs.append(json.loads(text))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_unknown_engine_mode_runs_python(monkeypatch):
    monkeypatch.setenv("FA_DIFF", "fortran")

    assert changes.active_mode() == "python"


def test_rust_mode_without_the_native_module_runs_python(monkeypatch):
    monkeypatch.setenv("FA_DIFF", "rust")
    monkeypatch.setattr(changes, "_native", lambda: None)

    assert changes.active_mode() == "python"


def test_rust_mode_returns_the_native_engines_result(monkeypatch):
    data = _demo_input()
    reference = changes.build_changes(data).model_copy(update={"message": "from rust"})
    monkeypatch.setenv("FA_DIFF", "rust")
    monkeypatch.setattr(changes, "_native", lambda: FakeNative(changes.canonical(reference)))

    assert changes.run_engine(data).message == "from rust"


def test_rust_failure_falls_back_to_the_python_result(monkeypatch):
    data = _demo_input()
    monkeypatch.setenv("FA_DIFF", "rust")
    monkeypatch.setattr(changes, "_native", lambda: FakeNative(RuntimeError("panic")))

    assert changes.run_engine(data) == changes.build_changes(data)


def test_shadow_mode_answers_with_python_and_counts_a_mismatch(monkeypatch):
    data = _demo_input()
    monkeypatch.setenv("FA_DIFF", "shadow")
    monkeypatch.setattr(changes, "_native", lambda: FakeNative("{}"))
    before = changes.counters["mismatches"]

    assert (changes.run_engine(data) == changes.build_changes(data), changes.counters["mismatches"] - before) == (True, 1)


def _logged(caplog, event):
    """The JSON payload of each ``event`` record, read back from the message alone."""
    prefix = event + " "
    return [json.loads(record.getMessage()[len(prefix):]) for record in caplog.records
            if record.getMessage().startswith(prefix)]


def test_shadow_mismatch_log_message_carries_the_comparison_as_json(monkeypatch, caplog):
    data = _demo_input()
    monkeypatch.setenv("FA_DIFF", "shadow")
    monkeypatch.setattr(changes, "_native", lambda: FakeNative("{}"))
    reference = changes.canonical(changes.build_changes(data))

    with caplog.at_level(logging.WARNING, logger=changes.__name__):
        changes.run_engine(data)

    assert _logged(caplog, changes.MISMATCH_EVENT) == [{
        "ticker": "AAPL", "form": "10-K", "item": "1A", "accessions": [filing.accession for filing in data.pair],
        "python_sha256": hashlib.sha256(reference.encode()).hexdigest(),
        "rust_sha256": hashlib.sha256(b"{}").hexdigest()}]


@pytest.mark.parametrize("mode", ["rust", "shadow"])
def test_rust_failure_log_message_carries_the_error_as_json(monkeypatch, caplog, mode):
    data = _demo_input()
    monkeypatch.setenv("FA_DIFF", mode)
    monkeypatch.setattr(changes, "_native", lambda: FakeNative(RuntimeError("panic")))

    with caplog.at_level(logging.WARNING, logger=changes.__name__):
        changes.run_engine(data)

    assert _logged(caplog, changes.RUST_FAILURE_EVENT) == [{
        "ticker": "AAPL", "form": "10-K", "item": "1A", "accessions": [filing.accession for filing in data.pair],
        "mode": mode, "error": "RuntimeError", "message": "panic"}]


def test_engine_input_carries_the_bounds_in_force(monkeypatch):
    monkeypatch.setattr(changes, "MAX_CHUNKS", 7)

    assert _demo_input().to_json()["max_chunks"] == 7


@pytest.mark.parametrize("form,item,accession", [
    ("10-K", "1A", None), ("10-K", "1A", "demo-AAPL-10-K-2025"), ("10-K", "7", None),
    ("10-Q", "1A", None), ("10-Q", "1A", "demo-AAPL-10-Q-2026-Q1")])
def test_native_engine_equals_python_on_every_demo_scope(monkeypatch, form, item, accession):
    native = pytest.importorskip("fa_ingest_native")
    monkeypatch.setenv("APP_MODE", "demo")
    data = changes.gather("AAPL", accession, form, item)

    assert native.heading_changes(json.dumps(data.to_json())) == changes.canonical(changes.build_changes(data))
