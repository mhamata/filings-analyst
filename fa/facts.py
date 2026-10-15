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
4. Companyfacts mixes forms. A proxy statement or an 8-K can tag the same
   concept and period as the 10-K, often with the SEC frame. Periodic reports
   are read (PERIODIC_FORMS, periodic_form_sql), plus 8-K rows that restate a
   period the issuer's periodic reports cover (admitted_restatements).

The period logic lives in pure functions (`pick_canonical`, `derive_q4`) so
the trickiest behavior in the pipeline is unit-testable without a database.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import hashlib
import json
import math
from typing import Any, Iterable, Mapping

import psycopg

from fa.edgar_client import EdgarClient
from fa import ingest_backend
from fa.operations import advance_corpus_version
from fa import earnings, fiscal
from fa.core_backend import dispatch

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

# Financial figures come from the issuer's periodic reports: annual and
# quarterly reports, transition reports, a foreign issuer's annual report, and
# their amendments (and, since S4.9, the issuer's own 8-K restatements of
# those periods; see RESTATEMENT_FORMS). Companyfacts also carries ordinary
# us-gaap concepts from other forms. A proxy statement's pay-versus-performance table tags
# NetIncomeLoss, sometimes in unscaled millions (PG&E's DEF 14A
# 0001004980-26-000020 tags its 2025 net income as 2,593 USD), and 8-K recasts
# re-tag earlier periods outside the report of record. The SEC usually assigns
# the calendar frame to the latest filing, so pick_canonical's frame and
# latest-filed preferences chose these rows. Every facts query that feeds a
# statement cell, a metric series or answer evidence filters with
# periodic_form_sql, so every path reads the same rows and rejects the same
# forms. The rows' own form is used (companyfacts `form`); it agrees with the
# filings table on every joined row. Measured reach and the choice of forms:
# docs/coverage/S4.8-REPORT.md.
PERIODIC_FORMS: tuple[str, ...] = (
    "10-K", "10-K/A", "10-KT", "10-KT/A", "10-Q", "10-Q/A", "10-QT", "10-QT/A",
    "20-F", "20-F/A", "40-F", "40-F/A")

# An 8-K is read only as the issuer's own restatement of a period its periodic
# reports cover (S4.9, docs/coverage/S4.9-REPORT.md). Recasts for discontinued
# operations or a segment change (GPN, KMB, D, NWSA, GE, CVS, TKO) restate the
# issuer's own years and quarters, and the periodic reports filed before them
# keep the old presentation. Excluding them (S4.8) mixed presentations across
# a recast boundary and derived GPN's Q4 2024 from a recast year and as-filed
# quarters. An 8-K can also carry another entity's statements under the
# buyer's CIK: Amcor's 0001104659-25-041417 holds Berry Global's fiscal years
# ending 2023-09-30 and 2024-09-28, and Berry's balance sheets on those dates.
# admitted_restatements decides which 8-K rows are the issuer's own; proxy
# statements and every other form stay excluded.
RESTATEMENT_FORMS: tuple[str, ...] = ("8-K", "8-K/A")

# Duration buckets, in (end - start).days. statements._bucket reads these.
PERIOD_BUCKET_DAYS: tuple[tuple[str, tuple[int, int]], ...] = (
    ("quarter", (80, 100)), ("half", (170, 195)), ("nine", (260, 285)), ("annual", (350, 380)))


def is_periodic_form(form: object) -> bool:
    """Whether a fact's filing form is a periodic report (PERIODIC_FORMS)."""
    return isinstance(form, str) and form in PERIODIC_FORMS


def _form_list(forms: tuple[str, ...]) -> str:
    return ", ".join(repr(form) for form in forms)


def _alias(alias: str) -> str:
    if not alias.isidentifier():
        raise ValueError("A facts table alias must be an identifier.")
    return alias


