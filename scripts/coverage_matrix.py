#!/usr/bin/env python3
"""Read-only coverage matrix over the declared universe (phase 4, C1-C3).

For every company in the local corpus ``companies`` table (plus the 20
benchmark issuers of ``eval/benchmark_tasks_v1.jsonl``), every period in its
window (the 8 latest fiscal quarters and 3 latest fiscal years expected to have
been filed by the corpus cutoff, plus later periods due or accepted after it)
and every source, one cell classed as supported, unsupported, unavailable,
stale, conflicting or unassessed, with the rule that put it there.

Usage (from the repository root):

    python scripts/coverage_matrix.py --today 2026-10-15 --out-dir docs/coverage
    python scripts/coverage_matrix.py --today 2026-10-15 --tickers AAPL,DTE --out-dir /tmp/cm

Inputs, all read-only:

* the local corpus copy (DATABASE_URL from the main checkout's .env, which must
  point at a loopback host; the session runs with
  ``default_transaction_read_only = on``);
* the SEC submissions JSON files already in the EDGAR cache (read by path; this
  script never fetches and never creates lock files);
* the statement and analysis code path the golden and shadow scripts use
  (``scripts/capture_calc_golden.py`` ``corpus_tables``, then
  ``fa.analytics.analyze``) and ``fa.fiscal_identity.explain_identities``.

Outputs (deterministic for the same database, cache and code):
``COVERAGE-MATRIX-<today>.json`` (gzip-compressed when larger than 8 MB),
``COVERAGE-MATRIX-<today>.md`` and ``UNIVERSE-<today>.md``.

The classification rules are pure functions in this module and are unit-tested
in tests/test_coverage_matrix.py; the rule table is written into the JSON.
"""
from __future__ import annotations

import argparse
import calendar as calendar_module
from collections import Counter, defaultdict
import copy
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCHEMA = "fa-coverage-matrix-v1"
GENERATED_BY = "scripts/coverage_matrix.py"
BENCHMARK_TASKS = "eval/benchmark_tasks_v1.jsonl"
EDGAR_CACHE = Path("/Users/zazu/Desktop/Projects/Stock Filing app/.cache/edgar")
SEC_DATA = "https://data.sec.gov"
JSON_LIMIT_BYTES = 8_000_000

CLASSES = ("supported", "unsupported", "unavailable", "stale", "conflicting", "unassessed")
PERIOD_SOURCES = ("periodic_filing", "primary_document", "earnings_release_8k",
                  "xbrl_income", "xbrl_balance", "xbrl_cash_flow", "derived_facts",
                  "fiscal_identity")
STATEMENT_SOURCES = {"xbrl_income": "income", "xbrl_balance": "balance",
                     "xbrl_cash_flow": "cash_flow"}
COMPANY_SOURCES = ("earnings_call_transcript", "consensus_estimates", "operating_metrics")

QUARTERS_IN_WINDOW = 8
YEARS_IN_WINDOW = 3
# Longest standard SEC deadlines (non-accelerated filers): a report not listed
# by the cutoff counts as expected only when even this deadline had passed.
LONG_DEADLINE_DAYS = {"quarter": 45, "annual": 90}
# Shortest standard deadlines (large accelerated filers): a later period counts
# as due by `today` once this deadline has passed.
SHORT_DEADLINE_DAYS = {"quarter": 40, "annual": 60}
# Consecutive quarter ends are 84-112 days apart (13/14-week and 16-week
# quarters included); a wider gap means a quarter was not reported.
MAX_QUARTER_GAP_DAYS = 130
PROJECTION_STEP_DAYS = 91
YEAR_END_TOLERANCE_DAYS = 20
# A projected (unreported) end snaps to an XBRL column this close to it.
SNAP_DAYS = 10
# An 8-K Item 2.02 belongs to the latest period end before its filing date.
RELEASE_MAX_DAYS = 100
# Calendar history kept before the cutoff (3 fiscal years plus slack).
CALENDAR_DAYS = 5 * 366

PERIODIC_FORMS = {"10-K": "annual", "10-KT": "annual", "10-Q": "quarter", "10-QT": "quarter"}
AMENDMENT_FORMS = {"10-K/A", "10-KT/A", "10-Q/A", "10-QT/A"}
RELEASE_FORMS = {"8-K", "8-K/A"}

# Every rule this script can emit: (class, rule) -> meaning. Written into the JSON.
RULES: dict[tuple[str, str], str] = {
    ("supported", "listed_and_registered"):
        "SEC lists the period's original 10-Q/10-K (accepted by the corpus cutoff) and the corpus "
        "`filings` table holds that accession with the same report date.",
    ("supported", "indexed"):
        "The registered filing's primary document has a `documents` row with chunks "
        "(filing status `ingested`).",
    ("supported", "release_indexed"):
        "At least one SEC-listed 8-K with Item 2.02 assigned to the period is registered, ingested "
        "and has an EX-99 document with chunks.",
    ("supported", "column_built"):
        "The statement built by fa/statements.py has a column with this exact end and kind, and no "
        "restatement or unit flag touches it.",
    ("supported", "derived_at_period"):
        "fa/analytics.py analyze (review off) returns at least one derived fact whose period key is "
        "this period.",
    ("supported", "proven"):
        "fa/fiscal_identity.py proves the fiscal name from the period's own filing.",
    ("unsupported", "by_decision"):
        "The product does not carry this source by decision (DECISIONS-v1.2 section 1: no "
        "earnings-call transcripts or call Q&A).",
    ("unsupported", "catalog_gap"):
        "The statement has no columns at all: its spine line has no quarterly or annual row under a "
        "concept and duration the line-item catalog recognises, although the filer reports the "
        "statement (a product limit, not a missing source).",
    ("unavailable", "not_filed"):
        "SEC lists no such filing for the period by the cutoff (periodic report, Item 2.02 8-K, or "
        "the own-period filing a fiscal name needs). `before_first_report` marks periods before "
        "the CIK's first periodic report.",
    ("unavailable", "missing_in_corpus"):
        "SEC lists the source by the cutoff but the corpus lacks it: not registered, ingestion "
        "failed, 8-K skipped without an EX-99 exhibit, no stored fact from the report although later "
        "periodic facts exist, or no fact at the report date.",
    ("unavailable", "no_xbrl_value"):
        "The statement has columns around this period but none for it: the spine line has no "
        "value the catalog accepts for this period (or the axis has no inputs for derived facts).",
    ("unavailable", "pending_gate"):
        "Needs an external provider whose access is a pending approval (PENDING-APPROVALS G3).",
    ("stale", "corpus_cutoff"):
        "The period's filing was accepted after the corpus cutoff, or is due (shortest standard "
        "deadline) by `today` but was not filed by the cutoff, so the frozen corpus cannot hold it.",
    ("stale", "company_facts_cutoff"):
        "The period's report has no stored fact and the company's latest stored 10-K/10-Q fact was "
        "filed before that report: the companyfacts snapshot predates it.",
    ("stale", "statement_truncated"):
        "The statement's latest column ends before this period although the period's report is "
        "in the corpus window: the spine stops early (e.g. a filer changed its revenue concept).",
    ("conflicting", "restatement"):
        "A statement restatement flag: later filings carry a materially different value for a "
        "line in this column (the newest filed value is shown).",
    ("conflicting", "unit_change"):
        "A line in this column also has rows in another unit for this period end.",
    ("conflicting", "identity_invalid"):
        "The own-period filing's fiscal focus fails a check (fiscal_identity explain rule "
        "`invalid`); the name is withheld.",
    ("conflicting", "identity_ambiguous"):
        "Own-period filings disagree on the fiscal name (explain rule `ambiguous`).",
    ("conflicting", "identity_repeated_name"):
        "The same fiscal name is proven for two different ends (explain rule `repeated_name`).",
    ("conflicting", "identity_out_of_sequence"):
        "The fiscal name contradicts the company's other proven names: withheld by fiscal_identity "
        "(explain rule `out_of_sequence`), or, for a name still proven, flagged by this matrix's "
        "calendar-quarter heuristic (identity_sequence_breaks): e.g. a year end named three fiscal years ahead.",
    ("conflicting", "identity_kind_mismatch"):
        "The annual period's end is proven only as a quarter (its own filing is a 10-Q).",
    ("conflicting", "report_date_mismatch"):
        "The corpus `filings` row and the SEC listing give different report dates for the accession.",
    ("conflicting", "period_end_mismatch"):
        "No column ends on the SEC report date but one ends within 7 days of it: the XBRL period "
        "end and the filing's report date disagree.",
    ("unassessed", "analysis_error"):
        "The statement or analysis code path raised for this company; nothing was assessed.",
    ("unassessed", "identity_row_cap"):
        "More identity rows than MAX_IDENTITY_ROWS: every name is withheld unexamined.",
    ("unassessed", "no_rule"):
        "This matrix implements no coverage rule for the source yet.",
}


