"""Tier 1 structured facts: XBRL companyfacts into Postgres, out as answers.

Why numbers never go through vector search (PRD Section 8): embeddings carry
meaning, not magnitude. "Revenue was $94.9 billion" and "Revenue was $89.5
billion" embed almost identically. The only reliable way to answer "what was
X in period Y" is to look it up in data the filer tagged under a controlled
taxonomy. That is XBRL.

Three gotchas this module designs around (PRD 8.2):
1. fy/fp describe the FILING, not the fact. A year-ago comparative inside the
   FY2026 Q3 10-Q carries fy=2026. Periods resolve from start/end dates only.
2. Every period appears multiple times (original, comparative, annual recap).
   The SEC marks one occurrence canonical with a `frame`; prefer it, then the
   most recently filed.
3. Q4 is never reported as a quarter. It is derived: full year minus Q1-Q3.

The period logic lives in pure functions (`pick_canonical`, `derive_q4`) so
the trickiest behavior in the pipeline is unit-testable without a database.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import psycopg

from fa.edgar_client import EdgarClient

# Metric name users ask for -> ordered XBRL concept aliases (first match wins).
METRICS: dict[str, list[str]] = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                "SalesRevenueNet", "RevenueFromContractWithCustomerIncludingAssessedTax"],
    "cost_of_revenue": ["CostOfRevenue", "CostOfGoodsAndServicesSold"],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "eps_diluted": ["EarningsPerShareDiluted"],
    "eps_basic": ["EarningsPerShareBasic"],
    "rnd": ["ResearchAndDevelopmentExpense"],
    "sga": ["SellingGeneralAndAdministrativeExpense"],
    "operating_cash_flow": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment"],
    "total_assets": ["Assets"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue"],
    "long_term_debt": ["LongTermDebtNoncurrent", "LongTermDebt"],
    "shares_diluted": ["WeightedAverageNumberOfDilutedSharesOutstanding"],
}

# Balance-sheet metrics: instant (no start date), and Q4 derivation is meaningless.
INSTANT_METRICS = {"total_assets", "cash", "long_term_debt"}

_DURATION_DAYS = {"quarter": (80, 100), "annual": (350, 380)}


def default_unit(metric: str) -> str:
    if metric.startswith("eps"):
        return "USD/shares"
    if metric == "shares_diluted":
        return "shares"
    return "USD"


# ------------------------------------------------------------------ loading --

def load_companyfacts(conn: psycopg.Connection, client: EdgarClient, cik: int) -> int:
    """Flatten the companyfacts JSON into rows. Idempotent via the unique key."""
    payload = client.companyfacts(cik)
    rows: list[tuple] = []
    for taxonomy, concepts in payload.get("facts", {}).items():
        for concept, body in concepts.items():
            for unit, facts in body.get("units", {}).items():
                for fact in facts:
                    if fact.get("val") is None or not fact.get("end"):
                        continue
                    rows.append((cik, taxonomy, concept, unit, fact["val"],
                                 fact.get("start"), fact["end"], fact.get("fy"),
                                 fact.get("fp"), fact.get("frame"),
                                 fact.get("form"), fact.get("filed"),
                                 fact.get("accn")))
    with conn.cursor() as cursor:
        cursor.executemany(
            """insert into facts (cik, taxonomy, concept, unit, val, start_date,
                                  end_date, fy, fp, frame, form, filed, accession)
               values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               on conflict do nothing""", rows)
    conn.commit()
    return len(rows)


# --------------------------------------------------------------- pure logic --

def pick_canonical(rows: list[dict]) -> list[dict]:
    """One row per period end: prefer the SEC-framed occurrence, then latest filed.

    Input rows may repeat each period (original filing, later comparatives).
    Sorting puts the preferred occurrence first; the first one per end wins.
    """
    ordered = sorted(rows, key=lambda r: (
        r["end_date"],
        r.get("frame") is not None,   # framed occurrence preferred
        r.get("filed") or date.min,   # then the most recently filed
    ), reverse=True)
    seen_ends: set = set()
    canonical = []
    for row in ordered:
        if row["end_date"] in seen_ends:
            continue
        seen_ends.add(row["end_date"])
        canonical.append(row)
    return canonical


def derive_q4(annual: dict, quarters: list[dict]) -> dict | None:
    """FY total minus the three quarters inside it. None unless exactly three fit."""
    if annual.get("start_date") is None:
        return None
    inside = [q for q in quarters
              if q.get("start_date") and annual["start_date"] <= q["start_date"]
              and q["end_date"] < annual["end_date"]]
    if len(inside) != 3:
        return None
    value = annual["val"] - sum(q["val"] for q in inside)
    q4_start = max(q["end_date"] for q in inside) + timedelta(days=1)
    return {"concept": annual["concept"], "val": value, "start_date": q4_start,
            "end_date": annual["end_date"], "frame": None,
            "form": annual.get("form"), "filed": annual.get("filed"),
            "accession": annual.get("accession"), "derived": True}


# ------------------------------------------------------------------ queries --

def _fetch(conn: psycopg.Connection, cik: int, concepts: list[str], unit: str,
           period: str, end_before: date | None) -> list[dict]:
    if period == "instant":
        duration_clause = "and f.start_date is null"
        params: list[Any] = [cik, concepts, unit]
    else:
        low, high = _DURATION_DAYS[period]
        duration_clause = ("and f.start_date is not null "
                           "and (f.end_date - f.start_date) between %s and %s")
        params = [cik, concepts, unit, low, high]
    if end_before:
        duration_clause += " and f.end_date <= %s"
        params.append(end_before)
    with conn.cursor() as cursor:
        cursor.execute(
            f"""select concept, val, start_date, end_date, frame, form, filed, accession
                from facts f
                where cik = %s and concept = any(%s) and unit = %s {duration_clause}
                order by end_date desc""", params)
        columns = [c.name for c in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]


def get_metric(conn: psycopg.Connection, cik: int, metric: str,
               period: str = "quarter", n: int = 1,
               end_before: date | None = None) -> list[dict]:
    """Up to n most recent canonical values for one metric, newest first."""
    concepts = METRICS[metric]
    unit = default_unit(metric)
    effective_period = "instant" if metric in INSTANT_METRICS else period

    rows = pick_canonical(_fetch(conn, cik, concepts, unit, effective_period, end_before))

    if effective_period == "quarter" and metric not in INSTANT_METRICS:
        annuals = pick_canonical(_fetch(conn, cik, concepts, unit, "annual", end_before))
        known_ends = {r["end_date"] for r in rows}
        for annual in annuals:
            q4 = derive_q4(annual, rows)
            if q4 and q4["end_date"] not in known_ends:
                rows.append(q4)
        rows.sort(key=lambda r: r["end_date"], reverse=True)

    for row in rows:
        row.setdefault("derived", False)
        row["metric"] = metric
        row["unit"] = unit
    return rows[:n]


def get_metric_for_frame(conn: psycopg.Connection, metric: str, frame: str,
                         ciks: list[int]) -> dict[int, dict]:
    """One metric for several companies on the same calendar frame (comparisons)."""
    concepts = METRICS[metric]
    with conn.cursor() as cursor:
        cursor.execute(
            """select cik, concept, val, end_date, form, accession
               from facts where concept = any(%s) and frame = %s and cik = any(%s)""",
            (concepts, frame, ciks))
        results: dict[int, dict] = {}
        for cik, concept, val, end_date, form, accession in cursor.fetchall():
            if cik not in results:  # first alias in METRICS order wins
                results[cik] = {"cik": cik, "metric": metric, "concept": concept,
                                "val": float(val), "end_date": end_date,
                                "form": form, "accession": accession}
    return results


def financial_metric_tool(conn: psycopg.Connection, ticker: str, metric: str,
                          period: str = "quarter", n: int = 1) -> dict:
    """The router's and the agent's window into Tier 1. Data plus provenance,
    never prose: the model turns this into a sentence and cites the accession."""
    with conn.cursor() as cursor:
        cursor.execute("select cik, name from companies where ticker = %s",
                       (ticker.upper(),))
        row = cursor.fetchone()
    if not row:
        return {"error": f"{ticker} is not in the ingested universe"}
    cik, name = row
    if metric not in METRICS:
        return {"error": f"unknown metric {metric}", "known": sorted(METRICS)}
    facts = get_metric(conn, cik, metric, period=period, n=n)
    if not facts:
        return {"company": name, "results": [],
                "note": "No tagged fact for this metric and period yet."}
    def clean(value: float) -> float | int:
        value = float(value)
        return int(value) if value.is_integer() else value

    return {"company": name, "results": [
        {"metric": f["metric"], "concept": f["concept"], "value": clean(f["val"]),
         "unit": f["unit"], "start": str(f.get("start_date") or ""),
         "end": str(f["end_date"]), "filed": str(f.get("filed") or ""),
         "accession": f.get("accession"), "derived": f["derived"], "tier": 1}
        for f in facts]}