def periodic_form_sql(alias: str = "f", admitted: Iterable[int] = ()) -> str:
    """The SQL predicate that keeps facts filed in a periodic report, plus the
    8-K fact rows ``admitted`` as the issuer's own restatements (fact ids from
    issuer_restatement_ids).

    The forms and ids are written as literals so a query's positional
    parameters are unchanged; with no admitted id the predicate is exactly
    the periodic-form test."""
    alias = _alias(alias)
    periodic = f"{alias}.form in ({_form_list(PERIODIC_FORMS)})"
    ids = sorted({_fact_id(value) for value in admitted})
    if not ids:
        return periodic
    return (f"({periodic} or ({alias}.form in ({_form_list(RESTATEMENT_FORMS)}) "
            f"and {alias}.id in ({', '.join(str(value) for value in ids)})))")


def candidate_form_sql(alias: str = "f") -> str:
    """The predicate a row-returning query uses before keep_issuer_rows: the
    periodic forms and the 8-K forms. keep_issuer_rows then drops every 8-K
    row that admitted_restatements does not admit."""
    alias = _alias(alias)
    return f"{alias}.form in ({_form_list(PERIODIC_FORMS + RESTATEMENT_FORMS)})"


def _fact_id(value: object) -> int:
    if type(value) is not int or value <= 0:
        raise ValueError("A fact id must be a positive integer.")
    return value


def period_bucket(start: date | None, end: date) -> str | None:
    """quarter, half, nine, annual or instant; None for other durations."""
    if start is None:
        return "instant"
    days = (end - start).days
    for name, (low, high) in PERIOD_BUCKET_DAYS:
        if low <= days <= high:
            return name
    return None


def _period_key(row: Mapping) -> tuple | None:
    """(issuer, concept, unit, bucket, nominal year and month) of a fact row;
    None when its duration is not a statement period. The nominal month is
    fiscal.nominal_year_month, the period code's 52/53-week tolerance."""
    bucket = period_bucket(row.get("start_date"), row["end_date"])
    if bucket is None:
        return None
    return (row.get("cik"), row["concept"], row["unit"], bucket,
            fiscal.nominal_year_month(row["end_date"]))


def admitted_restatements(candidates: Iterable[Mapping], periodic: Iterable[Mapping]) -> frozenset[tuple]:
    """The 8-K rows that restate the issuer's own periods, as row identities
    (cik, accession, concept, unit, start_date, end_date).

    ``candidates`` are an issuer's 8-K and 8-K/A fact rows; ``periodic`` are
    the period identities (cik, concept, unit, start_date, end_date) of its
    periodic-report rows (at least those of a candidate's concept and unit
    ending within 40 days of it, which is what _restatement_evidence reads).
    Rows of several issuers may be mixed: every test is per issuer.

    1. A candidate is covered when a periodic row of the same issuer, concept
       and unit has the same duration bucket and ends in the same nominal
       month (exact ends included). A period the periodic reports never cover,
       such as a fourth quarter that only an 8-K reports as a quarter, stays out.
    2. A filing that reports an annual period ending in a month in which none
       of the given periodic rows ends a year is not the issuer's restatement
       of its own periods: none of its rows is admitted. Amcor's 8-K with Berry Global's years ending 2023-09-30 and
       2024-09-28 is one; without this test Berry's balance sheet on those
       dates would be read as Amcor's quarter-end balance sheet, because
       Amcor's own first fiscal quarter ends on the same day."""
    candidates = list(candidates)
    covered: set[tuple] = set()
    year_months: set[tuple] = set()
    for row in periodic:
        key = _period_key(row)
        if key is None:
            continue
        covered.add(key)
        if key[3] == "annual":
            year_months.add((key[0], key[4]))
    foreign = {(row.get("cik"), row.get("accession")) for row in candidates
               if (key := _period_key(row)) is not None and key[3] == "annual"
               and (key[0], key[4]) not in year_months}
    return frozenset(
        (row.get("cik"), row.get("accession"), row["concept"], row["unit"],
         row.get("start_date"), row["end_date"])
        for row in candidates
        if (row.get("cik"), row.get("accession")) not in foreign
        and (key := _period_key(row)) is not None and key in covered)