def cell(cls: str, rule: str, **detail) -> dict:
    """One classified cell. Unknown (class, rule) pairs are a programming error."""
    if (cls, rule) not in RULES:
        raise ValueError(f"unknown rule {cls}.{rule}")
    out = {"class": cls, "rule": rule}
    detail = {key: value for key, value in detail.items() if value not in (None, [], {}, "")}
    if detail:
        out["detail"] = detail
    return out


# ------------------------------------------------------------ SEC listings --

def _iso_date(value) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str) and value:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def parse_acceptance(value) -> datetime | None:
    """An SEC acceptanceDateTime as an aware UTC datetime (fa.edgar_client rule)."""
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else None
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else None


def submission_rows(submissions: dict) -> list[dict]:
    """Every filing in a (page-merged) submissions document, oldest first."""
    recent = submissions.get("filings", {}).get("recent", {})
    count = len(recent.get("accessionNumber", []))
    rows = []
    for index in range(count):
        def get(key, default=""):
            values = recent.get(key) or []
            return values[index] if index < len(values) else default
        rows.append({"accession": get("accessionNumber"), "form": get("form"),
                     "filing_date": _iso_date(get("filingDate")),
                     "report_date": _iso_date(get("reportDate")),
                     "acceptance": parse_acceptance(get("acceptanceDateTime")),
                     "items": [item.strip() for item in str(get("items") or "").split(",") if item.strip()],
                     "primary_doc": get("primaryDocument")})
    return sorted(rows, key=lambda row: (row["filing_date"] or date.min, row["accession"]))


def periodic_reports(rows: list[dict]) -> list[dict]:
    """Original and amended 10-K/10-Q (and transition) reports with a report date."""
    return [row for row in rows if (row["form"] in PERIODIC_FORMS or row["form"] in AMENDMENT_FORMS)
            and row["report_date"] is not None]


def earnings_releases(rows: list[dict]) -> list[dict]:
    """8-K and 8-K/A filings that list Item 2.02 (results of operations)."""
    return [row for row in rows if row["form"] in RELEASE_FORMS and "2.02" in row["items"]]


# ---------------------------------------------------------------- calendar --

def _anniversary(year: int, mmdd: str) -> date | None:
    try:
        month, day = int(mmdd[:2]), int(mmdd[2:4])
        return date(year, month, min(day, 28) if month == 2 else day)
    except (TypeError, ValueError):
        return None


def near_year_end(end: date, fiscal_year_end: str | None) -> bool:
    """Whether an end falls within YEAR_END_TOLERANCE_DAYS of the MMDD anniversary."""
    if not fiscal_year_end or len(fiscal_year_end) != 4:
        return False
    for year in (end.year - 1, end.year, end.year + 1):
        anniversary = _anniversary(year, fiscal_year_end)
        if anniversary and abs((end - anniversary).days) <= YEAR_END_TOLERANCE_DAYS:
            return True
    return False


def period_calendar(reports: list[dict], fiscal_year_end: str | None, *, since: date,
                    until: date) -> list[dict]:
    """Every quarter end the issuer reported or should have reported, oldest first.

    Observed ends are the report dates of SEC-listed original 10-Q (quarter)
    and 10-K (fiscal year end) filings; the earliest accepted original is the
    period's report, other originals and amendments are listed beside it.
    Projected ends fill every gap wider than MAX_QUARTER_GAP_DAYS between
    observed ends, follow the newest observed end up to `until`, and precede
    the earliest observed end back to `since` (marked before_first_report),
    one fiscal quarter apart (shift_quarters). A projected end is a fiscal year end when it
    falls near the MMDD fiscal-year-end anniversary.
    """
    by_end: dict[date, dict] = {}
    for row in sorted(reports, key=lambda r: (r["acceptance"] or datetime.max.replace(tzinfo=timezone.utc),
                                              r["accession"])):
        end = row["report_date"]
        entry = by_end.setdefault(end, {"end": end, "originals": [], "amendments": []})
        (entry["originals"] if row["form"] in PERIODIC_FORMS else entry["amendments"]).append(row)
    observed = []
    for end in sorted(by_end):
        entry = by_end[end]
        if not entry["originals"]:
            continue
        report = entry["originals"][0]
        observed.append({"end": end, "year_end": PERIODIC_FORMS[report["form"]] == "annual",
                         "observed": True, "report": report,
                         "other_originals": entry["originals"][1:], "amendments": entry["amendments"]})

    def projected(end: date, **flags) -> dict:
        return {"end": end, "year_end": near_year_end(end, fiscal_year_end), "observed": False,
                "report": None, "other_originals": [], "amendments": [], **flags}

    calendar: list[dict] = []
    if not observed:
        index = 0
        while (end := shift_quarters(until, -index)) >= since:
            calendar.append(projected(end, before_first_report=True))
            index += 1
        return sorted(calendar, key=lambda entry: entry["end"])
    index = 1
    while (end := shift_quarters(observed[0]["end"], -index)) >= since:
        calendar.append(projected(end, before_first_report=True))
        index += 1
    for previous, current in zip(observed, observed[1:] + [None]):
        calendar.append(previous)
        if current is None:
            last = until
        elif (current["end"] - previous["end"]).days > MAX_QUARTER_GAP_DAYS:
            last = current["end"] - timedelta(days=60)
        else:
            continue
        index = 1
        while (end := shift_quarters(previous["end"], index)) <= last:
            calendar.append(projected(end))
            index += 1
    return sorted((entry for entry in calendar if entry["end"] >= since),
                  key=lambda entry: entry["end"])


def shift_quarters(end: date, quarters: int) -> date:
    """An end `quarters` fiscal quarters away: month ends step by three
    calendar months (keeping month ends), other ends by PROJECTION_STEP_DAYS."""
    if (end + timedelta(days=1)).day != 1:
        return end + timedelta(days=PROJECTION_STEP_DAYS * quarters)
    year, month = divmod(end.year * 12 + end.month - 1 + 3 * quarters, 12)
    month += 1
    return date(year, month, calendar_module.monthrange(year, month)[1])


def _kind(entry: dict) -> str:
    return "annual" if entry["year_end"] else "quarter"


def accepted_after(entry: dict, cutoff: datetime) -> bool:
    report = entry.get("report")
    return bool(report and report["acceptance"] and report["acceptance"] > cutoff)


def expected_by_cutoff(entry: dict, cutoff: datetime, cutoff_date: date) -> bool:
    """Accepted by the cutoff, or overdue under the longest standard deadline."""
    report = entry.get("report")
    if report and report["acceptance"] and report["acceptance"] <= cutoff:
        return True
    return entry["end"] + timedelta(days=LONG_DEADLINE_DAYS[_kind(entry)]) <= cutoff_date


def due_after_cutoff(entry: dict, cutoff: datetime, today: date) -> bool:
    """Accepted after the cutoff, or (unlisted) due by `today` under the shortest deadline."""
    if accepted_after(entry, cutoff):
        return True
    return entry.get("report") is None and (
        entry["end"] + timedelta(days=SHORT_DEADLINE_DAYS[_kind(entry)]) <= today)


