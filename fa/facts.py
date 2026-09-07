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
from fa.operations import advance_corpus_version

# Metric name users ask for -> ordered XBRL concept aliases (first match wins).
METRICS: dict[str, list[str]] = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                "SalesRevenueNet", "RevenueFromContractWithCustomerIncludingAssessedTax",
                # Banks (e.g. GS) report total net revenues here; last so it
                # never outranks the standard concepts for non-financials.
                "RevenuesNetOfInterestExpense"],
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


def normalize_ticker(ticker: str) -> str:
    """Return the canonical database representation of a ticker symbol."""
    return ticker.strip().upper()


def lookup_company(conn: psycopg.Connection, ticker: str) -> tuple | None:
    """Resolve current aliases first, retaining companies.ticker compatibility."""
    normalized = normalize_ticker(ticker)
    with conn.cursor() as cursor:
        cursor.execute(
            """select c.cik, c.name, c.ticker
               from company_tickers ct
               join companies c on c.cik = ct.cik
               where ct.ticker = %s
               union all
               select c.cik, c.name, c.ticker
               from companies c
               where c.ticker = %s
                 and not exists (
                   select 1 from company_tickers ct where ct.ticker = %s
                 )
               limit 1""",
            (normalized, normalized, normalized),
        )
        return cursor.fetchone()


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
        inserted = max(0, cursor.rowcount)
    if inserted:
        advance_corpus_version(
            conn,
            "Tier 1 companyfacts ingestion",
            {"cik": cik, "fact_rows": inserted},
        )
    conn.commit()
    return inserted


# --------------------------------------------------------------- pure logic --

def pick_canonical(rows: list[dict], concepts: list[str] | None = None) -> list[dict]:
    """One row per period end using declared alias, frame, and filing priority.

    Input rows may repeat each period (original filing, later comparatives).
    The first declared concept wins; occurrences of that concept prefer an SEC
    frame and then the latest filing. The accession is a deterministic final
    tie-break, so database row order can never change an answer.
    """
    concept_rank = {concept: len(concepts) - index
                    for index, concept in enumerate(concepts or [])}
    ordered = sorted(rows, key=lambda r: (
        r["end_date"],
        concept_rank.get(r.get("concept"), 0),
        r.get("frame") is not None,   # framed occurrence preferred
        r.get("filed") or date.min,   # then the most recently filed
        r.get("accession") or "",     # deterministic amendment tie-break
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
    source_rows = [annual, *sorted(inside, key=lambda row: row["end_date"])]
    return {"concept": annual["concept"], "val": value, "start_date": q4_start,
            "end_date": annual["end_date"], "frame": None,
            "form": annual.get("form"), "filed": annual.get("filed"),
            "accession": annual.get("accession"),
            "primary_doc": annual.get("primary_doc"),
            "derivation_sources": [
                {"concept": source.get("concept"), "value": source.get("val"),
                 "start": str(source.get("start_date") or ""),
                 "end": str(source.get("end_date") or ""),
                 "form": source.get("form"), "filed": source.get("filed"),
                 "accession": source.get("accession"),
                 "primary_doc": source.get("primary_doc")}
                for source in source_rows
            ],
            "derived": True}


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
            f"""select f.concept, f.val, f.start_date, f.end_date, f.frame,
                       f.form, f.filed, f.accession, fi.primary_doc
                from facts f
                left join filings fi on fi.accession = f.accession
                where f.cik = %s and f.taxonomy = 'us-gaap'
                  and f.concept = any(%s) and f.unit = %s {duration_clause}
                order by f.end_date desc,
                         array_position(%s, f.concept),
                         (f.frame is not null) desc,
                         f.filed desc nulls last,
                         f.accession desc nulls last""", [*params, concepts])
        columns = [c.name for c in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]


def get_metric(conn: psycopg.Connection, cik: int, metric: str,
               period: str = "quarter", n: int = 1,
               end_before: date | None = None) -> list[dict]:
    """Up to n most recent canonical values for one metric, newest first."""
    concepts = METRICS[metric]
    unit = default_unit(metric)
    effective_period = "instant" if metric in INSTANT_METRICS else period

    rows = pick_canonical(
        _fetch(conn, cik, concepts, unit, effective_period, end_before), concepts)

    # Quarter subtraction applies to additive dollar totals. Annual EPS and
    # weighted-average shares cannot be subtracted into a valid Q4 figure;
    # preserve their directly reported quarters and leave gaps unavailable.
    if effective_period == "quarter" and metric not in INSTANT_METRICS and unit == "USD":
        annuals = pick_canonical(
            _fetch(conn, cik, concepts, unit, "annual", end_before), concepts)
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
            """select distinct on (f.cik)
                      f.cik, f.concept, f.val, f.start_date, f.end_date,
                      f.form, f.filed, f.accession, fi.primary_doc, f.unit
               from facts f
               left join filings fi on fi.accession = f.accession
               where f.taxonomy = 'us-gaap' and f.concept = any(%s)
                 and f.unit = %s and f.frame = %s and f.cik = any(%s)
               order by f.cik, array_position(%s, f.concept),
                        f.filed desc nulls last, f.accession desc nulls last""",
            (concepts, default_unit(metric), frame, ciks, concepts))
        results: dict[int, dict] = {}
        for (cik, concept, val, start_date, end_date, form, filed, accession,
             primary_doc, unit) in cursor.fetchall():
            results[cik] = {
                "cik": cik, "metric": metric, "concept": concept,
                "val": float(val), "start_date": start_date,
                "end_date": end_date, "frame": frame, "form": form,
                "filed": filed, "accession": accession, "taxonomy": "us-gaap",
                "primary_doc": primary_doc, "unit": unit,
                "derived": False,
            }
    return results


