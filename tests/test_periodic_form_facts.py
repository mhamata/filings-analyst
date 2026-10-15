"""Financial figures are read from periodic reports only (S4.8).

Companyfacts carries ordinary us-gaap concepts from proxy statements (the
pay-versus-performance table tags NetIncomeLoss, sometimes in unscaled
millions) and from 8-Ks (recasts, and an acquired business's statements filed
under the buyer's CIK). Those rows usually carry the SEC frame and are filed
last, so the canonical pick preferred them. Every facts query now keeps only
rows whose filing is a periodic report (facts.PERIODIC_FORMS).

The fake connection below answers the queries from fixture rows and applies
the SQL's own `<alias>.form in (...)` predicate, so a query that did not filter
would hand the proxy row to the builder and these tests would fail.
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
        self.rows, self.result, self.sql = rows, [], []
        self.description = []

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params):
        self.sql.append(sql)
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
        self.description = [type("Column", (), {"name": name}) for name in columns]
        self.result = [tuple(row[name] for name in columns) for row in rows]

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


def test_every_facts_query_that_selects_figures_reads_periodic_reports_only():
    conn = _Recorder()
    statements.fetch_rows(conn, 1, ["Revenues"])
    facts._fetch(conn, 1, ["Revenues"], "USD", "quarter", None)
    facts.get_metric_for_frame(conn, "revenue", "CY2025Q1", [1, 2])
    facts.latest_common_frame(conn, "revenue", [1, 2])
    tier2.reconcile_press_release_facts(conn, cik=1)
    allowed = [_allowed_forms(sql) for sql in conn.sql]
    assert allowed == [set(facts.PERIODIC_FORMS)] * 5