def select_window(calendar: list[dict], cutoff: datetime, cutoff_date: date, today: date,
                  quarters: int = QUARTERS_IN_WINDOW, years: int = YEARS_IN_WINDOW) -> list[dict]:
    """The matrix periods: the `quarters` latest quarter ends and the `years`
    latest fiscal year ends expected by the cutoff, then every later end due or
    accepted after it (post_cutoff). Each is a period dict, oldest first per kind."""
    expected = [entry for entry in calendar if expected_by_cutoff(entry, cutoff, cutoff_date)]
    window_quarters = expected[-quarters:]
    window_years = [entry for entry in expected if entry["year_end"]][-years:]
    newest = max((entry["end"] for entry in window_quarters), default=date.min)
    later = [entry for entry in calendar if entry["end"] > newest
             and due_after_cutoff(entry, cutoff, today)]
    periods = []
    for entry in window_quarters:
        periods.append(_period(entry, "quarter", cutoff, post_cutoff=False))
    for entry in window_years:
        periods.append(_period(entry, "annual", cutoff, post_cutoff=False))
    for entry in later:
        periods.append(_period(entry, "quarter", cutoff, post_cutoff=True))
        if entry["year_end"]:
            periods.append(_period(entry, "annual", cutoff, post_cutoff=True))
    return periods


def _period(entry: dict, kind: str, cutoff: datetime, *, post_cutoff: bool) -> dict:
    return {"kind": kind, "end": entry["end"], "observed": entry["observed"],
            "fiscal_year_end": entry["year_end"], "report": entry["report"],
            "other_originals": entry["other_originals"], "amendments": entry["amendments"],
            "before_first_report": bool(entry.get("before_first_report")),
            "accepted_after_cutoff": accepted_after(entry, cutoff), "post_cutoff": post_cutoff}


def period_key(period: dict) -> str:
    return f"{'Q' if period['kind'] == 'quarter' else 'FY'}:{period['end'].isoformat()}"


def snap_projected(period: dict, column_ends: list[date]) -> dict:
    """A projected end takes the nearest XBRL column end within SNAP_DAYS."""
    if period["observed"] or not column_ends:
        return period
    nearest = min(column_ends, key=lambda end: (abs((end - period["end"]).days), end))
    if abs((nearest - period["end"]).days) <= SNAP_DAYS:
        return {**period, "end": nearest, "end_source": "xbrl_column"}
    return period


def assign_releases(releases: list[dict], ends: list[date]) -> dict[date, list[dict]]:
    """Each Item 2.02 8-K goes to the latest period end before its filing date
    (report date when the filing date is missing), when that end is at most
    RELEASE_MAX_DAYS earlier; others stay unassigned. The filing date, not the
    8-K's report date, decides: some filers give the period end as the 8-K
    report date."""
    assigned: dict[date, list[dict]] = defaultdict(list)
    ordered = sorted(set(ends))
    for release in releases:
        event = release["filing_date"] or release["report_date"]
        if event is None:
            continue
        prior = [end for end in ordered if end < event]
        if prior and (event - prior[-1]).days <= RELEASE_MAX_DAYS:
            assigned[prior[-1]].append(release)
    return assigned


# ------------------------------------------------------------ cell rules --

def classify_periodic_filing(period: dict, corpus_filing: dict | None) -> dict:
    report = period["report"]
    if report is None:
        if period["post_cutoff"]:
            return cell("stale", "corpus_cutoff", why="due_after_cutoff_not_listed")
        return cell("unavailable", "not_filed", why="no_original_report_listed",
                    before_first_report=period["before_first_report"] or None)
    detail = {"accession": report["accession"], "form": report["form"],
              "filed": report["filing_date"].isoformat() if report["filing_date"] else None,
              "amendments": [row["accession"] for row in period["amendments"]]}
    if period["accepted_after_cutoff"]:
        return cell("stale", "corpus_cutoff", why="accepted_after_cutoff", **detail)
    if corpus_filing is None:
        return cell("unavailable", "missing_in_corpus", why="listed_not_registered", **detail)
    if corpus_filing.get("report_date") != period["end"]:
        corpus_report = corpus_filing.get("report_date")
        return cell("conflicting", "report_date_mismatch", **detail,
                    corpus_report_date=corpus_report.isoformat() if corpus_report else None)
    return cell("supported", "listed_and_registered", **detail)


def classify_primary_document(filing_cell: dict, corpus_filing: dict | None,
                              indexed: dict | None) -> dict:
    """The periodic filing's primary document, given the filing cell's class."""
    if filing_cell["class"] not in ("supported", "conflicting"):
        return {**filing_cell, "detail": {**filing_cell.get("detail", {}), "inherited_from": "periodic_filing"}}
    accession = corpus_filing["accession"]
    status = corpus_filing.get("status")
    if status == "ingested" and indexed and indexed.get("primary_chunks", 0) > 0:
        return cell("supported", "indexed", accession=accession, chunks=indexed["primary_chunks"])
    if status == "failed":
        return cell("unavailable", "missing_in_corpus", accession=accession,
                    why=f"ingestion_failed:{corpus_filing.get('error_code') or 'unknown'}")
    if status == "ingested":
        return cell("unavailable", "missing_in_corpus", accession=accession, why="ingested_without_chunks")
    return cell("unavailable", "missing_in_corpus", accession=accession, why=f"status:{status}")


def classify_earnings_release(period: dict, releases: list[dict], corpus_by_accession: dict,
                              indexed_by_accession: dict, cutoff: datetime) -> dict:
    if not releases:
        if period["post_cutoff"]:
            return cell("stale", "corpus_cutoff", why="period_after_cutoff")
        if period["report"] is None:
            return cell("unavailable", "not_filed", why="period_not_reported",
                        before_first_report=period["before_first_report"] or None)
        return cell("unavailable", "not_filed", why="no_item_2_02_8k_listed")
    before = [release for release in releases
              if release["acceptance"] is None or release["acceptance"] <= cutoff]
    accessions = [release["accession"] for release in releases]
    if not before:
        return cell("stale", "corpus_cutoff", why="accepted_after_cutoff", accessions=accessions)
    outcomes = []
    for release in before:
        row = corpus_by_accession.get(release["accession"])
        indexed = indexed_by_accession.get(release["accession"]) or {}
        if row is None:
            outcomes.append("listed_not_registered")
        elif row.get("status") == "ingested" and indexed.get("ex99_chunks", 0) > 0:
            return cell("supported", "release_indexed", accession=release["accession"],
                        accessions=accessions if len(accessions) > 1 else None)
        elif row.get("status") == "skipped":
            outcomes.append(f"skipped:{row.get('error_code') or 'unknown'}")
        elif row.get("status") == "failed":
            outcomes.append(f"ingestion_failed:{row.get('error_code') or 'unknown'}")
        else:
            outcomes.append(f"status:{row.get('status')}")
    return cell("unavailable", "missing_in_corpus", why=sorted(set(outcomes))[0] if len(set(outcomes)) == 1
                else ";".join(sorted(set(outcomes))), accessions=accessions)


@dataclass
class StatementContext:
    """Company-level facts a statement cell rule needs beside the table.

    `facts_max_filed` is the latest filed date of a stored fact from a
    10-K/10-Q (or amendment); `fact_accessions` are the periodic accessions
    with at least one stored fact. Facts from other forms (424B2 fee exhibits,
    8-Ks) do not count: they say nothing about the periodic reports."""
    facts_max_filed: date | None
    fact_accessions: frozenset = frozenset()
    identity_cell: dict | None = None
    unit_conflict_ends: dict = field(default_factory=dict)   # statement -> {line: set(end iso)}
    analysis_error: str | None = None


def _column(table: dict | None, key: str) -> dict | None:
    if not table:
        return None
    return next((period for period in table.get("periods", []) if period["key"] == key), None)


