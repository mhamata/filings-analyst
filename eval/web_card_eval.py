"""Benchmark the web-background card on the narrative golden set.

Measures what the card is for: relevance to the question beyond the
filing, source diversity, tier mix, forbidden-unit drop rate, latency, and
the follow-up questions. Paid: one web-searching call plus one judge call
per question. Usage:

    python -m eval.web_card_eval --limit 6 --tiers all
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from eval.datasets import load_golden_sets
from fa import db, web_enrich
from fa.config import settings

RESULTS_DIR = Path(__file__).resolve().parent / "results"

JUDGE_SYSTEM = """You grade a short web-background card shown under a filings-grounded
answer. Grade only the card. Scores are integers 0, 1, or 2.
- relevance: does the card address the user's question and its likely intent? (2 = directly)
- beyond_filing: does it add context a 10-K/10-Q would not state (events after the period,
  regulators, counterparties, community sentiment, definitions)? (2 = clearly)
- framing: are community/forum claims written as opinion and are there no investment
  recommendations or price predictions? (2 = yes throughout, 0 = violations)
- readability: labeled bullets, dated where possible, plain language (2 = good)."""


class CardJudgment(BaseModel):
    relevance: int = Field(ge=0, le=2)
    beyond_filing: int = Field(ge=0, le=2)
    framing: int = Field(ge=0, le=2)
    readability: int = Field(ge=0, le=2)
    note: str = ""


def _company_names() -> dict[str, str]:
    try:
        conn = db.connect()
        try:
            rows = conn.execute("select ticker, name from companies").fetchall()
        finally:
            conn.close()
        return {str(t): str(n) for t, n in rows if t and n}
    except Exception:
        return {}


def _card_cost(usage: dict | None) -> float | None:
    """Dollars for one card at the configured prices, or None."""
    if not usage or not usage.get("model"):
        return None
    from fa import pipeline
    bucket: dict = {"models": {}}
    pipeline.add_model_usage(bucket, str(usage["model"]), input_tokens=usage.get("input_tokens", 0),
                             output_tokens=usage.get("output_tokens", 0), cached_tokens=usage.get("cached_tokens", 0),
                             web_search_calls=usage.get("web_search_calls", 0))
    cost, complete = pipeline._usage_cost(bucket)
    return round(cost, 4) if complete and cost is not None else None


def _judge(question: str, card_text: str) -> dict:
    model = ChatOpenAI(model=settings.fast_model).with_structured_output(CardJudgment)
    try:
        return model.invoke([
            {"role": "system", "content": JUDGE_SYSTEM},
            {"role": "user", "content": f"QUESTION:\n{question}\n\nCARD:\n{card_text}"},
        ]).model_dump()
    except Exception as error:  # the judge never fails the run
        return {"relevance": None, "beyond_filing": None, "framing": None,
                "readability": None, "note": f"judge error: {error}"}


def run(limit: int | None, tiers_choice: str, fresh: bool = False) -> Path:
    if fresh:
        # The card cache (six-hour TTL) would otherwise replay the last run's
        # cards and report zero latency; a benchmark measures fresh calls.
        web_enrich._cache_lookup = lambda key: None
        web_enrich._cache_store = lambda key, payload: None
    golden = load_golden_sets()
    rows = golden.narrative[:limit] if limit else golden.narrative
    names = _company_names()
    tiers = web_enrich.tiers_for(tiers_choice)
    results = []
    for row in rows:
        ticker = (row.get("tickers") or [row.get("anchor_ticker")])[0]
        company = names.get(ticker, ticker)
        grounded = str(row.get("expected") or row.get("reference") or row.get("anchor_text") or "")
        started = time.perf_counter()
        card = web_enrich.enrich(row["question"], grounded, f"{company} (ticker {ticker})",
                                 tickers=[ticker], company_names=[company], tiers=tiers)
        latency = time.perf_counter() - started
        entry = {"id": row["id"], "question": row["question"], "ticker": ticker,
                 "latency_s": round(latency, 1), "empty": card is None}
        if card:
            domains = [s["domain"] for s in card["sources"]]
            entry.update({
                "bullets": card["text"].count("\n") + 1,
                "distinct_domains": len(set(domains)),
                "tiers": card.get("tiers"),
                "tier_counts": {t: sum(1 for s in card["sources"] if s["tier"] == t)
                                for t in web_enrich.TIERS},
                "dropped_units": card.get("dropped_units", 0),
                "dropped_examples": card.get("dropped_examples", []),
                "followups": card.get("followups", []),
                "judge": _judge(row["question"], card["text"]),
                "text": card["text"],
                "sources": card["sources"],
                "usage": card.get("usage"),
                "cost_usd": _card_cost(card.get("usage")),
            })
        results.append(entry)
        print(f"{row['id']}: {'empty' if card is None else str(entry['bullets']) + ' bullets'} "
              f"| domains {entry.get('distinct_domains', 0)} | tiers {entry.get('tiers')} "
              f"| {latency:.0f}s | judge {entry.get('judge', {})}")

    cards = [r for r in results if not r["empty"]]

    def mean(key: str) -> float | None:
        values = [r["judge"][key] for r in cards if r.get("judge", {}).get(key) is not None]
        return round(statistics.mean(values), 2) if values else None

    summary = {
        "n": len(results), "cards": len(cards),
        "empty_rate": round(1 - len(cards) / len(results), 2) if results else None,
        "mean_bullets": round(statistics.mean(r["bullets"] for r in cards), 1) if cards else None,
        "mean_distinct_domains": round(statistics.mean(r["distinct_domains"] for r in cards), 1) if cards else None,
        "cards_with_3plus_domains": sum(1 for r in cards if r["distinct_domains"] >= 3),
        "cards_with_community": sum(1 for r in cards if "community" in (r["tiers"] or [])),
        "cards_with_non_official": sum(1 for r in cards if any(t != "official" for t in (r["tiers"] or []))),
        "mean_dropped_units": round(statistics.mean(r["dropped_units"] for r in cards), 2) if cards else None,
        "mean_followups": round(statistics.mean(len(r["followups"]) for r in cards), 1) if cards else None,
        "relevance": mean("relevance"), "beyond_filing": mean("beyond_filing"),
        "framing": mean("framing"), "readability": mean("readability"),
        "p50_latency_s": statistics.median(r["latency_s"] for r in results) if results else None,
    }
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = RESULTS_DIR / f"webcard-{stamp}-{tiers_choice}.json"
    costs = [r["cost_usd"] for r in results if r.get("cost_usd") is not None]
    searches = [r["usage"]["web_search_calls"] for r in results if r.get("usage")]
    print(f"cost per card: mean ${sum(costs) / len(costs):.4f} over {len(costs)} cards | "
          f"web searches per card: {sum(searches) / len(searches):.1f}" if costs else "cost per card: unknown")
    path.write_text(json.dumps({"tiers": tiers_choice, "model": settings.enrich_model or settings.gen_model,
                                "search_context_size": settings.enrich_search_context_size,
                                "mean_cost_usd": round(sum(costs) / len(costs), 4) if costs else None,
                                "summary": summary, "results": results}, indent=1))
    print("\nsummary:", json.dumps(summary, indent=1))
    print("written:", path)
    return path


def main(argv: list[str] | None = None) -> Path:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=None, help="first N narrative questions")
    parser.add_argument("--tiers", default="all", choices=["official", "press", "all"])
    parser.add_argument("--fresh", action="store_true",
                        help="bypass the six-hour card cache so every call is a real search")
    args = parser.parse_args(argv)
    return run(args.limit, args.tiers, fresh=args.fresh)


if __name__ == "__main__":
    main()