# Two ends in the same nominal month are less than 32 days apart, so the
# periodic rows that can cover a candidate lie within this many days of it.
_EVIDENCE_WINDOW_DAYS = 40


def _restatement_evidence(conn: psycopg.Connection, ciks: list[int]) -> tuple[list[dict], list[dict]]:
    """The issuers' 8-K fact rows, and the periodic-report periods of the same
    issuer, concept and unit that end within _EVIDENCE_WINDOW_DAYS of one of
    them: every periodic row admitted_restatements can use, read through the
    (cik, concept, unit, end_date) index. Two reads; the second only when the
    first finds a row."""
    with conn.cursor() as cursor:
        cursor.execute(
            f"""select f.id, f.cik, f.accession, f.concept, f.unit, f.start_date, f.end_date
                from facts f
                where f.cik = any(%s) and f.taxonomy = 'us-gaap'
                  and f.form in ({_form_list(RESTATEMENT_FORMS)})""", (ciks,))
        columns = [c.name for c in cursor.description]
        candidates = [dict(zip(columns, row)) for row in cursor.fetchall()]
        if not candidates:
            return [], []
        near = sorted({(row["cik"], row["concept"], row["unit"], row["end_date"]) for row in candidates})
        cursor.execute(
            f"""select distinct p.cik, p.concept, p.unit, p.start_date, p.end_date
                from unnest(%s::bigint[], %s::text[], %s::text[], %s::date[])
                       as c(cik, concept, unit, end_date)
                join facts p on p.cik = c.cik and p.concept = c.concept and p.unit = c.unit
                            and p.end_date between c.end_date - {_EVIDENCE_WINDOW_DAYS}
                                               and c.end_date + {_EVIDENCE_WINDOW_DAYS}
                where p.taxonomy = 'us-gaap' and {periodic_form_sql("p")}""",
            ([key[0] for key in near], [key[1] for key in near], [key[2] for key in near],
             [key[3] for key in near]))
        columns = [c.name for c in cursor.description]
        periodic = [dict(zip(columns, row)) for row in cursor.fetchall()]
    return candidates, periodic


def issuer_restatement_ids(conn: psycopg.Connection, ciks: Iterable[int]) -> frozenset[int]:
    """The fact ids of the issuers' 8-K rows that admitted_restatements admits,
    for queries that aggregate in SQL (periodic_form_sql's ``admitted``)."""
    wanted = sorted({int(cik) for cik in ciks})
    if not wanted:
        return frozenset()
    candidates, periodic = _restatement_evidence(conn, wanted)
    admitted = admitted_restatements(candidates, periodic)
    return frozenset(row["id"] for row in candidates
                     if (row["cik"], row["accession"], row["concept"], row["unit"],
                         row["start_date"], row["end_date"]) in admitted)


def keep_issuer_rows(conn: psycopg.Connection, cik: int, rows: list[dict],
                     unit: str | None = None, memo: dict | None = None) -> list[dict]:
    """Rows read with candidate_form_sql, without the 8-K rows that are not
    the issuer's own restatements. Rows without an 8-K form pass unchanged and
    no further read is made; ``unit`` stands in for rows read without one.
    ``memo`` (a dict the caller keeps for one request) shares the decision
    between the reads of one statement build or metric lookup."""
    if not any(row.get("form") in RESTATEMENT_FORMS for row in rows):
        return rows
    memo = {} if memo is None else memo
    if int(cik) not in memo:
        memo[int(cik)] = admitted_restatements(*_restatement_evidence(conn, [int(cik)]))
    admitted = memo[int(cik)]
    return [row for row in rows
            if row.get("form") not in RESTATEMENT_FORMS
            or (int(cik), row.get("accession"), row["concept"], row.get("unit", unit),
                row.get("start_date"), row["end_date"]) in admitted]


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
    # FA_INGEST selects the flatten engine (fa/ingest_backend.py); python by default.
    rows = ingest_backend.companyfacts_rows(client, cik, _companyfacts_rows)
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


