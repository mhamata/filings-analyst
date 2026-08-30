"""Generate the numeric golden set from the facts table (PRD 13.2).

Every ingested company yields questions with exact known answers, phrased in
varied templates so the analyzer's period resolution gets tested, not one
string format. Run after ingesting at least one company:

    python -m eval.build_numeric_golden
"""
from __future__ import annotations

import json
import random
from pathlib import Path

from fa import facts
from fa.db import connect

OUTPUT = Path(__file__).resolve().parent / "golden_numeric.jsonl"

NAMES = {"revenue": "revenue", "net_income": "net income",
         "eps_diluted": "diluted EPS", "gross_profit": "gross profit",
         "operating_income": "operating income", "capex": "capital expenditures",
         "operating_cash_flow": "operating cash flow", "rnd": "R&D expense",
         "total_assets": "total assets", "cash": "cash and cash equivalents"}

TEMPLATES = [
    "What was {company}'s {metric} for the quarter ended {end}?",
    "{ticker}: {metric} in the three months ending {end}?",
    "How much {metric} did {company} report for the period ending {end}?",
    "What is {ticker}'s most recent quarterly {metric}?",   # tests 'latest' resolution
]


def build(per_company: int = 12, seed: int = 7) -> list[dict]:
    random.seed(seed)
    conn = connect()
    questions: list[dict] = []
    try:
        companies = conn.execute(
            "select cik, ticker, name from companies order by ticker").fetchall()
        for cik, ticker, name in companies:
            metrics = random.sample(list(NAMES), k=min(6, len(NAMES)))
            for metric in metrics:
                period = "quarter" if metric not in facts.INSTANT_METRICS else "instant"
                rows = facts.get_metric(conn, cik, metric, period="quarter", n=6)
                if not rows:
                    continue
                for fact in random.sample(rows, k=min(2, len(rows))):
                    template = random.choice(TEMPLATES)
                    latest_only = template.startswith("What is")
                    target = rows[0] if latest_only else fact
                    end = target["end_date"]
                    questions.append({
                        "id": f"num-{ticker}-{metric}-{end}",
                        "kind": "numeric",
                        "tickers": [ticker],
                        "metric": metric,
                        "question": template.format(
                            company=name, ticker=ticker, metric=NAMES[metric],
                            end=end.strftime("%B %-d, %Y")),
                        "expected_value": float(target["val"]),
                        "unit": target["unit"],
                        "period_end": str(target["end_date"]),
                        "expected_accession": target.get("accession"),
                        "derived": bool(target.get("derived")),
                    })
    finally:
        conn.close()
    random.shuffle(questions)
    return questions[:per_company * max(1, len({q['tickers'][0] for q in questions}))]


if __name__ == "__main__":
    rows = build()
    with open(OUTPUT, "w") as handle:
        for row in rows:
            handle.write(json.dumps(row, default=str) + "\n")
    print(f"{len(rows)} numeric golden questions -> {OUTPUT}")
