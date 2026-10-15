"""Financial figures are read from periodic reports (S4.8), plus the
issuer's own 8-K restatements of the periods those reports cover (S4.9).

Companyfacts carries ordinary us-gaap concepts from proxy statements (the
pay-versus-performance table tags NetIncomeLoss, sometimes in unscaled
millions) and from 8-Ks (recasts, and an acquired business's statements filed
under the buyer's CIK). Those rows usually carry the SEC frame and are filed
last, so the canonical pick preferred them. Proxy rows are never read. An 8-K
row is read only when facts.admitted_restatements finds that it restates a
period the issuer's periodic reports cover, in a filing that reports no year
the issuer never reports.

The fake connection below answers the queries from fixture rows and applies
the SQL's own `<alias>.form in (...)` predicate, so a query that did not filter
would hand the proxy row to the builder and these tests would fail. It also
answers the two reads of facts._restatement_evidence from the same rows.
"""
from __future__ import annotations

from datetime import date
import re

import pytest

from fa import facts, statements, tier2
from fa.statements import Horizon

PCG_PROXY = "0001004980-26-000020"
PCG_10K = "0001004980-26-000009"
_FORM_PREDICATE = re.compile(r"\b\w+\.form in \(([^)]*)\)")


def _fact(concept, start, end, val, *, form, filed, accession, frame=None, unit="USD"):
    return {"concept": concept, "unit": unit, "val": val, "start_date": start, "end_date": end,
            "frame": frame, "form": form, "filed": filed, "accession": accession, "primary_doc": None}


def _allowed_forms(sql: str) -> set[str] | None:
    """The forms the query's own predicate admits; None when it has none."""
    match = _FORM_PREDICATE.search(sql)
    if match is None:
        return None
    return {form.strip().strip("'") for form in match.group(1).split(",")}


class _FactsDatabase:
    """Answers statements.fetch_rows and facts._fetch from fixture rows,
    honouring each query's concept list and form predicate."""

    def __init__(self, rows):
        self.rows = [dict(row, id=row.get("id") or index) for index, row in enumerate(rows, 1)]
        self.result, self.sql = [], []
        self.description = []

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def _answer(self, columns, rows):
        self.description = [type("Column", (), {"name": name}) for name in columns]
        self.result = [tuple(row[name] for name in columns) for row in rows]

    def execute(self, sql, params):
        self.sql.append(sql)
        if "select f.id, f.cik, f.accession" in sql:   # the issuer's 8-K rows (one issuer per fixture)
            cik = params[0][0]
            return self._answer(("id", "cik", "accession", "concept", "unit", "start_date", "end_date"),
                                [dict(row, cik=cik) for row in self.rows if row["form"] in facts.RESTATEMENT_FORMS])
        if "from unnest(" in sql:   # periodic rows of a candidate's concept and unit within 40 days of it
            ciks, concepts, units, ends = params
            near = []
            for row in self.rows:
                match = next((cik for cik, concept, unit, end in zip(ciks, concepts, units, ends)
                              if facts.is_periodic_form(row["form"]) and (row["concept"], row["unit"]) == (concept, unit)
                              and abs((row["end_date"] - end).days) <= 40), None)
                if match is not None:
                    near.append(dict(row, cik=match))
            return self._answer(("cik", "concept", "unit", "start_date", "end_date"), near)
        concepts = next(param for param in params if isinstance(param, list))
        allowed = _allowed_forms(sql)
        rows = [row for row in self.rows if row["concept"] in concepts
                and (allowed is None or row["form"] in allowed)]
        if "f.unit = %s" in sql:   # facts._fetch: one unit and one duration bucket
            unit = params[2]
            rows = [row for row in rows if row["unit"] == unit]
            if "f.start_date is null" in sql:
                rows = [row for row in rows if row["start_date"] is None]
            else:
                low, high = params[3], params[4]
                rows = [row for row in rows if row["start_date"] is not None
                        and low <= (row["end_date"] - row["start_date"]).days <= high]
            columns = ("concept", "val", "start_date", "end_date", "frame", "form", "filed",
                       "accession", "primary_doc")
        else:
            columns = ("concept", "unit", "val", "start_date", "end_date", "frame", "form", "filed",
                       "accession", "primary_doc")
        self._answer(columns, rows)

    def fetchall(self):
        return self.result