def _companyfacts_rows(payload: dict, cik: int) -> list[tuple]:
    """The facts rows of one companyfacts payload, in order (the Python flatten stage)."""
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
    return rows


# --------------------------------------------------------------- pure logic --

@dispatch("facts.pick_canonical")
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


def source_snapshot(row: dict, unit: str | None = None, *, _path: set[int] | None = None,
                    _budget: list[int] | None = None, _depth: int = 0) -> dict:
    """Keep a bounded, JSON-ready source tree without turning derived rows into filings.

    Values retain their original numeric precision. Source identity is computed
    separately from display floats, so distinct Decimal facts never coalesce.
    """
    path, budget = _path if _path is not None else set(), _budget if _budget is not None else [256]
    if not isinstance(row, dict) or id(row) in path or _depth > 16 or budget[0] <= 0:
        raise ValueError("The calculation source graph is cyclic or exceeds its bound.")
    budget[0] -= 1
    value = row.get("val") if "val" in row else row.get("value")
    if (isinstance(value, bool) or not isinstance(value, (int, float, Decimal))
            or not (value.is_finite() if isinstance(value, Decimal) else math.isfinite(value))):
        raise ValueError("A calculation source value is missing or nonfinite.")
    source_unit = row.get("unit") or unit
    if unit and source_unit != unit:
        raise ValueError("Calculation source units do not match.")
    def iso(value):
        return value.isoformat() if hasattr(value, "isoformat") else str(value or "")
    snapshot = {"concept": row.get("concept"), "value": value,
                "start": iso(row.get("start_date") or row.get("start")),
                "end": iso(row.get("end_date") or row.get("end")),
                "form": row.get("form"), "filed": iso(row.get("filed")),
                "accession": row.get("accession"), "primary_doc": row.get("primary_doc"),
                "unit": source_unit, "derived": bool(row.get("derived"))}
    children = row.get("derivation_sources")
    if snapshot["derived"]:
        if not isinstance(children, list) or len(children) < 2:
            raise ValueError("A derived source is missing its calculation inputs.")
        path.add(id(row))
        try:
            snapshot["derived_from"] = row.get("derived_from") or "annual"
            if snapshot["derived_from"] not in ("annual", "year_to_date"):
                raise ValueError("The calculation source operation is unsupported.")
            snapshot["derivation_sources"] = [source_snapshot(child, source_unit, _path=path,
                _budget=budget, _depth=_depth + 1) for child in children]
        finally:
            path.remove(id(row))
        values = [Decimal(str(child["value"])) for child in snapshot["derivation_sources"]]
        expected = values[0] - sum(values[1:])
        actual = Decimal(str(value))
        if abs(expected - actual) > max(Decimal("0.000001"), abs(actual) * Decimal("0.000000001")):
            raise ValueError("A derived source cannot be recomputed from its inputs.")
    elif children:
        raise ValueError("A filed source cannot contain calculation inputs.")
    metadata = earnings.earnings_metadata(snapshot)
    if snapshot['derived'] and metadata.get('earnings_scope') in ('unknown', 'mixed'):
        raise ValueError('A derived earnings amount requires the same known attribution on every original input.')
    snapshot.update(metadata)
    return snapshot