def latest_common_frame(conn: psycopg.Connection, metric: str, ciks: list[int],
                        period: str = "quarter", *,
                        end_on: date | None = None,
                        fiscal_year: int | None = None) -> str | None:
    """Newest SEC calendar frame for which every requested company has a fact.

    A comparison is only meaningful when every value belongs to the same SEC
    frame. Returning ``None`` is intentional: callers must refuse an
    apples-to-oranges comparison rather than silently choose independent dates.
    """
    if len(set(ciks)) < 2:
        return None
    concepts = METRICS[metric]
    unit = default_unit(metric)
    params: list[Any] = [concepts, unit, ciks]
    if metric in INSTANT_METRICS:
        duration_clause = "and f.start_date is null"
    else:
        low, high = _DURATION_DAYS[period]
        duration_clause = (
            "and f.start_date is not null "
            "and (f.end_date - f.start_date) between %s and %s")
        params.extend([low, high])
    if end_on is not None:
        duration_clause += " and f.end_date = %s"
        params.append(end_on)
    elif fiscal_year is not None:
        duration_clause += " and extract(year from f.end_date) = %s"
        params.append(fiscal_year)
    params.append(len(set(ciks)))
    with conn.cursor() as cursor:
        cursor.execute(
            f"""select f.frame
                from facts f
                where f.taxonomy = 'us-gaap' and f.concept = any(%s)
                  and f.unit = %s and f.cik = any(%s) and f.frame is not null
                  {duration_clause}
                group by f.frame
                having count(distinct f.cik) = %s
                order by max(f.end_date) desc, f.frame desc
                limit 1""", params)
        row = cursor.fetchone()
    return row[0] if row else None


def financial_metric_tool(conn: psycopg.Connection, ticker: str, metric: str,
                          period: str = "quarter", n: int = 1) -> dict:
    """The router's and the agent's window into Tier 1. Data plus provenance,
    never prose: the model turns this into a sentence and cites the accession."""
    normalized_ticker = normalize_ticker(ticker)
    row = lookup_company(conn, normalized_ticker)
    if not row:
        return {"error": f"{ticker} is not in the ingested universe"}
    cik, name, _primary_ticker = row
    if metric not in METRICS:
        return {"error": f"unknown metric {metric}", "known": sorted(METRICS)}
    facts = get_metric(conn, cik, metric, period=period, n=n)
    if not facts:
        return {"company": name, "results": [],
                "note": "No tagged fact for this metric and period yet."}
    def clean(value: float) -> float | int:
        value = float(value)
        return int(value) if value.is_integer() else value

    return {"company": name, "ticker": normalized_ticker, "cik": cik, "results": [
        {"metric": f["metric"], "concept": f["concept"], "value": clean(f["val"]),
         "unit": f["unit"], "start": str(f.get("start_date") or ""),
         "end": str(f["end_date"]), "filed": str(f.get("filed") or ""),
         "frame": f.get("frame"), "form": f.get("form"),
         "taxonomy": "us-gaap",
         "accession": f.get("accession"), "primary_doc": f.get("primary_doc"),
         "derivation_sources": f.get("derivation_sources", []),
         "cik": cik, "ticker": normalized_ticker, "company": name,
         "source": {"cik": cik, "taxonomy": "us-gaap",
                    "accession": f.get("accession"), "form": f.get("form"),
                    "period_end": str(f["end_date"]),
                    "primary_doc": f.get("primary_doc")},
         "derived": f["derived"], "tier": 1}
        for f in facts]}