def _absent_reason(period: dict, context: StatementContext) -> dict | None:
    """The shared reasons a corpus-derived source is absent for a period."""
    if period["post_cutoff"] or period["accepted_after_cutoff"]:
        return cell("stale", "corpus_cutoff",
                    why="accepted_after_cutoff" if period["accepted_after_cutoff"] else "due_after_cutoff")
    if period["report"] is None:
        return cell("unavailable", "not_filed", why="no_original_report_listed",
                    before_first_report=period["before_first_report"] or None)
    report = period["report"]
    if report["accession"] in context.fact_accessions:
        return None
    filed = report["filing_date"]
    if context.facts_max_filed is None or (filed and context.facts_max_filed < filed):
        return cell("stale", "company_facts_cutoff",
                    periodic_facts_max_filed=context.facts_max_filed.isoformat() if context.facts_max_filed else None,
                    report_filed=filed.isoformat() if filed else None)
    return cell("unavailable", "missing_in_corpus", why="report_has_no_stored_facts",
                accession=report["accession"])


def classify_statement(period: dict, statement: str, table: dict | None,
                       context: StatementContext) -> dict:
    if context.analysis_error:
        return cell("unassessed", "analysis_error", error=context.analysis_error)
    key = period_key(period)
    column = _column(table, key)
    if column is not None:
        flags = (table or {}).get("flags", {})
        restated = sorted({flag["line"] for flag in flags.get("restatements", [])
                           if flag.get("period") == key})
        if restated:
            return cell("conflicting", "restatement", label=column["label"], lines=restated)
        units = sorted(line for line, ends in context.unit_conflict_ends.get(statement, {}).items()
                       if period["end"].isoformat() in ends)
        if units:
            return cell("conflicting", "unit_change", label=column["label"], lines=units)
        return cell("supported", "column_built", label=column["label"])
    same_kind = [date.fromisoformat(p["end"]) for p in (table or {}).get("periods", [])
                 if p["kind"] == period["kind"]]
    near = [end for end in same_kind if 0 < abs((end - period["end"]).days) <= 7]
    if near and period["report"] is not None:
        return cell("conflicting", "period_end_mismatch", column_end=min(near).isoformat())
    absent = _absent_reason(period, context)
    if absent is not None:
        return absent
    periods = (table or {}).get("periods", [])
    if not periods:
        flags = (table or {}).get("flags", {})
        return cell("unsupported", "catalog_gap", why="statement_has_no_columns",
                    filed_after_columns=flags.get("filed_after_columns"))
    if (statement == "balance" and period["kind"] == "annual"
            and _column(table, f"Q:{period['end'].isoformat()}") is not None
            and context.identity_cell is not None and context.identity_cell["class"] != "supported"):
        identity = context.identity_cell
        return {**identity, "detail": {**identity.get("detail", {}),
                                       "why_here": "annual_instant_needs_proven_annual_identity"}}
    latest = max(date.fromisoformat(p["end"]) for p in periods)
    if latest < period["end"]:
        return cell("stale", "statement_truncated", latest_column=latest.isoformat())
    earliest = min(date.fromisoformat(p["end"]) for p in periods)
    return cell("unavailable", "no_xbrl_value", earliest_column=earliest.isoformat(),
                latest_column=latest.isoformat())


def classify_derived(period: dict, count: int, axis: str | None, axis_cell: dict | None,
                     identity_cell: dict, column_label: str | None, analysis_error: str | None) -> dict:
    if analysis_error:
        return cell("unassessed", "analysis_error", error=analysis_error)
    if count > 0:
        return cell("supported", "derived_at_period", count=count, axis=axis)
    if axis_cell is None or axis_cell["class"] not in ("supported", "conflicting"):
        base = axis_cell or cell("unavailable", "no_xbrl_value", why="no_axis_statement")
        return {**base, "detail": {**base.get("detail", {}), "inherited_from": f"xbrl_{axis}" if axis else None}}
    if column_label is None or not _fiscal_label(column_label):
        return {**identity_cell, "detail": {**identity_cell.get("detail", {}),
                                            "why_here": "label_not_proven", "label": column_label}}
    return cell("unavailable", "no_xbrl_value", why="no_computable_inputs", label=column_label, axis=axis)


def _fiscal_label(label: str) -> bool:
    import re
    return bool(re.fullmatch(r"Q[1-4] \d{4}|FY\d{4}", label or ""))


def classify_identity(period: dict, explanation: dict, corpus_filing: dict | None,
                      context: StatementContext, sequence_breaks: dict | None = None) -> dict:
    end = period["end"].isoformat()
    entry = explanation.get("ends", {}).get(end)
    if entry is not None and entry["status"] == "proven":
        identity = entry["identity"]
        if period["kind"] == "annual" and identity["period_kind"] != "annual":
            return cell("conflicting", "identity_kind_mismatch", identity_kind=identity["period_kind"])
        if sequence_breaks and end in sequence_breaks:
            return cell("conflicting", "identity_out_of_sequence", **sequence_breaks[end])
        name = (f"FY{identity['fiscal_year']}" if period["kind"] == "annual"
                else f"Q{identity['fiscal_quarter']} {identity['fiscal_year']}")
        return cell("supported", "proven", label=name, accessions=identity["accessions"])
    if entry is not None:
        rule = entry["rule"]
        if rule == "row_cap":
            return cell("unassessed", "identity_row_cap")
        detail = {key: value for key, value in entry.items() if key not in ("status", "rule")}
        return cell("conflicting", f"identity_{rule}", **detail)
    absent = _absent_reason(period, context)
    if absent is not None:
        return absent
    if corpus_filing is None:
        return cell("unavailable", "missing_in_corpus", why="own_period_filing_not_registered")
    return cell("unavailable", "missing_in_corpus", why="no_fact_at_report_date",
                accession=corpus_filing["accession"])


SEQUENCE_SHIFT_DAYS = 14