def _pcg_rows():
    """PG&E's shape: the 10-K tags the year as ProfitLoss; the later proxy tags
    NetIncomeLoss (the line's first concept) as 2,593 USD with the frame."""
    rows = []
    quarters = [(date(2025, 1, 1), date(2025, 3, 31), 6.0e9), (date(2025, 4, 1), date(2025, 6, 30), 5.9e9),
                (date(2025, 7, 1), date(2025, 9, 30), 6.3e9)]
    for start, end, revenue in quarters:
        rows.append(_fact("Revenues", start, end, revenue, form="10-Q", filed=end, accession=f"q-{end}"))
        rows.append(_fact("ProfitLoss", start, end, revenue / 10, form="10-Q", filed=end, accession=f"q-{end}"))
    rows.append(_fact("Revenues", date(2025, 1, 1), date(2025, 12, 31), 24.8e9, form="10-K",
                      filed=date(2026, 2, 12), accession=PCG_10K, frame="CY2025"))
    rows.append(_fact("ProfitLoss", date(2025, 1, 1), date(2025, 12, 31), 2_703_000_000.0, form="10-K",
                      filed=date(2026, 2, 12), accession=PCG_10K, frame="CY2025"))
    rows.append(_fact("NetIncomeLoss", date(2025, 1, 1), date(2025, 12, 31), 2593.0, form="DEF 14A",
                      filed=date(2026, 4, 9), accession=PCG_PROXY, frame="CY2025"))
    return rows


def _income(rows):
    conn = _FactsDatabase(rows)
    read = statements.fetch_statement_rows(conn, 1004980, list(statements.STATEMENTS), since=date(2019, 1, 1))
    return statements.build_from_rows(read, "income", Horizon(4, 2), year_end_month=12)


def _cell(table, line, label):
    period = next(period for period in table["periods"] if period["label"] == label)
    return next(item for item in table["lines"] if item["key"] == line)["cells"].get(period["key"])


@pytest.mark.parametrize("form", ["10-K", "10-K/A", "10-KT", "10-KT/A", "10-Q", "10-Q/A", "10-QT",
                                  "10-QT/A", "20-F", "20-F/A", "40-F", "40-F/A"])
def test_annual_quarterly_transition_and_foreign_annual_reports_are_periodic(form):
    assert facts.is_periodic_form(form)


@pytest.mark.parametrize("form", ["DEF 14A", "DEFA14A", "PRE 14A", "PRER14A", "DEFR14A", "DEFC14A",
                                  "PREC14A", "8-K", "8-K/A", "S-1", "S-4", "S-8", "424B2", "6-K", "", None])
def test_proxy_current_and_registration_forms_are_not_periodic(form):
    assert not facts.is_periodic_form(form)


def test_a_proxy_statement_net_income_never_reaches_the_annual_cell():
    cell = _cell(_income(_pcg_rows()), "net_income", "FY2025")
    assert (cell["value"], cell["form"], cell["accession"]) == (2_703_000_000.0, "10-K", PCG_10K)


def test_the_derived_fourth_quarter_is_built_from_the_annual_report_not_the_proxy():
    """When the quarters, the 10-K year and the proxy share NetIncomeLoss, the
    old pick derived Q4 as the proxy's 2,593 USD minus three quarters."""
    rows = [dict(row, concept="NetIncomeLoss") if row["concept"] == "ProfitLoss" else row
            for row in _pcg_rows()]
    cell = _cell(_income(rows), "net_income", "Q4 2025")
    assert (cell["form"], round(cell["value"])) == ("10-K", 2_703_000_000 - 1_820_000_000)


def test_a_periodic_fact_still_reaches_the_cell_when_a_proxy_tags_the_same_concept_later():
    rows = _pcg_rows()
    rows.append(_fact("NetIncomeLoss", date(2025, 1, 1), date(2025, 12, 31), 2_480_000_000.0, form="10-K",
                      filed=date(2026, 2, 12), accession=PCG_10K))
    cell = _cell(_income(rows), "net_income", "FY2025")
    assert (cell["value"], cell["concept"], cell["form"]) == (2_480_000_000.0, "NetIncomeLoss", "10-K")


