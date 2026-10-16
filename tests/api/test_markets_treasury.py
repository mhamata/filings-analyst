"""GC: Treasury par yield curve and auctions, against the recorded samples.

Hand-checked values (api/markets_samples/treasury/par_2026.csv, par_2025.csv):
2026-10-15 10Y 5.10, 2Y 4.77; 2026-10-14 10Y 5.19; the 1W, 1M and 1Y
references 2026-10-08, 2026-09-15 and 2025-10-15 are all trading days.
"""
from __future__ import annotations

import copy
import json
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from api import runtime
from api.services import public_data, treasury_curve
from api.services.public_source import Fetched, SourceError

TODAY = date(2026, 10, 16)
HEADER = 'Date,"1 Mo","1.5 Month","2 Mo","3 Mo","4 Mo","6 Mo","1 Yr","2 Yr","3 Yr","5 Yr","7 Yr","10 Yr","20 Yr","30 Yr"'
GOOD_ROW = "10/15/2026,4.17,4.15,4.19,4.28,4.35,4.35,4.49,4.77,4.85,4.91,5.00,5.10,5.48,5.43"


def par_text(year: int) -> str:
    return public_data.sample(f"treasury/par_{year}.csv").decode("utf-8")


def serve_par(failing_years: frozenset[int] = frozenset()):
    """A fake ``read`` that serves the yearly sample named by the request."""
    def read(publisher, label, url, *, params=None, **kwargs):
        year = int(params["field_tdr_date_value"])
        assert url.endswith(f"/{year}/all")
        if year in failing_years:
            raise SourceError(f"{label} unavailable (HTTP 503)")
        body = public_data.sample(f"treasury/par_{year}.csv")
        if body is None:
            raise SourceError(f"{label} unavailable (HTTP 404)")
        return Fetched(body, datetime(2026, 10, 16, 12, tzinfo=timezone.utc), "text/csv")
    return read


@pytest.fixture
def live_curve(monkeypatch):
    monkeypatch.setattr(public_data, "is_demo", lambda: False)
    monkeypatch.setattr(treasury_curve, "read", serve_par())
    return treasury_curve.curve_view(today=TODAY)


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setattr(public_data, "is_demo", lambda: True)


# parse_par_csv


def test_par_file_rows_are_keyed_by_date_with_decimal_yields():
    rows = treasury_curve.parse_par_csv(par_text(2026), 2026)
    assert rows[date(2026, 10, 15)]["10Y"] == Decimal("5.10")


def test_par_file_carries_the_two_year_yield_of_the_hand_checked_row():
    rows = treasury_curve.parse_par_csv(par_text(2026), 2026)
    assert rows[date(2026, 10, 15)]["2Y"] == Decimal("4.77")


def test_a_blank_cell_is_kept_out_of_the_row():
    rows = treasury_curve.parse_par_csv(par_text(2025), 2025)
    early = rows[date(2025, 1, 2)]
    assert "1.5M" not in early and early["1M"] == Decimal("4.45")


@pytest.mark.parametrize("text", [
    "Day" + HEADER[4:] + "\n" + GOOD_ROW,                                   # wrong header
    HEADER + "\n" + GOOD_ROW.replace("/2026", "/2025"),                     # another year
    HEADER + "\n" + GOOD_ROW + "\n" + GOOD_ROW,                             # repeated date
    HEADER + "\n" + GOOD_ROW.replace(",5.10,", ",abc,"),                    # not a number
    HEADER + "\n" + GOOD_ROW.replace(",5.10,", ",31.00,"),                  # above 30
    HEADER + "\n" + GOOD_ROW.replace(",5.10,", ",-5.01,"),                  # below -5
], ids=["wrong header", "other year", "repeated date", "non-numeric", "above range", "below range"])
def test_a_malformed_par_file_is_rejected_whole(text):
    with pytest.raises(ValueError):
        treasury_curve.parse_par_csv(text, 2026)


# reference_dates


def test_reference_dates_pick_the_nearest_observation_on_or_before_each_target():
    dates = [date(2025, 7, 9), date(2025, 7, 11), date(2026, 6, 9), date(2026, 6, 11), date(2026, 7, 2),
             date(2026, 7, 6), date(2026, 7, 7), date(2026, 7, 8), date(2026, 7, 9), date(2026, 7, 10)]
    # 1W target 2026-07-03 is a holiday; 1M target 2026-06-10 and 1Y target 2025-07-10 have no row.
    assert treasury_curve.reference_dates(dates) == {
        "today": date(2026, 7, 10), "1D": date(2026, 7, 9), "1W": date(2026, 7, 2),
        "1M": date(2026, 6, 9), "1Y": date(2025, 7, 9)}


def test_months_back_clamps_to_the_end_of_a_shorter_month():
    assert public_data.months_back(date(2026, 3, 31), 1) == date(2026, 2, 28)


