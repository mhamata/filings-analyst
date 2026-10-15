"""Changes browse indexed wording without spending a generated question."""
from contextlib import contextmanager

import psycopg
import pytest
from fastapi.testclient import TestClient

from api import runtime
from api.main import create_app
from api.routes.changes import router
from api.services import changes, documents
from fa import deltas


@pytest.fixture
def changes_client(monkeypatch):
    monkeypatch.setenv("APP_MODE", "demo")
    application = create_app()
    if "/api/companies/{ticker}/changes" not in application.openapi()["paths"]:
        application.router.routes[0:0] = router.routes
    with TestClient(application) as client:
        yield client


def test_demo_comparison_labels_synthetic_data_and_all_four_categories(changes_client):
    result = changes_client.get("/api/companies/AAPL/changes").json()

    assert (result["is_synthetic"], result["coverage"], result["reason"],
            {row["status"] for row in result["rows"]}) == (
        True, "synthetic", "ready", {"added", "removed", "reworded", "unchanged"})


def test_demo_comparison_uses_two_different_exact_fiscal_periods(changes_client):
    result = changes_client.get("/api/companies/aapl/changes").json()

    assert (result["latest"]["accession"], result["prior"]["accession"]) == (
        "demo-AAPL-10-K-2025", "demo-AAPL-10-K-2024")


def test_selecting_the_oldest_filing_never_substitutes_the_latest_pair(changes_client):
    result = changes_client.get("/api/companies/AAPL/changes", params={"accession": "demo-AAPL-10-K-2024"}).json()

    assert (result["latest"]["accession"], result["prior"], result["counts"]) == (
        "demo-AAPL-10-K-2024", None, None)


def test_selected_filing_comparison_retains_both_exact_sources(changes_client):
    result = changes_client.get("/api/companies/AAPL/changes", params={"accession": "demo-AAPL-10-K-2025"}).json()

    assert {heading["accession"] for row in result["rows"] for side in ("latest", "prior")
            if (heading := row[side])} == {"demo-AAPL-10-K-2025", "demo-AAPL-10-K-2024"}


@pytest.mark.parametrize("accession", ["demo-MSFT-10-K-2025", "demo-AAPL-10-Q-2026", "demo-AAPL-10-K-1900"])
def test_missing_or_wrong_company_annual_selection_is_not_substituted(changes_client, accession):
    assert changes_client.get("/api/companies/AAPL/changes", params={"accession": accession}).status_code == 404


def test_every_comparison_heading_is_present_in_its_exact_reader_source(changes_client):
    result = changes_client.get("/api/companies/AAPL/changes").json()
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


def test_comparison_counts_account_for_every_row(changes_client):
    result = changes_client.get("/api/companies/AAPL/changes").json()

    assert {status: sum(row["status"] == status for row in result["rows"])
            for status in ("added", "removed", "reworded", "unchanged")} == {
                status: result["counts"][status] for status in ("added", "removed", "reworded", "unchanged")}


# 10-Q Part II Item 1A and 10-K Item 7 are compared since slice 5.3 (tests/api/test_changes_scopes_api.py);
# a 10-Q MD&A, other forms and other items stay rejected.
@pytest.mark.parametrize("parameters", [{"form": "10-Q", "item": "7"}, {"form": "8-K"}, {"item": "2"}])
def test_unsupported_comparison_scope_is_rejected_instead_of_substituted(changes_client, parameters):
    assert changes_client.get("/api/companies/AAPL/changes", params=parameters).status_code == 422


def test_missing_demo_company_has_no_invented_comparison_counts(changes_client):
    result = changes_client.get("/api/companies/UNKNOWN/changes").json()

    assert (result["comparison_available"], result["reason"], result["counts"], result["rows"]) == (
        False, "insufficient_filings", None, [])


@pytest.fixture
def live_pair(monkeypatch):
    demo_pair, _ = changes._demo_pair("AAPL")
    pair = [filing.model_copy(update={"accession": f"0000320193-{25 - index}-000079",
                                     "source_url": f"https://www.sec.gov/Archives/filing-{index}.htm"})
            for index, filing in enumerate(demo_pair)]
    chunks = {pair[0].accession: [dict(id=101, ordinal=0, header="Item 1A", content="Global economic conditions may materially affect product demand.")],
              pair[1].accession: [dict(id=202, ordinal=0, header="Item 1A", content="Global economic conditions may materially affect product demand.")]}
    status = runtime.RuntimeStatus(runtime.AppMode.LIVE, runtime.AppMode.LIVE,
                                   runtime.Availability.HEALTHY, "LIVE", "ready", False)
    monkeypatch.setattr(runtime, "runtime_status", lambda: status)
    monkeypatch.setattr(runtime, "require_live_backend", lambda service: object())

    @contextmanager
    def connection():
        yield object()

    monkeypatch.setattr(documents, "_connection", connection)
    monkeypatch.setattr(changes, "_live_pair", lambda connection, ticker: pair)
    monkeypatch.setattr(changes, "_risk_chunks", lambda connection, filing: chunks[filing.accession])
    monkeypatch.setattr(changes, "_demo_pair", lambda ticker: pytest.fail("Live mode accessed synthetic filings"))
    return pair, chunks