def source_fingerprint(snapshot: dict) -> str:
    """Identity for an already validated snapshot, including its full derivation."""
    exact = format(Decimal(str(snapshot["value"])), "f")
    if "." in exact:
        exact = exact.rstrip("0").rstrip(".")
    identity = {key: snapshot.get(key) for key in
                ("concept", "unit", "start", "end", "form", "filed", "accession", "primary_doc", "derived", "derived_from")}
    identity["value"] = exact
    identity["inputs"] = [source_fingerprint(child) for child in snapshot.get("derivation_sources", [])]
    return hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def validate_filed_source_identity(snapshot: dict) -> None:
    """Validate a normalized live graph without imposing filings on demo rows."""
    end = date.fromisoformat(snapshot["end"])
    start = date.fromisoformat(snapshot["start"]) if snapshot["start"] else None
    if start and start > end:
        raise ValueError("A source period ends before it begins.")
    if any(not isinstance(snapshot.get(key), str) or not snapshot[key].strip() for key in ("concept", "unit")):
        raise ValueError("A filed source must identify its concept and unit.")
    if snapshot["derived"]:
        for child in snapshot["derivation_sources"]:
            validate_filed_source_identity(child)
        return
    if any(not isinstance(snapshot.get(key), str) or not snapshot[key].strip() for key in ("accession", "form")):
        raise ValueError("A filed source must identify its filing.")
    if snapshot.get("primary_doc") is not None and not isinstance(snapshot["primary_doc"], str):
        raise ValueError("A source document name is malformed.")
    if date.fromisoformat(snapshot["filed"]) < end:
        raise ValueError("A source filing predates its reporting period.")


def _q4_window(annual: dict, quarters: list[dict]) -> tuple[list[dict], Any] | None:
    """The three quarters inside the year, oldest first, and the fourth
    quarter's start; None unless they tile the year's first three quarters
    and leave a quarter-length remainder with compatible earnings."""
    if annual.get("start_date") is None:
        return None
    inside = [q for q in quarters
              if q.get("start_date") and annual["start_date"] <= q["start_date"]
              and q["end_date"] < annual["end_date"]]
    if len(inside) != 3:
        return None
    if earnings.is_earnings(annual) and not earnings.compatible_earnings([annual, *inside]):
        return None
    inside.sort(key=lambda row: row["end_date"])
    expected_start = annual["start_date"]
    low, high = _DURATION_DAYS["quarter"]
    for quarter in inside:
        if (quarter["start_date"] != expected_start
                or not low <= (quarter["end_date"] - quarter["start_date"]).days <= high):
            # Subtracting overlapping or gapped periods cannot yield Q4.
            return None
        expected_start = quarter["end_date"] + timedelta(days=1)
    if not low <= (annual["end_date"] - expected_start).days <= high:
        return None
    return inside, expected_start


def restated_after_quarters(annual: dict, inside: list[dict], original: dict | None) -> bool:
    """Whether the year is a restatement its quarters do not share.

    True when the annual row was filed after at least one of the quarter rows
    and its amount differs from ``original``, the issuer's first as-filed
    amount for that year (original_annual). Quarters restated in the same or
    a later filing than the year, and a year equal to its original amount,
    are compatible. Under the 2026-09-08 earnings attribution decision a
    derivation needs compatible inputs, so such a fourth quarter is withheld,
    not recovered."""
    if original is None:
        return False
    filed = annual.get("filed")
    if filed is None:
        return False
    if not any(quarter.get("filed") is not None and quarter["filed"] < filed for quarter in inside):
        return False
    return annual["val"] != original["val"]


def original_annual(annual: dict, rows: Iterable[dict]) -> dict | None:
    """The issuer's original as-filed row for the annual row's period: among
    ``rows``, the earliest-filed periodic-report row of the same concept and
    dates (accession breaks a tie). None when no periodic row reports it."""
    same = [row for row in rows
            if row.get("concept") == annual.get("concept")
            and row.get("start_date") == annual.get("start_date")
            and row["end_date"] == annual["end_date"]
            and is_periodic_form(row.get("form"))]
    if not same:
        return None
    return min(same, key=lambda row: (row.get("filed") or date.max, row.get("accession") or ""))


