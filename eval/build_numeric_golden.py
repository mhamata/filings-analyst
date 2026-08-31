"""Generate a candidate numeric golden set from the facts table (PRD 13.2).

This is an explicit dataset-authoring tool, never part of benchmark execution.
Generated candidates still require independent review before they become
release evidence.

    python3 -m eval.build_numeric_golden
"""
from __future__ import annotations

import hashlib
import json
import random
import re
from pathlib import Path
from typing import Any

from fa import facts
from fa.db import connect

OUTPUT = Path(__file__).resolve().parent / "golden_numeric.jsonl"

NAMES = {"revenue": "revenue", "net_income": "net income",
         "eps_diluted": "diluted EPS", "gross_profit": "gross profit",
         "operating_income": "operating income", "capex": "capital expenditures",
         "operating_cash_flow": "operating cash flow", "rnd": "R&D expense",
         "total_assets": "total assets", "cash": "cash and cash equivalents"}

DATED_TEMPLATES = [
    "What was {company}'s {metric} for the quarter ended {end}?",
    "{ticker}: {metric} in the three months ending {end}?",
    "How much {metric} did {company} report for the period ending {end}?",
]
LATEST_TEMPLATE = "What is {ticker}'s most recent quarterly {metric}?"
_WHITESPACE = re.compile(r"\s+")


def _source_target(ticker: str, metric: str, fact: dict) -> tuple[str, ...]:
    """Identity of one source-bound metric observation."""
    return (
        ticker.upper(),
        metric,
        str(fact.get("start_date") or ""),
        str(fact["end_date"]),
        str(fact.get("accession") or ""),
        str(fact.get("unit") or ""),
    )


def _deduplicate_facts(ticker: str, metric: str, rows: list[dict]) -> list[dict]:
    """Keep one deterministic row for each source target."""
    ordered = sorted(
        rows,
        key=lambda row: (
            str(row["end_date"]),
            str(row.get("start_date") or ""),
            str(row.get("accession") or ""),
            str(row.get("val") or ""),
        ),
        reverse=True,
    )
    unique: dict[tuple[str, ...], dict] = {}
    for row in ordered:
        unique.setdefault(_source_target(ticker, metric, row), row)
    return list(unique.values())


def _stable_id(ticker: str, metric: str, fact: dict, question: str) -> str:
    identity = (*_source_target(ticker, metric, fact), question)
    fingerprint = hashlib.sha256(
        json.dumps(identity, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:12]
    return f"num-{ticker}-{metric}-{fact['end_date']}-{fingerprint}"


def _question_key(question: str, source_target: tuple[str, ...]) -> tuple:
    normalized = _WHITESPACE.sub(" ", question.strip().casefold())
    return normalized, source_target


def build(per_company: int = 12, seed: int = 7) -> list[dict]:
    """Build deterministic unique candidates without touching global RNG state."""
    generator = random.Random(seed)
    connection = connect()
    questions: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_cases: set[tuple] = set()
    seen_questions: set[str] = set()
    try:
        companies = connection.execute(
            "select cik, ticker, name from companies order by ticker").fetchall()
        for cik, ticker, name in companies:
            metrics = generator.sample(
                sorted(NAMES), k=min(6, len(NAMES)))
            for metric in metrics:
                period = (
                    "instant" if metric in facts.INSTANT_METRICS else "quarter")
                raw_rows = facts.get_metric(
                    connection, cik, metric, period=period, n=6)
                rows = _deduplicate_facts(ticker, metric, raw_rows)
                if not rows:
                    continue
                latest_target = _source_target(ticker, metric, rows[0])
                selected = generator.sample(rows, k=min(2, len(rows)))
                for fact in selected:
                    source_target = _source_target(ticker, metric, fact)
                    templates = list(DATED_TEMPLATES)
                    if source_target == latest_target:
                        templates.append(LATEST_TEMPLATE)
                    generator.shuffle(templates)
                    question = ""
                    case_key: tuple = ()
                    for template in templates:
                        candidate = template.format(
                            company=name,
                            ticker=ticker,
                            metric=NAMES[metric],
                            end=fact["end_date"].strftime("%B %-d, %Y"),
                        )
                        candidate_key = _question_key(candidate, source_target)
                        normalized_question = candidate_key[0]
                        if (candidate_key in seen_cases or
                                normalized_question in seen_questions):
                            continue
                        question = candidate
                        case_key = candidate_key
                        break
                    if not question:
                        continue
                    record_id = _stable_id(ticker, metric, fact, question)
                    if record_id in seen_ids:
                        raise RuntimeError(
                            f"stable numeric ID collision: {record_id}")
                    seen_cases.add(case_key)
                    seen_questions.add(case_key[0])
                    seen_ids.add(record_id)
                    questions.append({
                        "id": record_id,
                        "kind": "numeric",
                        "tickers": [ticker],
                        "metric": metric,
                        "question": question,
                        "expected_value": float(fact["val"]),
                        "unit": fact["unit"],
                        "period_end": str(fact["end_date"]),
                        "expected_accession": fact.get("accession"),
                        "derived": bool(fact.get("derived")),
                    })
    finally:
        connection.close()
    generator.shuffle(questions)
    company_count = len({question["tickers"][0] for question in questions})
    return questions[:per_company * max(1, company_count)]


if __name__ == "__main__":
    rows = build()
    with OUTPUT.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, default=str) + "\n")
    print(f"{len(rows)} numeric golden questions -> {OUTPUT}")
