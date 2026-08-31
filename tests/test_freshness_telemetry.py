"""Offline contracts for exact SEC acceptance times and bounded SLA telemetry."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from fa.edgar_client import EdgarClient, parse_acceptance_datetime
from fa.operations import freshness_snapshot


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows


class _FreshnessConnection:
    def __init__(self, rows):
        self.rows = rows
        self.closed = False
        self.params = None

    def execute(self, statement, params):
        assert "acceptance_datetime" in statement
        assert "limit %s" in statement
        self.params = params
        return _Rows(self.rows)

    def close(self):
        self.closed = True


def test_sec_acceptance_parser_requires_a_real_timezone():
    assert parse_acceptance_datetime("2026-08-20T16:03:02.123Z") == datetime(
        2026, 8, 20, 16, 3, 2, 123000, tzinfo=timezone.utc
    )
    assert parse_acceptance_datetime("2026-08-20T12:03:02-04:00") == datetime(
        2026, 8, 20, 16, 3, 2, tzinfo=timezone.utc
    )
    assert parse_acceptance_datetime("2026-08-20T16:03:02") is None
    assert parse_acceptance_datetime("not-a-timestamp") is None
    assert parse_acceptance_datetime(None) is None


def test_iter_filings_preserves_sec_acceptance_datetime_without_network():
    client = object.__new__(EdgarClient)
    client.submissions = lambda _cik: {
        "name": "Acme Corp",
        "filings": {
            "recent": {
                "accessionNumber": ["one", "two"],
                "form": ["10-Q", "10-Q"],
                "filingDate": ["2026-08-20", "2026-05-20"],
                "acceptanceDateTime": ["2026-08-20T20:15:00.000Z", ""],
                "reportDate": ["2026-06-30", "2026-03-31"],
                "primaryDocument": ["one.htm", "two.htm"],
                "items": ["", ""],
                "isXBRL": [1, 1],
            }
        },
    }

    filings = list(client.iter_filings(42, {"10-Q"}))

    assert filings[0]["acceptance_datetime"] == datetime(
        2026, 8, 20, 20, 15, tzinfo=timezone.utc
    )
    assert filings[1]["acceptance_datetime"] is None


def test_freshness_snapshot_enforces_each_form_sla_and_keeps_missing_unmeasured():
    accepted = datetime(2026, 8, 20, 12, tzinfo=timezone.utc)
    rows = [
        ("8-K", accepted, accepted + timedelta(minutes=60)),
        ("8-K/A", accepted, accepted + timedelta(minutes=61)),
        ("8-K", None, accepted + timedelta(minutes=10)),
        ("10-Q", accepted, accepted + timedelta(hours=25)),
        ("10-K/A", accepted, accepted + timedelta(hours=23)),
        ("10-K", accepted, accepted - timedelta(minutes=1)),
    ]
    connection = _FreshnessConnection(rows)

    result = freshness_snapshot(lambda: connection, lookback_days=14, limit=25)

    assert result.status == "breached"
    assert (
        result.filings_considered,
        result.measured,
        result.within_sla,
        result.breached,
        result.unmeasured,
    ) == (6, 4, 2, 2, 2)
    assert connection.params == (14, 25)
    assert connection.closed is True
    eight_k, periodic = result.forms
    assert (eight_k.form_group, eight_k.target_minutes, eight_k.breached) == (
        "8-K", 60, 1
    )
    assert (
        periodic.form_group,
        periodic.target_minutes,
        periodic.compliance_percent,
    ) == ("10-Q/10-K", 1440, 50.0)


def test_freshness_snapshot_reports_an_unmeasured_window_honestly():
    now = datetime(2026, 8, 20, 12, tzinfo=timezone.utc)
    connection = _FreshnessConnection([("10-Q", None, now)])

    result = freshness_snapshot(lambda: connection)

    assert result.status == "unmeasured"
    assert result.measured == 0
    assert result.unmeasured == 1


@pytest.mark.parametrize(
    ("lookback_days", "limit"),
    [(0, 10), (366, 10), (30, 0), (30, 1001)],
)
def test_freshness_snapshot_rejects_unbounded_operator_queries(
    lookback_days, limit
):
    with pytest.raises(ValueError):
        freshness_snapshot(lambda: None, lookback_days=lookback_days, limit=limit)