def test_live_comparison_discloses_indexed_heading_coverage(changes_client, live_pair):
    result = changes_client.get("/api/companies/AAPL/changes").json()

    assert (result["is_synthetic"], result["coverage"], result["counts"]["unchanged"],
            result["rows"][0]["latest"]["chunk_id"], result["rows"][0]["prior"]["chunk_id"]) == (
        False, "indexed_headings", 1, 101, 202)


def test_one_live_filing_is_insufficient_even_when_its_headings_are_available(changes_client, live_pair):
    pair, _ = live_pair
    pair.pop()
    result = changes_client.get("/api/companies/AAPL/changes").json()

    assert (result["reason"], result["prior"], result["counts"]) == ("insufficient_filings", None, None)


def test_missing_prior_item_does_not_report_every_latest_heading_as_added(changes_client, live_pair):
    pair, chunks = live_pair
    chunks[pair[1].accession].clear()
    result = changes_client.get("/api/companies/AAPL/changes").json()

    assert (result["reason"], result["counts"], result["rows"]) == ("missing_section", None, [])


def test_unextractable_headings_do_not_report_zero_changes(changes_client, live_pair):
    pair, chunks = live_pair
    chunks[pair[1].accession][0]["content"] = "This paragraph is long enough to qualify. But it contains multiple sentences."
    result = changes_client.get("/api/companies/AAPL/changes").json()

    assert (result["reason"], result["counts"]) == ("no_headings", None)


def test_passage_limit_has_an_explicit_incomplete_comparison_result(changes_client, live_pair, monkeypatch):
    monkeypatch.setattr(changes, "MAX_CHUNKS", 0)
    result = changes_client.get("/api/companies/AAPL/changes").json()

    assert (result["reason"], result["counts"]) == ("limit_exceeded", None)


def test_heading_limit_has_an_explicit_incomplete_comparison_result(changes_client, live_pair, monkeypatch):
    monkeypatch.setattr(changes, "MAX_HEADINGS", 0)
    result = changes_client.get("/api/companies/AAPL/changes").json()

    assert (result["reason"], result["counts"]) == ("limit_exceeded", None)


def test_retained_heading_pairs_keep_the_engines_greedy_tie_order():
    latest, prior = changes._demo_pair("AAPL")[0]
    words = "Supplier concentration may disrupt the manufacture of products."
    newest = [deltas.Heading(words, words.lower(), number, latest.accession) for number in (11, 12)]
    older = [deltas.Heading(words, words.lower(), number, prior.accession) for number in (21, 22)]
    rows, _ = changes._compare(latest, prior, newest, older)

    assert [(row.latest.chunk_id, row.prior.chunk_id) for row in rows] == [(11, 21), (12, 22)]


def test_browse_results_do_not_use_the_generators_twelve_addition_cap():
    latest, prior = changes._demo_pair("AAPL")[0]
    newest = [deltas.Heading(f"Novel wording {number}", f"novel {number}", number, latest.accession) for number in range(18)]
    older = [deltas.Heading("Old risk", "old risk", 50, prior.accession)]
    rows, counts = changes._compare(latest, prior, newest, older)

    assert (counts.added, len([row for row in rows if row.status == "added"])) == (18, 18)


def test_backend_failure_is_not_replaced_by_demo_changes(changes_client, live_pair, monkeypatch):
    @contextmanager
    def failed_connection():
        raise runtime.DataUnavailable("filing changes", "The indexed filings could not be loaded.")
        yield  # pragma: no cover

    monkeypatch.setattr(documents, "_connection", failed_connection)

    assert changes_client.get("/api/companies/AAPL/changes").status_code == 503


def test_the_shared_database_context_reports_connection_errors_as_unavailable(monkeypatch):
    monkeypatch.setattr(documents.db, "connect", lambda: (_ for _ in ()).throw(psycopg.OperationalError("not reachable")))

    with pytest.raises(runtime.DataUnavailable):
        with documents._connection():
            pass
