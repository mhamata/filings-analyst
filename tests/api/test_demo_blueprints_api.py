"""Full demo streaming and Reader integration for the remaining blueprints."""
import pytest

from api.schemas import AnswerResult
from api.services import documents
from fa import demo_data
from tests.api.conftest import ask, only


@pytest.mark.parametrize("question,frame", [
    ("Run an analytical review of AAPL's filed statements", "analytical_review"),
    ("Compare MU with MSFT on growth, margins and cash", "peer_comparison"),
    ("What changed in AAPL's risk factors between its two latest 10-Ks?", "filing_changes"),
])
def test_remaining_blueprints_survive_the_real_demo_answer_stream(demo_client, question, frame):
    (done,) = only(ask(demo_client, question, context_ticker="AAPL"), "done")
    result = AnswerResult.model_validate(done)
    citations = {str(citation.n): citation for citation in result.citations}
    assert (result.report.frame["key"], result.is_synthetic) == (frame, True)
    assert all(child in citations for citation in result.citations for child in (citation.inputs or []))
    assert result.presentation.report["facts_summary"] is None


def test_selected_peer_companies_survive_an_unrelated_console_context(demo_client):
    (done,) = only(ask(demo_client, "Compare MU with MSFT on growth, margins and cash", context_ticker="AAPL"), "done")
    assert [company["ticker"] for company in done["report"]["companies"]] == ["MU", "MSFT"]


@pytest.mark.parametrize("question", [
    "Compare AAPL with XYZ on growth, margins and cash",
    "Compare XYZ with ZZZ on growth, margins and cash",
    "Run an analytical review of XYZ's filed statements",
    "Run analytical review of XYZ filed statements",
    "Run an analytical review of XYZ statements",
    "Run an analytical review of XYZ",
    "What changed in XYZ's risk factors between its two latest 10-Ks?",
    "What changed about XYZ risk factors?",
])
def test_an_unknown_explicit_company_is_not_replaced_by_the_console_company(demo_client, question):
    (done,) = only(ask(demo_client, question, context_ticker="AAPL"), "done")
    assert done["route"] == "out_of_scope" and not done.get("report") and done["citations"] == []


@pytest.mark.parametrize("ticker", demo_data.COMPANIES)
def test_report_comparison_counts_and_reader_targets_match_the_changes_workspace(demo_client, ticker):
    result = demo_data.answer(f"What changed in {ticker}'s risk factors between its two latest 10-Ks?")
    changes = demo_client.get(f"/api/companies/{ticker}/changes").json()
    assert result["report"]["change"]["counts"] == changes["counts"]
    for source in result["citations"]:
        page = documents.document_view(ticker, source["accession"], item="1A",
            document_id=source["document_id"], chunk_id=source["chunk_ids"][0])
        assert page.filing.accession == source["accession"] and page.focus_anchor
        assert page.focus_text == source["evidence_span"]["text"]


def test_all_comparison_source_text_is_the_exact_existing_document_content(demo_client):
    existing = {(filing["ticker"], filing["accession"], document["id"], chunk["id"]): chunk["content"]
        for filing, document, _text, chunks in documents._demo_sources()
        for chunk in chunks if filing["form"] == "10-K" and chunk["section_label"] == "1A"}
    assert all(source["evidence_span"]["text"] == existing[(ticker, source["accession"], source["document_id"], source["chunk_ids"][0])]
        for ticker in demo_data.COMPANIES
        for source in demo_data.answer(f"What changed in {ticker}'s risk factors between its two latest 10-Ks?")["citations"])