def q4_restatement_conflict(annual: dict, quarters: list[dict],
                            original: dict | None) -> tuple[list[dict], Any] | None:
    """The quarters and Q4 start of a fourth quarter that derive_q4 withholds
    because the year was restated after its quarters; None otherwise. The
    statement builder uses it to explain the empty cell."""
    window = _q4_window(annual, quarters)
    if window is None or not restated_after_quarters(annual, window[0], original):
        return None
    return window


def _filing_text(row: dict) -> str:
    """A row's filing as a note names it: accession, form and filing date."""
    filed = row.get("filed")
    filed = filed.isoformat() if hasattr(filed, "isoformat") else (filed or "an unstated date")
    return f"{row.get('accession') or 'an unrecorded source'} ({row.get('form') or 'unknown form'}, filed {filed})"


def restated_q4_note(line_label: str, period_label: str, annual: dict, original: dict,
                     inside: list[dict], unit: str = "USD") -> str:
    """Why a fourth quarter is withheld: the line, the quarter, the restated
    year and its original amount with their filings, and the quarters'
    filings."""
    def amount(row: dict) -> str:
        return f"{float(row['val']):,.0f} {unit}"
    quarters = [_filing_text(quarter) for quarter in inside]
    quarters = list(dict.fromkeys(quarters))
    joined = quarters[0] if len(quarters) == 1 else ", ".join(quarters[:-1]) + " and " + quarters[-1]
    return (f"{line_label} for {period_label} is withheld. It would be the year minus its first three quarters, "
            f"but the year, {amount(annual)} in {_filing_text(annual)}, restates the amount first filed for it, "
            f"{amount(original)} in {_filing_text(original)}, and was filed after quarters that come from {joined}. "
            f"Quarters filed before the restated year are not shown to share its restatement, so the difference "
            f"is not shown as a fourth quarter, and no calculation uses it.")


@dispatch("facts.derive_q4")
def derive_q4(annual: dict, quarters: list[dict], original: dict | None = None) -> dict | None:
    """FY total minus the three quarters inside it. None unless exactly three
    fit, and None when the year was restated after its quarters were filed
    (restated_after_quarters; ``original`` is the year's first as-filed row,
    and without it that test is not made)."""
    window = _q4_window(annual, quarters)
    if window is None:
        return None
    inside, expected_start = window
    if restated_after_quarters(annual, inside, original):
        return None
    value = annual["val"] - sum(q["val"] for q in inside)
    q4_start = expected_start
    source_rows = [annual, *inside]
    # A Q2/Q3 derived from YTD amounts remains a calculation node. Its original
    # filed leaves must survive when Q4 uses it as an intermediate input.
    try:
        sources = [source_snapshot(source, annual.get("unit") or "USD") for source in source_rows]
    except ValueError:
        return None
    return {"concept": annual["concept"], "val": value, "start_date": q4_start,
            "end_date": annual["end_date"], "frame": None,
            "form": annual.get("form"), "filed": annual.get("filed"),
            "accession": annual.get("accession"),
            "primary_doc": annual.get("primary_doc"),
            "derivation_sources": sources,
            "derived": True}


# ------------------------------------------------------------------ queries --