def test_one_month_reference_from_a_month_end_uses_the_clamped_target():
    dates = [date(2026, 2, 27), date(2026, 2, 28), date(2026, 3, 2), date(2026, 3, 30), date(2026, 3, 31)]
    assert treasury_curve.reference_dates(dates)["1M"] == date(2026, 2, 28)


# curve_view (live, patched reader)


def test_curve_lists_every_tenor_from_1m_to_30y(live_curve):
    assert [row.tenor for row in live_curve.tenors] == [key for key, _, _ in treasury_curve.TENORS]


def test_ten_year_one_day_change_is_minus_nine_bp(live_curve):
    ten = next(row for row in live_curve.tenors if row.tenor == "10Y")
    assert ten.change_1d_bp == -9.0  # (5.10 - 5.19) x 100


def test_two_ten_spread_is_thirty_three_bp(live_curve):
    spread = next(row for row in live_curve.spreads if row.id == "2s10s")
    assert spread.value_bp == 33.0  # (5.10 - 4.77) x 100


def test_curve_snapshots_name_their_reference_dates(live_curve):
    assert {curve.label: curve.date for curve in live_curve.curves} == {
        "Today": date(2026, 10, 15), "1W": date(2026, 10, 8), "1M": date(2026, 9, 15), "1Y": date(2025, 10, 15)}


def test_live_curve_is_healthy_and_not_synthetic(live_curve):
    assert (live_curve.provenance.availability, live_curve.provenance.is_synthetic) == (
        runtime.Availability.HEALTHY, False)


def test_a_failing_previous_year_withdraws_the_whole_curve(monkeypatch):
    monkeypatch.setattr(public_data, "is_demo", lambda: False)
    monkeypatch.setattr(treasury_curve, "read", serve_par(frozenset({2025})))
    view = treasury_curve.curve_view(today=TODAY)
    assert (view.curves, view.tenors, view.spreads) == ([], [], [])


def test_a_failing_previous_year_marks_the_curve_unavailable(monkeypatch):
    monkeypatch.setattr(public_data, "is_demo", lambda: False)
    monkeypatch.setattr(treasury_curve, "read", serve_par(frozenset({2025})))
    view = treasury_curve.curve_view(today=TODAY)
    assert view.provenance.availability is runtime.Availability.UNAVAILABLE


# history_view (demo samples)


def test_spread_history_is_in_basis_points(demo):
    history = treasury_curve.history_view("2s10s", "1Y")
    assert history.units == "bp"


def test_spread_history_values_are_hand_checkable(demo):
    history = treasury_curve.history_view("2s10s", "1Y")
    assert (history.points[-1].date, history.points[-1].value) == (date(2026, 10, 15), 33.0)


def test_spread_history_for_one_year_starts_after_the_range_start(demo):
    history = treasury_curve.history_view("2s10s", "1Y")
    assert history.points[0].date >= date(2025, 10, 16) and history.sampling is None


def test_max_history_is_weekly_sampled_and_says_so(demo):
    history = treasury_curve.history_view("10Y", "MAX")
    weeks = [point.date.isocalendar()[:2] for point in history.points]
    assert history.sampling and "weekly" in history.sampling and len(weeks) == len(set(weeks))


def test_unknown_history_series_is_refused():
    with pytest.raises(ValueError):
        treasury_curve.history_view("BAD", "1Y")


# Auctions


def auctions_payload() -> dict:
    return json.loads(public_data.sample("treasury/auctions.json"))


def test_auctions_without_bid_to_cover_are_skipped():
    payload = auctions_payload()
    announced = copy.deepcopy(payload["data"][0])
    announced.update(auction_date="2026-10-20", cusip="ANNOUNCED1", bid_to_cover_ratio="null")
    payload["data"].append(announced)
    rows = treasury_curve.parse_auctions(payload)
    assert "ANNOUNCED1" not in {row.cusip for row in rows}


def test_bills_report_the_investment_rate():
    rows = treasury_curve.parse_auctions(auctions_payload())
    bill = next(row for row in rows if row.cusip == "912797WF0")
    assert (bill.rate_kind, bill.rate_pct) == ("investment rate", 4.132)


def test_notes_report_the_high_yield():
    rows = treasury_curve.parse_auctions(auctions_payload())
    note = next(row for row in rows if row.cusip == "91282CRF0")
    assert (note.rate_kind, note.rate_pct) == ("high yield", 5.3)


def test_auctions_are_sorted_newest_first():
    dates = [row.auction_date for row in treasury_curve.parse_auctions(auctions_payload())]
    assert dates == sorted(dates, reverse=True) and dates[0] == date(2026, 10, 15)


def test_auctions_are_capped_at_thirty_rows():
    assert len(auctions_payload()["data"]) == 60
    assert len(treasury_curve.parse_auctions(auctions_payload())) == 30
