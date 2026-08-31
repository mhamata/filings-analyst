"""Set-wise Tier 2 reconciliation against the disposable database."""
from __future__ import annotations

import os
from datetime import date
from decimal import Decimal
from urllib.parse import urlparse

import psycopg
import pytest

from fa.tier2 import reconcile_press_release_facts


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.integration


def _disposable_database_url() -> str:
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    database_name = urlparse(TEST_DATABASE_URL).path.removeprefix("/")
    if database_name != "filings_analyst_test":
        pytest.fail("Tier 2 integration tests require filings_analyst_test")
    return TEST_DATABASE_URL


def test_reconciliation_updates_confirmed_conflict_and_awaiting_rows_set_wise():
    cik = 987_654_321
    accession = "0009876543-26-000001"
    with psycopg.connect(_disposable_database_url()) as connection:
        try:
            connection.execute(
                "insert into companies (cik, ticker, name) values (%s, 'T2TEST', 'Tier Two Test')",
                (cik,),
            )
            connection.execute(
                """insert into filings
                       (accession, cik, form, filing_date, primary_doc)
                   values (%s, %s, '8-K', '2026-08-01', 'release.htm')""",
                (accession, cik),
            )
            tier1_id = connection.execute(
                """insert into facts
                       (cik, taxonomy, concept, unit, val, start_date, end_date,
                        filed, accession)
                   values (%s, 'us-gaap', 'Revenues', 'USD', 100,
                           '2026-04-01', '2026-06-30', '2026-08-01', %s)
                   returning id""",
                (cik, accession),
            ).fetchone()[0]
            # A YTD value with the same end date must never reconcile a
            # press-release quarter merely because it was filed later.
            connection.execute(
                """insert into facts
                       (cik, taxonomy, concept, unit, val, start_date, end_date,
                        filed, accession)
                   values (%s, 'us-gaap', 'Revenues', 'USD', 190,
                           '2026-01-01', '2026-06-30', '2026-08-02',
                           '0009876543-26-000002')""",
                (cik,),
            )
            for period, value in (
                (date(2026, 6, 30), Decimal("100.5")),
                (date(2026, 6, 30), Decimal("101")),
                (date(2026, 3, 31), Decimal("90")),
            ):
                connection.execute(
                    """insert into pr_facts
                           (cik, accession, metric, period_label, end_date,
                            val, unit, confidence)
                       values (%s, %s, 'revenue', %s, %s, %s, 'USD', 0.9)""",
                    (
                        cik,
                        accession,
                        f"quarter ended {period.isoformat()}",
                        period,
                        value,
                    ),
                )
            connection.commit()

            result = reconcile_press_release_facts(
                connection, cik=cik, tolerance=Decimal("0.005")
            )
            rows = connection.execute(
                """select reconciliation_status, reconciled_fact_id
                   from pr_facts where cik = %s order by val""",
                (cik,),
            ).fetchall()

            assert result == {
                "confirmed": 1,
                "conflict": 1,
                "awaiting_tier1": 1,
            }
            assert rows == [
                ("awaiting_tier1", None),
                ("superseded_confirmed", tier1_id),
                ("superseded_conflict", tier1_id),
            ]
        finally:
            connection.execute("delete from pr_facts where cik = %s", (cik,))
            connection.execute("delete from facts where cik = %s", (cik,))
            connection.execute("delete from filings where cik = %s", (cik,))
            connection.execute("delete from companies where cik = %s", (cik,))
            connection.commit()


def test_reconciliation_leaves_multiple_period_compatible_values_awaiting():
    cik = 987_654_322
    accession = "0009876543-26-000010"
    with psycopg.connect(_disposable_database_url()) as connection:
        try:
            connection.execute(
                "insert into companies (cik, ticker, name) values (%s, 'T2AMB', 'Tier Two Ambiguous')",
                (cik,),
            )
            connection.execute(
                """insert into filings
                       (accession, cik, form, filing_date, primary_doc)
                   values (%s, %s, '8-K', '2026-08-01', 'release.htm')""",
                (accession, cik),
            )
            for concept, value, fact_accession in (
                ("Revenues", 100, "fact-a"),
                ("SalesRevenueNet", 110, "fact-b"),
            ):
                connection.execute(
                    """insert into facts
                           (cik, taxonomy, concept, unit, val, start_date,
                            end_date, filed, accession)
                       values (%s, 'us-gaap', %s, 'USD', %s, '2026-04-01',
                               '2026-06-30', '2026-08-01', %s)""",
                    (cik, concept, value, fact_accession),
                )
            connection.execute(
                """insert into pr_facts
                       (cik, accession, metric, period_label, end_date,
                        val, unit, confidence)
                   values (%s, %s, 'revenue', 'quarter ended 2026-06-30',
                           '2026-06-30', 100, 'USD', 0.9)""",
                (cik, accession),
            )
            connection.commit()

            result = reconcile_press_release_facts(connection, cik=cik)
            status = connection.execute(
                "select reconciliation_status from pr_facts where cik = %s",
                (cik,),
            ).fetchone()[0]

            assert result == {
                "confirmed": 0,
                "conflict": 0,
                "awaiting_tier1": 1,
            }
            assert status == "awaiting_tier1"
        finally:
            connection.execute("delete from pr_facts where cik = %s", (cik,))
            connection.execute("delete from facts where cik = %s", (cik,))
            connection.execute("delete from filings where cik = %s", (cik,))
            connection.execute("delete from companies where cik = %s", (cik,))
            connection.commit()