def _fetch(conn: psycopg.Connection, cik: int, concepts: list[str], unit: str,
           period: str, end_before: date | None, memo: dict | None = None) -> list[dict]:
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
                  and {candidate_form_sql("f")}
                order by f.end_date desc,
                         array_position(%s, f.concept),
                         (f.frame is not null) desc,
                         f.filed desc nulls last,
                         f.accession desc nulls last""", [*params, concepts])
        columns = [c.name for c in cursor.description]
        rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
    return keep_issuer_rows(conn, cik, rows, unit, memo)


def get_metric(conn: psycopg.Connection, cik: int, metric: str,
               period: str = "quarter", n: int = 1,
               end_before: date | None = None, *, earnings_scope: str | None = None,
               notes: list[str] | None = None) -> list[dict]:
    """Up to n most recent canonical values for one metric, newest first.

    A fourth quarter withheld because its year was restated after its
    quarters (derive_q4) is not returned; when ``notes`` is a list, a note
    for each such quarter inside the returned span is appended to it."""
    concepts = METRICS[metric]
    if earnings_scope is not None:
        if metric != 'net_income' or earnings_scope not in earnings.KNOWN:
            return []
        concepts = [name for name in concepts if earnings.SCOPES.get(name) == earnings_scope]
    unit = default_unit(metric)
    effective_period = "instant" if metric in INSTANT_METRICS else period

    memo: dict = {}
    rows = pick_canonical(
        _fetch(conn, cik, concepts, unit, effective_period, end_before, memo=memo), concepts)

    # Quarter subtraction applies to additive dollar totals. Annual EPS and
    # weighted-average shares cannot be subtracted into a valid Q4 figure;
    # preserve their directly reported quarters and leave gaps unavailable.
    withheld: list[tuple[date, str]] = []
    if effective_period == "quarter" and metric not in INSTANT_METRICS and unit == "USD":
        annual_rows = _fetch(conn, cik, concepts, unit, "annual", end_before, memo=memo)
        annuals = pick_canonical(annual_rows, concepts)
        known_ends = {r["end_date"] for r in rows}
        for annual in annuals:
            original = original_annual(annual, annual_rows)
            q4 = derive_q4(annual, rows, original)
            if q4 is None and annual["end_date"] not in known_ends:
                conflict = q4_restatement_conflict(annual, rows, original)
                if conflict is not None:
                    withheld.append((annual["end_date"], restated_q4_note(
                        metric.replace("_", " ").capitalize(),
                        f"the quarter ended {annual['end_date'].isoformat()}",
                        annual, original, conflict[0], unit)))
            if q4 and q4["end_date"] not in known_ends:
                rows.append(q4)
        rows.sort(key=lambda r: r["end_date"], reverse=True)
    if notes is not None and withheld:
        shown = rows[:n]
        oldest = shown[-1]["end_date"] if len(shown) == n else date.min
        notes.extend(note for end, note in sorted(withheld, reverse=True) if end >= oldest)

    for row in rows:
        row.setdefault("derived", False)
        row["metric"] = metric
        row["unit"] = unit
    return rows[:n]


def get_metric_for_frame(conn: psycopg.Connection, metric: str, frame: str,
                         ciks: list[int]) -> dict[int, dict]:
    """One metric for several companies on the same calendar frame (comparisons)."""
    concepts = METRICS[metric]
    admitted = issuer_restatement_ids(conn, ciks)
    with conn.cursor() as cursor:
        cursor.execute(
            f"""select distinct on (f.cik)
                      f.cik, f.concept, f.val, f.start_date, f.end_date,
                      f.form, f.filed, f.accession, fi.primary_doc, f.unit
               from facts f
               left join filings fi on fi.accession = f.accession
               where f.taxonomy = 'us-gaap' and f.concept = any(%s)
                 and f.unit = %s and f.frame = %s and f.cik = any(%s)
                 and {periodic_form_sql("f", admitted)}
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
    admitted = issuer_restatement_ids(conn, ciks)
    with conn.cursor() as cursor:
        cursor.execute(
            f"""select f.frame
                from facts f
                where f.taxonomy = 'us-gaap' and f.concept = any(%s)
                  and f.unit = %s and f.cik = any(%s) and f.frame is not null
                  and {periodic_form_sql("f", admitted)}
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
    notes: list[str] = []
    facts = get_metric(conn, cik, metric, period=period, n=n, notes=notes)
    if not facts:
        return {"company": name, "results": [],
                "note": "No tagged fact for this metric and period yet.",
                **({"withheld": notes} if notes else {})}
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
        for f in facts], **({"withheld": notes} if notes else {})}