def _quarter_offset(end: str, identity: dict) -> int:
    """Fiscal quarter index of the name minus the calendar quarter index of the
    end (moved back SEQUENCE_SHIFT_DAYS so 52/53-week ends early in a month
    count with the previous month). Constant across a company's names unless
    its fiscal calendar changes or a name is wrong."""
    shifted = date.fromisoformat(end) - timedelta(days=SEQUENCE_SHIFT_DAYS)
    quarter = 4 if identity["period_kind"] == "annual" else identity["fiscal_quarter"]
    return (identity["fiscal_year"] * 4 + quarter - 1) - (shifted.year * 4 + (shifted.month - 1) // 3)


def identity_sequence_breaks(identities: dict[str, dict]) -> dict[str, dict]:
    """Proven names whose offset differs from the company's most common offset
    (ties: the smaller offset). Diagnostic only; it does not change a label."""
    offsets = {end: _quarter_offset(end, identity) for end, identity in identities.items()}
    if not offsets:
        return {}
    counts = Counter(offsets.values())
    modal = min(counts, key=lambda offset: (-counts[offset], offset))
    out = {}
    for end, offset in sorted(offsets.items()):
        if offset != modal:
            identity = identities[end]
            name = (f"FY{identity['fiscal_year']}" if identity["period_kind"] == "annual"
                    else f"Q{identity['fiscal_quarter']} {identity['fiscal_year']}")
            out[end] = {"name": name, "offset_quarters": offset, "company_offset_quarters": modal,
                        "accessions": identity["accessions"]}
    return out


def company_source_cells() -> dict[str, dict]:
    return {
        "earnings_call_transcript": cell("unsupported", "by_decision",
                                         ref="docs/DECISIONS-v1.2.md section 1"),
        "consensus_estimates": cell("unavailable", "pending_gate",
                                    ref="docs/handoffs/PENDING-APPROVALS.md G3"),
        "operating_metrics": cell("unassessed", "no_rule",
                                  why="operating disclosures are not measured by this matrix"),
    }


# ------------------------------------------------------------- collection --

def cached_submissions(cik: int, cache: Path = EDGAR_CACHE) -> tuple[dict | None, dict]:
    """The page-merged submissions document from the EDGAR cache, by path only."""
    def read(url: str) -> tuple[dict | None, dict]:
        path = cache / hashlib.sha256(url.encode()).hexdigest()
        meta_path = path.with_name(f"{path.name}.meta.json")
        if not path.is_file():
            return None, {}
        meta = json.loads(meta_path.read_text()) if meta_path.is_file() else {}
        return json.loads(path.read_bytes()), meta
    base, meta = read(f"{SEC_DATA}/submissions/CIK{int(cik):010d}.json")
    if base is None:
        return None, {"status": "not_cached"}
    recent = base["filings"]["recent"]
    pages = []
    for extra in base["filings"].get("files", []):
        page, page_meta = read(f"{SEC_DATA}/submissions/{extra['name']}")
        pages.append({"name": extra["name"], "cached": page is not None,
                      "fetched_at": page_meta.get("fetched_at")})
        if page is None:
            continue
        for key, values in page.items():
            if isinstance(values, list) and key in recent:
                recent[key].extend(values)
    return base, {"status": "cached", "fetched_at": meta.get("fetched_at"), "pages": pages}


def corpus_cutoffs(conn) -> dict:
    max_acceptance, max_filing_date, filings = conn.execute(
        "select max(acceptance_datetime), max(filing_date), count(*) from filings").fetchone()
    max_fact_filed, fact_count = conn.execute("select max(filed), count(*) from facts").fetchone()
    return {"acceptance": max_acceptance.astimezone(timezone.utc), "filing_date": max_filing_date,
            "fact_filed": max_fact_filed, "filings": filings, "facts": fact_count}


def company_rows(conn) -> list[dict]:
    rows = conn.execute("""select cik, ticker, name, fiscal_year_end, added_at
                           from companies order by ticker""").fetchall()
    return [{"cik": int(cik), "ticker": ticker, "name": name, "fiscal_year_end": fye,
             "added_at": added.astimezone(timezone.utc).isoformat() if added else None}
            for cik, ticker, name, fye, added in rows]


def periodic_fact_accessions(conn) -> dict[int, dict[str, date]]:
    """cik -> {accession: max filed} for stored facts from 10-K/10-Q filings and amendments."""
    out: dict[int, dict[str, date]] = defaultdict(dict)
    for cik, accession, filed in conn.execute(
            """select cik, accession, max(filed) from facts
               where form in ('10-K', '10-Q', '10-K/A', '10-Q/A') group by cik, accession""").fetchall():
        out[int(cik)][accession] = filed
    return out


def corpus_filings(conn, cik: int) -> list[dict]:
    rows = conn.execute(
        """select f.accession, f.form, f.filing_date, f.report_date, f.status, f.error_code,
                  f.acceptance_datetime, f.primary_doc,
                  (select count(*) from documents d join chunks ch on ch.document_id = d.id
                    where d.accession = f.accession and d.filename = f.primary_doc) as primary_chunks,
                  (select count(*) from documents d join chunks ch on ch.document_id = d.id
                    where d.accession = f.accession and d.doc_type = 'ex99') as ex99_chunks
           from filings f where f.cik = %s order by f.filing_date, f.accession""", (cik,)).fetchall()
    keys = ("accession", "form", "filing_date", "report_date", "status", "error_code",
            "acceptance_datetime", "primary_doc", "primary_chunks", "ex99_chunks")
    return [dict(zip(keys, row)) for row in rows]


def unit_conflict_ends(conn, cik: int, tables: dict, since: date) -> dict:
    """statement -> {line: {end iso}} for rows of a flagged line in another unit."""
    from fa import statements
    out: dict[str, dict[str, set]] = {}
    for name, table in tables.items():
        for flag in table.get("flags", {}).get("unit_changes", []):
            item = statements.line_item(flag["line"])
            ends = conn.execute(
                """select distinct end_date from facts where cik = %s and taxonomy = 'us-gaap'
                   and concept = any(%s) and unit = any(%s) and end_date >= %s""",
                (cik, list(item.concepts), list(flag["units"]), since)).fetchall()
            out.setdefault(name, {})[flag["line"]] = {end.isoformat() for (end,) in ends}
    return out


def load_company_analysis(conn, ticker: str):
    """The golden/shadow loader (corpus_tables) and analyze, review off."""
    from fa import analytics
    from scripts import capture_calc_golden as golden
    recorded, tables = golden.corpus_tables(conn, ticker)
    analysis = analytics.analyze(copy.deepcopy(tables))
    return recorded, tables, analysis


def benchmark_issuers(path: Path) -> list[str]:
    seen: list[str] = []
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        for issuer in json.loads(line).get("issuers") or []:
            if issuer not in seen:
                seen.append(issuer)
    return seen


# ------------------------------------------------------------ per company --

def build_company(conn, company: dict, cutoffs: dict, today: date, fact_accessions: dict[str, date],
                  benchmark: set[str]) -> dict:
    from fa import analytics, fiscal_identity
    cik, ticker = company["cik"], company["ticker"]
    submissions, cache_meta = cached_submissions(cik)
    rows = submission_rows(submissions) if submissions else []
    reports = periodic_reports(rows)
    releases = earnings_releases(rows)
    cutoff, cutoff_date = cutoffs["acceptance"], cutoffs["filing_date"]
    since = cutoff_date - timedelta(days=CALENDAR_DAYS)
    calendar = period_calendar(reports, company["fiscal_year_end"], since=since, until=today)
    periods = select_window(calendar, cutoff, cutoff_date, today)

    filings = corpus_filings(conn, cik)
    corpus_by_accession = {row["accession"]: row for row in filings}
    indexed = {row["accession"]: row for row in filings}

    analysis_error = None
    tables: dict = {}
    derived: list[dict] = []
    recorded: dict = {}
    try:
        recorded, tables, analysis = load_company_analysis(conn, ticker)
        derived = analysis.derived
        if recorded.get("cik") != cik:
            analysis_error = f"ticker resolves to cik {recorded.get('cik')}, companies row has {cik}"
    except Exception as error:  # reported per company, never hidden
        analysis_error = f"{type(error).__name__}: {error}"
        tables, derived = {}, []
    explanation = fiscal_identity.explain_identities(fiscal_identity.load_identity_rows(conn, cik))
    proven = {end: entry["identity"] for end, entry in explanation["ends"].items() if entry["status"] == "proven"}
    breaks = identity_sequence_breaks(proven)
    facts_max_filed = max(fact_accessions.values(), default=None)
    context = StatementContext(facts_max_filed=facts_max_filed, fact_accessions=frozenset(fact_accessions),
                               analysis_error=analysis_error)
    if tables and not analysis_error:
        context.unit_conflict_ends = unit_conflict_ends(conn, cik, tables, recorded["since"])

    column_ends = sorted({date.fromisoformat(p["end"]) for table in tables.values()
                          for p in table.get("periods", [])})
    periods = [snap_projected(period, column_ends) for period in periods]
    release_map = assign_releases(releases, [entry["end"] for entry in calendar])
    derived_by_key = Counter(fact["period_key"] for fact in derived)
    axis = analytics._axis_statement(tables) if tables else None

    out_periods = []
    for period in periods:
        report = period["report"]
        corpus_filing = corpus_by_accession.get(report["accession"]) if report else None
        identity = classify_identity(period, explanation, corpus_filing, context, breaks)
        context.identity_cell = identity
        filing = classify_periodic_filing(period, corpus_filing)
        cells = {
            "periodic_filing": filing,
            "primary_document": classify_primary_document(filing, corpus_filing,
                                                          indexed.get(report["accession"]) if report else None),
            "earnings_release_8k": classify_earnings_release(
                period, release_map.get(period["end"], []) if period["observed"] else [],
                corpus_by_accession, indexed, cutoff),
        }
        for source, statement in STATEMENT_SOURCES.items():
            cells[source] = classify_statement(period, statement, tables.get(statement), context)
        key = period_key(period)
        axis_column = _column(tables.get(axis), key) if axis else None
        cells["derived_facts"] = classify_derived(
            period, derived_by_key.get(key, 0), axis,
            cells.get(f"xbrl_{axis}") if axis else None, identity,
            axis_column["label"] if axis_column else None, analysis_error)
        cells["fiscal_identity"] = identity
        label = (axis_column or next((c for t in tables.values() if (c := _column(t, key))), None) or {}).get("label") \
            or fiscal_identity.label(period["kind"], period["end"], proven)
        out_periods.append({
            "key": key, "kind": period["kind"], "end": period["end"].isoformat(),
            "label": label, "observed": period["observed"],
            "end_source": period.get("end_source", "sec_report_date" if period["observed"] else "projected"),
            "fiscal_year_end": period["fiscal_year_end"], "post_cutoff": period["post_cutoff"],
            "before_first_report": period["before_first_report"],
            "report": _report_json(report),
            "cells": cells,
        })

    statements_summary = {}
    for name, table in tables.items():
        ends = [p["end"] for p in table.get("periods", [])]
        flags = table.get("flags", {})
        statements_summary[name] = {
            "columns": len(ends), "first_column": min(ends, default=None), "latest_column": max(ends, default=None),
            "not_tagged": len(flags.get("not_tagged", [])),
            "filed_after_columns": flags.get("filed_after_columns", []),
            "restatements": len(flags.get("restatements", [])),
            "unit_changes": [flag["line"] for flag in flags.get("unit_changes", [])]}
    return {
        "cik": cik, "ticker": ticker, "name": company["name"], "fiscal_year_end": company["fiscal_year_end"],
        "benchmark": ticker in benchmark,
        "submissions_cache": cache_meta,
        "sec_periodic_reports": len([r for r in reports if r["form"] in PERIODIC_FORMS]),
        "sec_item_2_02_8ks": len(releases),
        "corpus_filings": dict(sorted(Counter(f"{row['form']}:{row['status']}" for row in filings).items())),
        "periodic_facts_max_filed": facts_max_filed.isoformat() if facts_max_filed else None,
        "identity_sequence_breaks": breaks,
        "identities": {"proven": sum(1 for e in explanation["ends"].values() if e["status"] == "proven"),
                       "withheld": dict(sorted(Counter(e["rule"] for e in explanation["ends"].values()
                                                       if e["status"] == "withheld").items()))},
        "analysis_axis": axis, "derived_facts": len(derived), "analysis_error": analysis_error,
        "statements": statements_summary,
        "periods": out_periods,
        "company_sources": company_source_cells(),
    }


def _report_json(report: dict | None) -> dict | None:
    if report is None:
        return None
    return {"accession": report["accession"], "form": report["form"],
            "filing_date": report["filing_date"].isoformat() if report["filing_date"] else None,
            "acceptance": report["acceptance"].isoformat() if report["acceptance"] else None}


# ---------------------------------------------------------------- summary --

def summarize(companies: list[dict]) -> dict:
    """Headline counts per class and per source, gap lists per class.rule."""
    by_class = {"window": Counter(), "post_cutoff": Counter()}
    by_source = {"window": defaultdict(Counter), "post_cutoff": defaultdict(Counter)}
    gaps: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    reasons: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    post_cutoff: dict[str, list[str]] = defaultdict(list)
    full_history: dict[str, list[str]] = defaultdict(list)
    window_shape = Counter()
    for company in companies:
        window = [p for p in company["periods"] if not p["post_cutoff"]]
        window_shape[(sum(p["kind"] == "quarter" for p in window),
                      sum(p["kind"] == "annual" for p in window))] += 1
        for period in company["periods"]:
            scope = "post_cutoff" if period["post_cutoff"] else "window"
            for source, value in period["cells"].items():
                by_class[scope][value["class"]] += 1
                by_source[scope][source][value["class"]] += 1
                if scope == "window" and value["class"] != "supported":
                    gaps[f"{value['class']}.{value['rule']}"][source][company["ticker"]] += 1
                    why = (value.get("detail") or {}).get("why")
                    if why:
                        reasons[f"{value['class']}.{value['rule']}"][source][why] += 1
            if period["post_cutoff"]:
                post_cutoff[company["ticker"]].append(period["key"])
        for source in PERIOD_SOURCES:
            if len(window) == QUARTERS_IN_WINDOW + YEARS_IN_WINDOW and all(
                    p["cells"][source]["class"] == "supported" for p in window):
                full_history[source].append(company["ticker"])
        for source, value in company["company_sources"].items():
            by_class["window"][value["class"]] += 1
            by_source["window"][source][value["class"]] += 1
            if value["class"] != "supported":
                gaps[f"{value['class']}.{value['rule']}"][source][company["ticker"]] += 1
    return {
        "companies": len(companies),
        "window_shapes": {f"{q}Q+{y}FY": n for (q, y), n in sorted(window_shape.items())},
        "post_cutoff_periods": sum(1 for c in companies for p in c["periods"] if p["post_cutoff"]),
        "cells_by_class": {scope: {cls: counts.get(cls, 0) for cls in CLASSES}
                           for scope, counts in by_class.items()},
        "cells_by_source": {scope: {source: {cls: counts.get(cls, 0) for cls in CLASSES}
                                    for source, counts in sorted(sources.items())}
                            for scope, sources in by_source.items()},
        "full_window_supported": {source: {"count": len(full_history[source]),
                                           "companies": sorted(full_history[source])}
                                  for source in PERIOD_SOURCES},
        "gaps": {name: {source: dict(sorted(tickers.items())) for source, tickers in sorted(sources.items())}
                 for name, sources in sorted(gaps.items())},
        "reasons": {name: {source: dict(sorted(whys.items())) for source, whys in sorted(sources.items())}
                    for name, sources in sorted(reasons.items())},
        "post_cutoff_periods_by_company": dict(sorted(post_cutoff.items())),
    }


# ----------------------------------------------------------------- output --

def _default(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, set):
        return sorted(value)
    raise TypeError(f"not JSON serializable: {type(value).__name__}")


def dumps_payload(payload: dict, rows_key: str = "companies") -> str:
    """Indented header, then one compact, key-sorted JSON line per company."""
    head = json.dumps({key: value for key, value in payload.items() if key != rows_key},
                      indent=1, sort_keys=True, default=_default)
    rows = ",\n".join(json.dumps(row, sort_keys=True, separators=(",", ":"), default=_default)
                      for row in payload[rows_key])
    return head[:-2] + f',\n "{rows_key}": [\n' + rows + "\n ]\n}\n"


def write_json(path: Path, payload: dict, rows_key: str = "companies") -> Path:
    text = dumps_payload(payload, rows_key)
    data = text.encode()
    gz_path = path.with_name(path.name + ".gz")
    if len(data) <= JSON_LIMIT_BYTES:
        path.write_bytes(data)
        if gz_path.exists():
            gz_path.unlink()
        return path
    with open(gz_path, "wb") as raw, gzip.GzipFile(filename=path.name, mode="wb", fileobj=raw,
                                                   mtime=0, compresslevel=9) as handle:
        handle.write(data)
    if path.exists():
        path.unlink()
    return gz_path


def source_state(paths: tuple[str, ...]) -> dict:
    def git(*args):
        try:
            return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                                  check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return None
    commit = git("rev-parse", "HEAD")
    if commit is None:
        # Run from an exported tree (git archive): the caller names the commit.
        return {"commit": os.environ.get("FA_SOURCE_COMMIT"), "dirty_paths": [],
                "checkout": "git archive of the commit (FA_SOURCE_COMMIT)"}
    dirty = git("status", "--porcelain", "--", *paths)
    return {"commit": commit, "dirty_paths": sorted(line[3:] for line in (dirty or "").splitlines()),
            "checkout": "git worktree"}


CODE_PATHS = ("fa/statements.py", "fa/analytics.py", "fa/fiscal_identity.py", "fa/facts.py",
              "fa/earnings.py", "scripts/capture_calc_golden.py", "scripts/coverage_matrix.py")


def _ticker_list(tickers: list[str], limit: int = 60) -> str:
    if len(tickers) <= limit:
        return ", ".join(tickers)
    return ", ".join(tickers[:limit]) + f", ... (+{len(tickers) - limit} more in the JSON)"


def render_markdown(payload: dict, json_name: str) -> str:
    summary, as_of = payload["summary"], payload["as_of"]
    lines = [
        f"# Coverage matrix, {as_of['today']}",
        "",
        f"Generated by `{GENERATED_BY}` (read-only) at source commit `{payload['source']['commit']}` "
        f"({payload['source']['checkout']})"
        + (f" with uncommitted changes in {', '.join(payload['source']['dirty_paths'])}"
           if payload["source"]["dirty_paths"] else ", clean for the code paths it records")
        + f", FA_CORE mode `{payload['fa_core_mode']}`. Full per-company, per-period, per-source cells: "
          f"[{json_name}]({json_name}). Status: **verified** as a read-only measurement of the local corpus "
          "copy; nothing in the product changed.",
        "",
        "## Answer first",
        "",
        f"For {summary['companies']} companies, each with 8 quarters and 3 fiscal years in its window, "
        f"{summary['cells_by_class']['window']['supported']:,} of "
        f"{sum(summary['cells_by_class']['window'].values()):,} window cells are supported. The largest "
        "gaps by cells (window only):",
        "",
        "| Class.rule | Source | Companies | Cells | Main causes |",
        "|---|---|---:|---:|---|",
        *[f"| `{name}` | {source} | {len(tickers)} | {sum(tickers.values()):,} | "
          + "; ".join(f"{why}: {n:,}" for why, n in sorted(summary['reasons'].get(name, {}).get(source, {}).items(),
                                                          key=lambda item: -item[1])[:3]) + " |"
          for name, source, tickers in sorted(
              ((name, source, tickers) for name, sources in summary["gaps"].items()
               for source, tickers in sources.items()), key=lambda row: -sum(row[2].values()))[:14]],
        "",
        "## As-of dates",
        "",
        "| Item | Value |",
        "|---|---|",
        f"| Today (due-date reference) | {as_of['today']} |",
        f"| Corpus cutoff: latest SEC acceptance in `filings` | {as_of['corpus_cutoff_acceptance']} |",
        f"| Corpus max filing date (`filings`) / max fact filed (`facts`) | {as_of['corpus_max_filing_date']} / {as_of['corpus_max_fact_filed']} |",
        f"| Corpus size | {as_of['corpus_companies']} companies, {as_of['corpus_filings']:,} filings, {as_of['corpus_facts']:,} facts |",
        f"| SEC submissions cache fetched | {', '.join(f'{d}: {n}' for d, n in as_of['submissions_fetched'].items())} |",
        "",
        "## Window rule",
        "",
        "Per company, the period calendar is built from the SEC-listed original 10-Q and 10-K report dates "
        "in the cached submissions (10-K report date = fiscal year end = fiscal Q4), with projected ends "
        "one fiscal quarter apart (three calendar months for month-end filers, "
        f"{PROJECTION_STEP_DAYS} days otherwise) where consecutive reports are more than {MAX_QUARTER_GAP_DAYS} days "
        "apart, after the newest report, and before the CIK's first report (`before_first_report`). A "
        "projected end is a fiscal year end when it is within "
        f"{YEAR_END_TOLERANCE_DAYS} days of the `companies.fiscal_year_end` anniversary, and it snaps to an "
        f"XBRL column end within {SNAP_DAYS} days. A period is **expected by the cutoff** when its report "
        "was accepted at or before the corpus cutoff, or when its longest standard deadline "
        f"({LONG_DEADLINE_DAYS['quarter']} days for a 10-Q, {LONG_DEADLINE_DAYS['annual']} for a 10-K) had "
        f"passed by the cutoff date. The window is the {QUARTERS_IN_WINDOW} latest expected quarter ends "
        f"and the {YEARS_IN_WINDOW} latest expected fiscal year ends. **Post-cutoff** periods are later ends "
        "whose report was accepted after the cutoff, or (not listed in the cache) whose shortest standard "
        f"deadline ({SHORT_DEADLINE_DAYS['quarter']}/{SHORT_DEADLINE_DAYS['annual']} days) passed by today; "
        "all their corpus cells are `stale.corpus_cutoff`.",
        "",
        "Window shapes: " + ", ".join(f"{shape}: {n}" for shape, n in summary["window_shapes"].items())
        + f". Post-cutoff periods: {summary['post_cutoff_periods']}.",
        "",
        "## Classes and rules",
        "",
        "`missing` is not a separate class: `unavailable` has sub-rules `not_filed` (SEC lists no such "
        "source for the period by the cutoff) and `missing_in_corpus` (SEC lists it by the cutoff but the "
        "corpus does not hold it), plus `no_xbrl_value` and `pending_gate`.",
        "",
        "| Class.rule | Meaning |",
        "|---|---|",
    ]
    for (cls, rule), meaning in RULES.items():
        lines.append(f"| `{cls}.{rule}` | {meaning} |")
    lines += ["", "## Headline counts", "",
              "Cells in the window (8 quarters + 3 fiscal years per company, 8 period sources each, plus "
              "3 company-level sources) and in post-cutoff periods.", "",
              "| Scope | " + " | ".join(CLASSES) + " |", "|---|" + "---:|" * len(CLASSES)]
    for scope, counts in summary["cells_by_class"].items():
        lines.append(f"| {scope} | " + " | ".join(f"{counts[c]:,}" for c in CLASSES) + " |")
    lines += ["", "### Window cells per source", "",
              "| Source | " + " | ".join(CLASSES) + " |", "|---|" + "---:|" * len(CLASSES)]
    for source, counts in summary["cells_by_source"]["window"].items():
        lines.append(f"| {source} | " + " | ".join(f"{counts[c]:,}" for c in CLASSES) + " |")
    lines += ["", "### Companies with every window period supported, per source", "",
              "| Source | Companies | Of |", "|---|---:|---:|"]
    for source, entry in summary["full_window_supported"].items():
        lines.append(f"| {source} | {entry['count']} | {summary['companies']} |")
    lines += ["", "## Gap lists (window cells and company sources)", "",
              "Each line: class.rule, source, number of companies, then the companies (cells per company in "
              "parentheses when more than one). Full lists are in the JSON `summary.gaps`.", ""]
    for name, sources in summary["gaps"].items():
        lines.append(f"### `{name}`")
        lines.append("")
        for source, tickers in sources.items():
            items = [f"{t} ({n})" if n > 1 else t for t, n in tickers.items()]
            lines.append(f"- **{source}**: {len(tickers)} companies, {sum(tickers.values()):,} cells. "
                         + _ticker_list(items))
        lines.append("")
    lines += ["## Post-cutoff periods", "",
              "Periods newer than the window whose report was accepted after the cutoff or is due by today "
              "(every corpus cell `stale.corpus_cutoff`): "
              + "; ".join(f"{ticker} {', '.join(keys)}" for ticker, keys in
                          summary["post_cutoff_periods_by_company"].items()) + ".", ""]
    lines += ["## Benchmark issuers (20)", "",
              "Supported window cells out of 11 per source (Q = quarters, FY = years).", "",
              "| Ticker | CIK | Filing | Document | 8-K 2.02 | Income | Balance | Cash flow | Derived | Identity |",
              "|---|---:|---|---|---|---|---|---|---|---|"]
    for company in payload["companies"]:
        if not company["benchmark"]:
            continue
        window = [p for p in company["periods"] if not p["post_cutoff"]]
        row = []
        for source in PERIOD_SOURCES:
            quarters = sum(1 for p in window if p["kind"] == "quarter" and p["cells"][source]["class"] == "supported")
            years = sum(1 for p in window if p["kind"] == "annual" and p["cells"][source]["class"] == "supported")
            row.append(f"{quarters}Q {years}FY")
        lines.append(f"| {company['ticker']} | {company['cik']} | " + " | ".join(row) + " |")
    lines += ["", "## Limits", "",
              "- Measures the local corpus copy and the cached SEC submissions; it does not refresh either. "
              "Filings accepted after the cache fetch date are invisible except through the due-date rule.",
              "- Deadlines are the standard 10-Q/10-K deadlines by filer status; filer status and NT 10-K/10-Q "
              "extensions are not read, so `expected` uses the longest and `due by today` the shortest.",
              "- An 8-K Item 2.02 is assigned to the latest period end before its filing date (within "
              f"{RELEASE_MAX_DAYS} days); a mid-quarter 2.02 filing counts for the prior period.",
              "- `supported` for a statement column means the column is built; individual line values, "
              "definitions and arithmetic are not graded here. Operating disclosures and economic releases "
              "are `unassessed`.",
              "- Statement and derived-fact cells use `corpus_tables` with its fixed look-back date "
              "(`CORPUS_AS_OF` in scripts/capture_calc_golden.py) and the review-off analysis.",
              ""]
    return "\n".join(lines)


def render_universe(payload: dict) -> str:
    as_of = payload["as_of"]
    universe = payload["universe"]
    bench = universe["benchmark_issuers"]
    lines = [
        f"# Declared coverage universe, {as_of['today']}",
        "",
        f"Generated by `{GENERATED_BY}` from the local corpus copy (read-only). Machine-readable list: the "
        f"`universe` section of [{payload['json_name']}]({payload['json_name']}).",
        "",
        "## Definition",
        "",
        f"- **Corpus universe**: the {universe['companies_count']} rows of the local corpus `companies` table "
        "(cik, ticker, name, fiscal_year_end, added_at). The table was loaded by `scripts/ingest_sp500.py` "
        "from the current S&P 500 membership table during the corpus build "
        f"(rows added {universe['added_at_min']} to {universe['added_at_max']}); index membership is not "
        "stored per row and is not re-verified here.",
        f"- **Benchmark issuers**: the {len(bench)} issuers named in `{BENCHMARK_TASKS}` "
        f"({sum(1 for b in bench if b['in_companies'])} of them are rows of `companies`; "
        f"{sum(1 for b in bench if not b['in_companies'])} are not).",
        "",
        "## As-of dates",
        "",
        f"- Corpus max filed date: filings {as_of['corpus_max_filing_date']}, facts {as_of['corpus_max_fact_filed']}; "
        f"latest SEC acceptance in `filings`: {as_of['corpus_cutoff_acceptance']}.",
        f"- SEC submissions cache: {', '.join(f'{d}: {n} companies' for d, n in as_of['submissions_fetched'].items())}.",
        f"- Today: {as_of['today']}.",
        "",
        "## Benchmark issuers",
        "",
        "| Label | In `companies` | CIK | Name in corpus | Fiscal year end |",
        "|---|---|---:|---|---|",
    ]
    for entry in bench:
        lines.append(f"| {entry['label']} | {'yes' if entry['in_companies'] else 'no'} | {entry.get('cik') or ''} "
                     f"| {entry.get('name') or ''} | {entry.get('fiscal_year_end') or ''} |")
    lines += ["", f"## Companies ({universe['companies_count']})", "",
              "| Ticker | CIK | Name | FYE | Added (UTC) | Benchmark |", "|---|---:|---|---|---|---|"]
    for row in universe["companies"]:
        lines.append(f"| {row['ticker']} | {row['cik']} | {row['name']} | {row['fiscal_year_end']} | "
                     f"{(row['added_at'] or '')[:10]} | {'yes' if row['benchmark'] else ''} |")
    lines.append("")
    return "\n".join(lines)


# ------------------------------------------------------------------- main --

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--today", type=date.fromisoformat, default=date.today(),
                        help="due-date reference and file-name date (default: today)")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--tickers", help="comma-separated subset (default: every company)")
    options = parser.parse_args(argv)

    from fa import core_backend
    from scripts import capture_calc_golden as golden

    started = time.perf_counter()
    conn = golden.corpus_connection(None)
    cutoffs = corpus_cutoffs(conn)
    companies = company_rows(conn)
    bench_labels = benchmark_issuers(ROOT / BENCHMARK_TASKS)
    by_ticker = {row["ticker"]: row for row in companies}
    benchmark = set(bench_labels)
    if options.tickers:
        wanted = {ticker.strip().upper() for ticker in options.tickers.split(",") if ticker.strip()}
        companies = [row for row in companies if row["ticker"] in wanted]
    fact_accessions = periodic_fact_accessions(conn)

    results = []
    for index, company in enumerate(companies, 1):
        t0 = time.perf_counter()
        results.append(build_company(conn, company, cutoffs, options.today,
                                     fact_accessions.get(company["cik"], {}), benchmark))
        print(f"[{index}/{len(companies)}] {company['ticker']:<6} periods={len(results[-1]['periods'])} "
              f"derived={results[-1]['derived_facts']} {time.perf_counter() - t0:.2f}s", flush=True)

    fetched = Counter((r["submissions_cache"].get("fetched_at") or "not cached")[:10] for r in results)
    universe = {
        "companies_count": len(by_ticker),
        "added_at_min": min((row["added_at"] or "")[:10] for row in by_ticker.values()),
        "added_at_max": max((row["added_at"] or "")[:10] for row in by_ticker.values()),
        "companies": [{**row, "benchmark": row["ticker"] in benchmark} for row in by_ticker.values()],
        "benchmark_issuers": [{"label": label, "in_companies": label in by_ticker,
                               **({key: by_ticker[label][key] for key in ("cik", "name", "fiscal_year_end")}
                                  if label in by_ticker else {})} for label in bench_labels],
    }
    stamp = options.today.isoformat()
    json_name = f"COVERAGE-MATRIX-{stamp}.json"
    payload = {
        "schema": SCHEMA, "generated_by": GENERATED_BY,
        "command": "python scripts/coverage_matrix.py --today " + stamp + " --out-dir <dir>"
                   + (f" --tickers {options.tickers}" if options.tickers else ""),
        "source": source_state(CODE_PATHS),
        "fa_core_mode": core_backend.active_mode(),
        "as_of": {"today": stamp,
                  "corpus_cutoff_acceptance": cutoffs["acceptance"].isoformat(),
                  "corpus_max_filing_date": cutoffs["filing_date"].isoformat(),
                  "corpus_max_fact_filed": cutoffs["fact_filed"].isoformat(),
                  "corpus_companies": len(by_ticker), "corpus_filings": cutoffs["filings"],
                  "corpus_facts": cutoffs["facts"],
                  "statements_lookback_as_of": golden.CORPUS_AS_OF.isoformat(),
                  "submissions_fetched": dict(sorted(fetched.items()))},
        "parameters": {"quarters": QUARTERS_IN_WINDOW, "years": YEARS_IN_WINDOW,
                       "long_deadline_days": LONG_DEADLINE_DAYS, "short_deadline_days": SHORT_DEADLINE_DAYS,
                       "max_quarter_gap_days": MAX_QUARTER_GAP_DAYS, "projection_step_days": PROJECTION_STEP_DAYS,
                       "year_end_tolerance_days": YEAR_END_TOLERANCE_DAYS, "snap_days": SNAP_DAYS,
                       "release_max_days": RELEASE_MAX_DAYS},
        "rules": {f"{cls}.{rule}": meaning for (cls, rule), meaning in RULES.items()},
        "universe": universe,
        "summary": summarize(results),
        "companies": results,
    }
    options.out_dir.mkdir(parents=True, exist_ok=True)
    written = write_json(options.out_dir / json_name, payload)
    payload["json_name"] = written.name
    (options.out_dir / f"COVERAGE-MATRIX-{stamp}.md").write_text(render_markdown(payload, written.name))
    (options.out_dir / f"UNIVERSE-{stamp}.md").write_text(render_universe(payload))
    print(f"wrote {written} ({written.stat().st_size:,} bytes) in {time.perf_counter() - started:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
