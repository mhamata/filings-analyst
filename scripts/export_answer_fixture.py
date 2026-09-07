"""Write tests/fixtures/answer_rendering.json: fixed answer results and the
presentation block fa.present.presentation.build makes from each.

One source for both front ends: tests/present/test_answer_fixture.py pins
the Python side, and the React card asserts the same words in Vitest. Run
after changing any copy under fa/present; the file is committed so the web
build needs no Python:

    PYTHONPATH=. .venv/bin/python scripts/export_answer_fixture.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fa import demo_data  # noqa: E402
from fa.present.presentation import build  # noqa: E402

TARGET = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "answer_rendering.json"
CONTRACT = "answers-v1"
# The words api/services/answers.DEMO_PREFIX puts in front of every demo answer.
DEMO_PREFIX = "Synthetic demo fixture — not company-reported or SEC-sourced.\n\n"
SEC_DOC = "https://www.sec.gov/Archives/edgar/data/1783879/000178387926000041/hood-20260630.htm"


def demo_result(question: str, context_ticker: str | None = None) -> dict:
    """A demo answer the way the API emits it: scoped to the console symbol
    when the question names no company, labelled synthetic, never rated."""
    explicit = demo_data.find_tickers(question)
    scoped = question if explicit or not context_ticker else f"{context_ticker}: {question}"
    result = dict(demo_data.answer(scoped))
    result["answer"] = DEMO_PREFIX + result["answer"]
    result["is_synthetic"] = True
    result["query_id"] = None
    result["can_rate"] = False
    result["tickers"] = explicit or ([context_ticker] if context_ticker else [])
    return result


def error_result(message: str, route: str, error_code: str) -> dict:
    """The shape fa.pipeline._error_result builds, written out by hand so
    the fixture needs no LangChain import."""
    return {
        "answer": message,
        "route": route,
        "tier": None,
        "citations": [],
        "suggestions": [],
        "enrichment": None,
        "latency_ms": 0,
        "query_id": None,
        "can_rate": False,
        "source_state": "unavailable",
        "verification_failed": error_code == "verification_failed",
        "evidence_unavailable": error_code == "evidence_unavailable",
        "outside_corpus_transcript": error_code == "outside_corpus_transcript",
        "error_code": error_code,
        "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
        "next_actions": ([{"kind": "retry"}] if route in {"service_busy", "service_error"} else []),
    }


def _passage_citation(n: int, *, section: str, snippet: str, text: str, accession: str,
                      fragment: str | None) -> dict:
    url = SEC_DOC + (f"#:~:text={fragment}" if fragment else "")
    return {
        "n": n,
        "header": f"Robinhood Markets, Inc. | 10-Q (period ended 2026-06-30) | {section}",
        "snippet": snippet,
        "url": url,
        "source_url": url,
        "cik": 1783879,
        "ticker": "HOOD",
        "company": "Robinhood Markets, Inc.",
        "form": "10-Q",
        "filed_date": "2026-08-05",
        "period": "2026-06-30",
        "period_end": "2026-06-30",
        "accession": accession,
        "section": section,
        "evidence_span": {"kind": "filing_text", "start": 0, "end": len(text), "text": text,
                          "chunk_ids": [n]},
    }


def live_narrative_result() -> dict:
    """A live narrative answer with a withheld sentence, a corrected
    citation and a passage longer than its snippet."""
    long_passage = " ".join(
        f"Sentence {index} explains how overnight orders are routed through one liquidity provider."
        for index in range(12))
    return {
        "answer": ("Overnight trades are routed primarily through one liquidity provider, Virtu. [1] "
                   "If Virtu becomes unwilling or unable to do business with the company, it may be "
                   "unable to support Robinhood 24 Hour Market. [1]"),
        "route": "narrative",
        "tier": None,
        "citations": [_passage_citation(
            1, section="1A: Risk Factors", snippet=long_passage[:180] + "...", text=long_passage,
            accession="0001783879-26-000041", fragment="Sentence%200%20explains")],
        "suggestions": ["List every risk factor in HOOD's latest filing",
                        "What litigation does HOOD disclose, and what exposure is described?"],
        "enrichment": None,
        "tickers": ["HOOD"],
        "latency_ms": 8421,
        "can_rate": True,
        "verification_failed": False,
        "evidence_unavailable": False,
        "outside_corpus_transcript": False,
        "error_code": None,
        "source_state": "sec_filing_text",
        "usage": {"input_tokens": 9120, "output_tokens": 410, "total_tokens": 9530},
        "cache_hit": False,
        "conversation_continuable": True,
        "omitted_sentences": 1,
        "omitted_details": [{
            "sentence": "Virtu handled 60% of the flow.",
            "reasons": ["60% is not present in its cited filing block (closest evidence: period)"],
            "quote_covered": False,
            "figures_present": False,
        }],
        "citations_repaired": 1,
        "next_actions": [],
        "report": None,
    }


def same_filing_pair_result() -> dict:
    """Two passages from one filing: the second card points back to the
    first instead of repeating the identity."""
    first = _passage_citation(
        1, section="1A: Risk Factors", snippet="Overnight trades are routed through one provider.",
        text="Overnight trades are routed through one provider.", accession="0001783879-26-000041",
        fragment="Overnight%20trades")
    second = _passage_citation(
        2, section="7: MD&A", snippet="Transaction-based revenues increased in the quarter.",
        text="Transaction-based revenues increased in the quarter.", accession="0001783879-26-000041",
        fragment=None)
    return {
        "answer": "Routing is concentrated. [1] Revenue still grew. [2]",
        "route": "narrative", "tier": None, "citations": [first, second], "suggestions": [],
        "enrichment": None, "tickers": ["HOOD"], "latency_ms": 5210, "can_rate": True,
        "verification_failed": False, "evidence_unavailable": False,
        "outside_corpus_transcript": False, "error_code": None, "source_state": "sec_filing_text",
        "usage": {"input_tokens": 4000, "output_tokens": 120, "total_tokens": 4120},
        "cache_hit": False, "conversation_continuable": True, "omitted_sentences": 0,
        "omitted_details": [], "next_actions": [], "report": None, "query_id": 91,
    }


def tier2_result() -> dict:
    """A press-release fact answered before the XBRL arrived."""
    quote = "Data Center revenue of $41.1 billion, up 56% from a year ago."
    return {
        "answer": "Data Center revenue was $41.1 billion, up 56% from a year ago. [F1]",
        "route": "recent", "tier": 2,
        "citations": [{
            "n": "F1", "evidence_id": "F1",
            "header": "NVIDIA Corporation | 8-K press release | provisional Tier 2",
            "snippet": quote,
            "url": "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000123/ex99-1.htm",
            "cik": 1045810, "ticker": "NVDA", "company": "NVIDIA Corporation",
            "metric": "data_center_revenue", "period": "Q2 FY2027", "period_end": "2026-07-26",
            "filed_date": "2026-08-27", "form": "8-K", "accession": "0001045810-26-000123",
            "section": "EX-99.1", "value": 41100000000, "unit": "USD", "tier": 2,
            "period_label": "Q2 FY2027",
            "evidence_span": {"kind": "filing_text", "start": 0, "end": len(quote), "text": quote,
                              "chunk_ids": [77]},
        }],
        "suggestions": [], "enrichment": None, "tickers": ["NVDA"], "latency_ms": 3900,
        "can_rate": True, "verification_failed": False, "evidence_unavailable": False,
        "outside_corpus_transcript": False, "error_code": None,
        "source_state": "tier_2_press_release",
        "usage": {"input_tokens": 3000, "output_tokens": 60, "total_tokens": 3060},
        "cache_hit": False, "conversation_continuable": True, "omitted_sentences": 0,
        "omitted_details": [], "next_actions": [], "report": None, "query_id": 92,
    }


def enrichment_result() -> dict:
    """A final answer with the web background: a who-is line, dated
    bullets, tiered sources and both kinds of follow-up."""
    base = same_filing_pair_result()
    base["query_id"] = 93
    base["enrichment"] = {
        "text": ("- Who is Virtu: Virtu Financial is a wholesale market maker. [W1]\n"
                 "- 2025-01-13 · SEC settlement: The broker-dealers paid $45 million. [W2]\n"
                 "- Community view: Users on r/investing argue the venue is fragile. [W3]"),
        "sources": [
            {"n": 1, "title": "Virtu Financial", "url": "https://en.wikipedia.org/wiki/Virtu_Financial",
             "domain": "wikipedia.org", "tier": "press"},
            {"n": 2, "title": "SEC press release", "url": "https://www.sec.gov/newsroom/press-releases/2025-5",
             "domain": "sec.gov", "tier": "official"},
            {"n": 3, "title": "r/investing", "url": "https://www.reddit.com/r/investing/comments/a/",
             "domain": "reddit.com", "tier": "community"},
        ],
        "tiers": ["official", "press", "community"],
        "followups": [
            {"text": "What does the 10-K say about liquidity providers?", "kind": "filings"},
            {"text": "How did Virtu respond to the outage?", "kind": "web"},
        ],
        "dropped_units": 0,
    }
    base["source_state"] = "filings_plus_web_background"
    return base


def verification_failed_result() -> dict:
    return {
        "answer": ("I could not verify every factual sentence against its cited SEC passage, "
                   "so no unsupported answer was returned."),
        "route": "narrative", "tier": None, "citations": [], "suggestions": [], "enrichment": None,
        "tickers": ["HOOD"], "latency_ms": 12000, "can_rate": True, "verification_failed": True,
        "evidence_unavailable": True, "outside_corpus_transcript": False,
        "error_code": "verification_failed", "source_state": "unavailable",
        "usage": {"input_tokens": 9000, "output_tokens": 300, "total_tokens": 9300},
        "cache_hit": False, "conversation_continuable": True, "omitted_sentences": 0,
        "omitted_details": [],
        "next_actions": [{"kind": "retry"},
                         {"kind": "ask_instead", "question": "What was Robinhood's revenue last quarter?"},
                         {"kind": "ask_instead", "question": "List every risk factor in HOOD's latest filing"}],
        "report": None, "query_id": 94,
    }


def pending_filing_result() -> dict:
    return {
        "answer": ("The newest requested HOOD 10-Q filing, accession 0001783879-26-000041, is "
                   "registered with ingestion status pending, so its SEC passages are not available "
                   "yet. No older filing was substituted."),
        "route": "narrative", "tier": None, "citations": [], "suggestions": [], "enrichment": None,
        "tickers": ["HOOD"], "latency_ms": 2100, "can_rate": True, "verification_failed": False,
        "evidence_unavailable": True, "outside_corpus_transcript": False,
        "error_code": "evidence_unavailable", "source_state": "unavailable",
        "usage": {"input_tokens": 1200, "output_tokens": 80, "total_tokens": 1280},
        "cache_hit": False, "conversation_continuable": True, "omitted_sentences": 0,
        "omitted_details": [],
        "next_actions": [{"kind": "pending_filing", "accession": "0001783879-26-000041", "status": "pending"},
                         {"kind": "ask_instead", "question": "What was Robinhood's revenue last quarter?"}],
        "report": None, "query_id": 95,
    }


def build_cases() -> list[dict]:
    """Every fixture case as ``{"name", "result", "presentation"}``."""
    live_narrative = live_narrative_result()
    fixtures = [
        ("demo numeric answer", demo_result("What was Apple's revenue last quarter?", "AAPL"), {}),
        ("demo narrative answer with three citations",
         demo_result("What are the main risk factors Tesla lists in its latest 10-K?", "TSLA"), {}),
        ("demo analysis report",
         demo_result("Analyze Apple's income statement and create an analyst report", "AAPL"), {}),
        ("demo refusal", demo_result("Should I buy Apple before earnings?", "AAPL"), {}),
        ("error result: service busy",
         error_result("The answer service is handling its maximum number of questions. Retry shortly.",
                      "service_busy", "concurrency_limit"), {}),
        ("partial narrative answer before the web background",
         {key: value for key, value in live_narrative.items() if key != "query_id"}, {}),
        ("same filing pair", same_filing_pair_result(), {}),
        ("tier 2 press release fact", tier2_result(), {}),
        ("web background with a who-is line, dates and follow-ups", enrichment_result(), {}),
        ("verification failed with restated questions", verification_failed_result(), {}),
        ("evidence unavailable with a pending filing", pending_filing_result(),
         {"can_ingest": True}),
    ]
    return [{"name": name, "result": result, "presentation": build(result, **options)}
            for name, result, options in fixtures]


def render() -> str:
    return json.dumps({"contract": CONTRACT, "cases": build_cases()},
                      ensure_ascii=False, indent=1) + "\n"


if __name__ == "__main__":
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(render(), encoding="utf-8")
    print(f"wrote {TARGET}")