def test_a_proxy_value_is_not_reported_as_a_restatement():
    rows = _pcg_rows()
    rows.append(_fact("NetIncomeLoss", date(2025, 1, 1), date(2025, 12, 31), 2_480_000_000.0, form="10-K",
                      filed=date(2026, 2, 12), accession=PCG_10K))
    assert _income(rows)["flags"]["restatements"] == []


def test_an_acquired_business_year_in_an_8k_never_becomes_a_column():
    """Amcor's shape: an 8-K carried Berry Global's fiscal years (ending
    2024-09-28) under Amcor's CIK; Amcor's own year ends June 30."""
    rows = _pcg_rows()
    rows.append(_fact("Revenues", date(2023, 10, 1), date(2024, 9, 28), 10.07e9, form="8-K",
                      filed=date(2025, 4, 30), accession="0001104659-25-041417"))
    ends = [period["end"] for period in _income(rows)["periods"]]
    assert "2024-09-28" not in ends


def test_the_q_and_a_annual_metric_reads_the_annual_report_not_the_proxy():
    rows = facts.get_metric(_FactsDatabase(_pcg_rows()), 1004980, "net_income", period="annual", n=1)
    assert [(row["val"], row["form"]) for row in rows] == [(2_703_000_000.0, "10-K")]


def test_the_q_and_a_fourth_quarter_is_derived_from_the_annual_report():
    rows = facts.get_metric(_FactsDatabase(_pcg_rows()), 1004980, "net_income", period="quarter", n=1)
    assert [(row["end_date"], row["form"], row["derived"]) for row in rows] == [
        (date(2025, 12, 31), "10-K", True)]


class _Recorder:
    """Records the SQL of a query and returns no rows."""

    def __init__(self):
        self.sql = []
        self.description = []

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.sql.append(sql)
        return self

    def fetchall(self):
        return []

    def fetchone(self):
        return None

    def commit(self):
        pass


# 2026-10-15 (S4.9): this contract changed on purpose. S4.8 read periodic
# forms only on every path; 8-K rows are now read as the issuer's own
# restatements. Row-returning queries read periodic and 8-K forms and then drop
# every 8-K row facts.admitted_restatements does not admit; queries that
# aggregate in SQL read periodic forms plus the admitted 8-K fact ids.

def test_row_queries_read_periodic_and_8k_forms_before_the_admission_step():
    conn = _Recorder()
    statements.fetch_rows(conn, 1, ["Revenues"])
    facts._fetch(conn, 1, ["Revenues"], "USD", "quarter", None)
    assert [_allowed_forms(sql) for sql in conn.sql] == [set(facts.PERIODIC_FORMS) | {"8-K", "8-K/A"}] * 2


def test_aggregating_queries_read_periodic_forms_and_only_admitted_8k_rows():
    conn = _Recorder()
    facts.get_metric_for_frame(conn, "revenue", "CY2025Q1", [1, 2])
    facts.latest_common_frame(conn, "revenue", [1, 2])
    tier2.reconcile_press_release_facts(conn, cik=1)
    figures = [sql for sql in conn.sql if "select f.id, f.cik, f.accession" not in sql]
    assert [_allowed_forms(sql) for sql in figures] == [set(facts.PERIODIC_FORMS)] * 3


def test_admitted_8k_rows_enter_an_aggregating_query_by_fact_id_only():
    predicate = facts.periodic_form_sql("f", {12, 7})
    assert predicate.endswith("or (f.form in ('8-K', '8-K/A') and f.id in (7, 12)))")
    assert predicate.startswith("(f.form in ('10-K', ")


@pytest.mark.parametrize("bad", [0, -3, True, "7", 7.0])
def test_an_admitted_fact_id_must_be_a_positive_integer(bad):
    with pytest.raises(ValueError):
        facts.periodic_form_sql("f", [bad])


# ------------------------------------------------- the issuer's own 8-Ks --

def _row(concept, start, end, *, form, accession, cik=1, unit="USD", row_id=None):
    return {"id": row_id, "cik": cik, "concept": concept, "unit": unit, "start_date": start,
            "end_date": end, "form": form, "accession": accession}


