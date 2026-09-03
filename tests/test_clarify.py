"""A refusal offers the nearest questions the corpus answers."""
from fa import clarify, tables
from fa import pipeline


def test_a_revenue_mix_question_is_read_as_one():
    assert tables.table_kind("what are the different ways robinhood makes money") == "revenue_mix"
    assert tables.table_kind("What percentage of revenue does each business group generate for Robinhood?") == "revenue_mix"
    assert tables.table_kind("How does Apple earn its revenue?") == "revenue_mix"
    assert tables.table_kind("Break down Apple's net sales by geographic segment") == "segments"
    assert tables.table_kind("What was Apple's revenue in fiscal 2025?") is None


def test_clarifications_follow_what_was_asked():
    out = clarify.clarifications("what are the different ways robinhood makes money. And what percentage of revenue "
                                 "does it business group generate for robinhood", "Robinhood Markets, Inc.", "HOOD")
    assert out[0].startswith("What share of Robinhood Markets, Inc.'s total revenue came from each revenue line")
    assert len(out) == 3 and len(set(out)) == 3
    trend = clarify.clarifications("how has the gross margin been doing", "Apple Inc.", "AAPL")
    assert trend[0] == "How has Apple Inc.'s gross margin trended over the last eight quarters?"
    why = clarify.clarifications("why did free cash flow drop", None, "NVDA")
    assert why[0].startswith("Why did NVDA's free cash flow change")
    generic = clarify.clarifications("tell me stuff", "Tesla, Inc.", "TSLA")
    assert generic[0] == "Analyze Tesla, Inc.'s income statement" and generic[-1].startswith("Which filing and period")


def test_a_refusal_carries_restated_questions_as_chips():
    merged = {"standalone_question": "what percentage of revenue does each business group generate for robinhood",
              "analysis": {"company_names": ["Robinhood Markets, Inc."], "tickers": ["HOOD"]}}
    actions = pipeline._next_actions(merged, "verification_failed")
    assert actions[0] == {"kind": "retry"}
    asks = [a for a in actions if a["kind"] == "ask_instead"]
    assert len(asks) == 3 and "each revenue line" in asks[0]["question"]
    actions = pipeline._next_actions({**merged, "latest_filing_status": None}, "evidence_unavailable")
    assert actions and all(a["kind"] == "ask_instead" for a in actions)
    assert pipeline._next_actions(merged, None) == []
