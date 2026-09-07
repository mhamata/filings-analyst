"""The real demo answer stream retains statement scope and complete sources."""
import pytest

from api.schemas import AnswerResult
from tests.api.conftest import ask, only


@pytest.mark.parametrize("question,statement,title", [
    ("Analyze AAPL's income statement", "income", "Income statement"),
    ("How strong is AAPL's balance sheet?", "balance", "Balance sheet"),
    ("Analyze AAPL's cash flow statement", "cash_flow", "Cash flow statement"),
])
def test_statement_blueprints_stream_the_correct_report_with_openable_formula_inputs(demo_client, question, statement, title):
    (done,) = only(ask(demo_client, question, context_ticker="AAPL"), "done")
    result = AnswerResult.model_validate(done)
    citations = {str(citation.n): citation for citation in result.citations}
    assert (result.report.statements, result.report.frame["title"], result.is_synthetic) == ([statement], title, True)
    assert all(str(child) in citations for citation in result.citations for child in (citation.inputs or []))
    assert result.presentation.report["facts_summary"] is None