def _admitted(candidates, periodic):
    admitted = facts.admitted_restatements(candidates, periodic)
    return sorted((row["accession"], row["concept"], str(row["end_date"])) for row in candidates
                  if (row["cik"], row["accession"], row["concept"], row["unit"], row["start_date"],
                      row["end_date"]) in admitted)


def test_an_8k_row_restating_a_period_the_periodic_reports_cover_is_admitted():
    periodic = [_row("Revenues", date(2024, 1, 1), date(2024, 3, 31), form="10-Q", accession="q1")]
    recast = _row("Revenues", date(2024, 1, 1), date(2024, 3, 31), form="8-K", accession="recast")
    assert _admitted([recast], periodic) == [("recast", "Revenues", "2024-03-31")]


def test_an_8k_period_end_within_the_52_53_week_tolerance_is_covered():
    periodic = [_row("Revenues", date(2023, 10, 2), date(2024, 9, 28), form="10-K", accession="k")]
    recast = _row("Revenues", date(2023, 10, 1), date(2024, 9, 30), form="8-K", accession="recast")
    assert _admitted([recast], periodic) == [("recast", "Revenues", "2024-09-30")]


def test_an_8k_row_of_another_duration_concept_unit_or_issuer_is_not_covered():
    periodic = [_row("Revenues", date(2024, 1, 1), date(2024, 3, 31), form="10-Q", accession="q1")]
    candidates = [
        _row("Revenues", date(2023, 4, 1), date(2024, 3, 31), form="8-K", accession="year"),
        _row("CostOfRevenue", date(2024, 1, 1), date(2024, 3, 31), form="8-K", accession="concept"),
        _row("Revenues", date(2024, 1, 1), date(2024, 3, 31), form="8-K", accession="unit", unit="EUR"),
        _row("Revenues", date(2024, 1, 1), date(2024, 3, 31), form="8-K", accession="issuer", cik=2),
    ]
    assert _admitted(candidates, periodic) == []


def test_a_fourth_quarter_that_only_an_8k_reports_as_a_quarter_is_not_covered():
    periodic = [_row("Revenues", date(2024, 1, 1), date(2024, 12, 31), form="10-K", accession="k"),
                _row("Revenues", date(2024, 7, 1), date(2024, 9, 30), form="10-Q", accession="q3")]
    q4 = _row("Revenues", date(2024, 10, 1), date(2024, 12, 31), form="8-K", accession="release")
    year = _row("Revenues", date(2024, 1, 1), date(2024, 12, 31), form="8-K", accession="release")
    assert _admitted([q4, year], periodic) == [("release", "Revenues", "2024-12-31")]
    assert facts.period_bucket(q4["start_date"], q4["end_date"]) == "quarter"


def test_no_row_of_an_8k_that_reports_a_year_the_issuer_never_reports_is_admitted():
    """Amcor's 8-K carried Berry Global's years ending 2023-09-30 and
    2024-09-28. Berry's balance sheet on 2023-09-30 falls on Amcor's own
    first-quarter end, which Amcor's 10-Q covers, so only the filing-level test
    keeps it out."""
    periodic = [_row("Revenues", date(2022, 7, 1), date(2023, 6, 30), form="10-K", accession="amcr-k"),
                _row("Assets", None, date(2023, 9, 30), form="10-Q", accession="amcr-q1"),
                _row("Assets", None, date(2023, 6, 30), form="10-K", accession="amcr-k")]
    berry = [_row("Revenues", date(2022, 10, 2), date(2023, 9, 30), form="8-K", accession="berry"),
             _row("Assets", None, date(2023, 9, 30), form="8-K", accession="berry")]
    own = [_row("Assets", None, date(2023, 6, 30), form="8-K", accession="recast")]
    assert _admitted(berry + own, periodic) == [("recast", "Assets", "2023-06-30")]


def test_a_duration_outside_every_statement_bucket_is_never_admitted():
    periodic = [_row("Revenues", date(2024, 1, 1), date(2024, 2, 29), form="10-Q", accession="stub")]
    stub = _row("Revenues", date(2024, 1, 1), date(2024, 2, 29), form="8-K", accession="recast")
    assert facts.period_bucket(stub["start_date"], stub["end_date"]) is None
    assert _admitted([stub], periodic) == []


@pytest.mark.parametrize("days", range(0, 400, 7))
def test_the_statement_buckets_and_the_admission_buckets_agree(days):
    row = {"start_date": date(2024, 1, 1), "end_date": date(2024, 1, 1) + __import__("datetime").timedelta(days=days)}
    assert statements._bucket(row) == facts.period_bucket(row["start_date"], row["end_date"])


def _recast_rows():
    """GPN's shape: the 10-Q filed the quarter as originally presented; a
    later 8-K recast it for a discontinued operation."""
    return [_fact("Revenues", date(2024, 1, 1), date(2024, 3, 31), 2_420.0, form="10-Q",
                  filed=date(2024, 4, 30), accession="0001123360-24-000020"),
            _fact("Revenues", date(2024, 4, 1), date(2024, 6, 30), 2_570.0, form="10-Q",
                  filed=date(2024, 7, 30), accession="0001123360-24-000040"),
            _fact("Revenues", date(2024, 1, 1), date(2024, 3, 31), 1_900.0, form="8-K",
                  filed=date(2025, 9, 2), accession="0001123360-25-000080"),
            _fact("Revenues", date(2024, 4, 1), date(2024, 6, 30), 1_950.0, form="8-K",
                  filed=date(2025, 9, 2), accession="0001123360-25-000080")]


def test_an_8k_recast_of_the_issuers_own_quarter_is_preferred_in_the_statement_cell():
    table = _income(_recast_rows())
    cell = table["lines"][0]["cells"]["Q:2024-03-31"]
    assert (cell["value"], cell["form"], cell["accession"]) == (1_900.0, "8-K", "0001123360-25-000080")


def test_an_8k_recast_is_reported_as_a_restatement_of_the_as_filed_quarter():
    flags = _income(_recast_rows())["flags"]["restatements"]
    assert [entry["values"] for entry in flags if entry["period"] == "Q:2024-03-31"] == [[
        {"value": 2_420.0, "filed": "2024-04-30", "accession": "0001123360-24-000020"},
        {"value": 1_900.0, "filed": "2025-09-02", "accession": "0001123360-25-000080"}]]


def test_the_q_and_a_quarter_reads_the_issuers_own_8k_recast():
    rows = facts.get_metric(_FactsDatabase(_recast_rows()), 1123360, "revenue", period="quarter", n=2)
    assert [(row["end_date"], row["val"], row["form"]) for row in rows] == [
        (date(2024, 6, 30), 1_950.0, "8-K"), (date(2024, 3, 31), 1_900.0, "8-K")]


def test_another_entitys_balance_sheet_on_the_issuers_quarter_end_never_reaches_the_cell():
    """Berry's 2023-09-30 balance sheet (in the same 8-K as Berry's year) is
    filed after Amcor's own first-quarter 10-Q for the same day."""
    rows = [
        _fact("Revenues", date(2022, 7, 1), date(2023, 6, 30), 14_694.0, form="10-K",
              filed=date(2023, 8, 17), accession="amcr-10k"),
        _fact("Assets", None, date(2023, 6, 30), 17_003.0, form="10-K", filed=date(2023, 8, 17), accession="amcr-10k"),
        _fact("Assets", None, date(2023, 9, 30), 16_950.0, form="10-Q", filed=date(2023, 11, 3), accession="amcr-q1"),
        _fact("Revenues", date(2022, 10, 2), date(2023, 9, 30), 12_664.0, form="8-K",
              filed=date(2025, 4, 30), accession="0001104659-25-041417"),
        _fact("Assets", None, date(2023, 9, 30), 16_604.0, form="8-K", filed=date(2025, 4, 30),
              accession="0001104659-25-041417", frame="CY2023Q3I"),
    ]
    conn = _FactsDatabase(rows)
    read = statements.fetch_statement_rows(conn, 1748790, list(statements.STATEMENTS), since=date(2019, 1, 1))
    balance = statements.build_from_rows(read, "balance", Horizon(4, 2), year_end_month=6)
    cell = next(line for line in balance["lines"] if line["key"] == "total_assets")["cells"]["Q:2023-09-30"]
    assert (cell["value"], cell["accession"]) == (16_950.0, "amcr-q1")
    instant = facts.get_metric(conn, 1748790, "total_assets", n=1)
    assert [(row["val"], row["accession"]) for row in instant] == [(16_950.0, "amcr-q1")]
