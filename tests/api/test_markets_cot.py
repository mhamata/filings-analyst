"""COT: CFTC Commitments of Traders positioning, weekly change and 3-year percentile."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timedelta, timezone

import pytest

from api.services import cot, public_data
from api.services.public_source import Fetched, SourceError

HEADER = ('"report_date_as_yyyy_mm_dd","cftc_contract_market_code","open_interest_all",'
          '"noncomm_positions_long_all","noncomm_positions_short_all"\n')
ROW = '"2026-10-06T00:00:00.000","043602","5742990","686494","1582975"\n'
RATES = {contract.code for contract in cot.GROUPS[0].contracts}
REPORT = date(2026, 10, 6)


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setattr(public_data, "is_demo", lambda: True)


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(public_data, "is_demo", lambda: False)


def sample_rows(group: str, code: str) -> list[dict[str, str]]:
    """The recorded rows for one contract, read without the service."""
    text = public_data.sample(f"cftc/{group}.csv").decode("utf-8")
    rows = [row for row in csv.DictReader(io.StringIO(text)) if row["cftc_contract_market_code"] == code]
    return sorted(rows, key=lambda row: row["report_date_as_yyyy_mm_dd"])


def weekly(values: list[int], end: date = REPORT) -> dict[date, cot.Position]:
    """A weekly series of nets ending on ``end`` (long = net, short = 0)."""
    start = end - timedelta(weeks=len(values) - 1)
    return {start + timedelta(weeks=index): cot.Position(value, 0, 10_000) for index, value in enumerate(values)}


# parse_cot_csv


def test_cftc_answer_keeps_the_published_long_short_and_open_interest():
    table = cot.parse_cot_csv(HEADER + ROW, "legacy", RATES)
    assert table["043602"][REPORT] == cot.Position(686494, 1582975, 5742990)


def test_net_is_long_minus_short():
    assert cot.Position(686494, 1582975, 5742990).net == -896481


@pytest.mark.parametrize("text", [
    HEADER.replace("noncomm_positions_long_all", "comm_positions_long_all") + ROW,      # wrong trader category
    HEADER + ROW.replace('"043602"', '"999999"'),                                      # contract not asked for
    HEADER + ROW + ROW.replace('"686494"', '"1"'),                                     # same report, other numbers
    HEADER + ROW.replace('"686494"', '"-5"'),                                          # negative position
    HEADER + ROW.replace('"686494"', '"6.5"'),                                         # not a whole number
], ids=["missing column", "unexpected contract", "conflicting repeat", "negative", "fraction"])
def test_a_malformed_cftc_answer_is_rejected(text):
    with pytest.raises(ValueError):
        cot.parse_cot_csv(text, "legacy", RATES)


def test_an_identical_repeated_row_is_accepted_once():
    assert len(cot.parse_cot_csv(HEADER + ROW + ROW, "legacy", RATES)["043602"]) == 1


# percentile_3y


def test_a_three_year_high_is_the_hundredth_percentile():
    assert cot.percentile_3y(weekly(list(range(1, 158))))[0] == 100


def test_a_three_year_low_rounds_to_the_first_percentile():
    assert cot.percentile_3y(weekly(list(range(157, 0, -1))))[0] == round(100 / 157)


def test_the_percentile_counts_readings_at_or_below_the_latest():
    # 157 readings: 78 below 50, 78 above it, then the latest, 50.
    values = list(range(-78, 0)) + list(range(1000, 1078)) + [50]
    assert cot.percentile_3y(weekly(values))[0] == round(100 * 79 / 157)


def test_readings_older_than_three_years_are_ignored():
    old_highs = [10_000] * 20
    assert cot.percentile_3y(weekly(old_highs + list(range(1, 158))))[0] == 100


def test_the_percentile_is_withheld_when_history_is_shorter_than_three_years():
    assert cot.percentile_3y(weekly(list(range(1, 105))))[0] is None


def test_the_three_year_range_and_week_count_are_reported():
    assert cot.percentile_3y(weekly(list(range(1, 158))))[1:] == (1, 157, 157)


# cot_view (demo)


def test_rates_group_lists_its_seven_contracts_on_the_latest_report(demo):
    view = cot.cot_view("rates")
    assert (view.report_date, len(view.rows)) == (REPORT, 7)


def test_ten_year_net_matches_the_recorded_report(demo):
    rows = sample_rows("rates", "043602")
    expected = int(rows[-1]["noncomm_positions_long_all"]) - int(rows[-1]["noncomm_positions_short_all"])
    row = next(row for row in cot.cot_view("rates").rows if row.code == "043602")
    assert row.net == expected


def test_weekly_change_is_the_difference_from_the_prior_report(demo):
    rows = sample_rows("rates", "043602")
    nets = [int(row["noncomm_positions_long_all"]) - int(row["noncomm_positions_short_all"]) for row in rows[-2:]]
    row = next(row for row in cot.cot_view("rates").rows if row.code == "043602")
    assert row.change_1w == nets[1] - nets[0]


def test_net_share_of_open_interest_is_rounded_to_a_tenth(demo):
    row = next(row for row in cot.cot_view("rates").rows if row.code == "043602")
    assert row.net_pct_oi == round(100 * row.net / row.open_interest, 1)


def test_commodity_groups_use_managed_money_positions(demo):
    rows = sample_rows("energy", "067651")
    expected = int(rows[-1]["m_money_positions_long_all"]) - int(rows[-1]["m_money_positions_short_all"])
    row = next(row for row in cot.cot_view("energy").rows if row.code == "067651")
    assert (row.category, row.net) == ("managed money", expected)


def test_every_recorded_contract_has_a_three_year_percentile(demo):
    rows = [row for group in cot.GROUPS for row in cot.cot_view(group.id).rows]
    assert [row.code for row in rows if row.percentile_3y is None] == []


def test_the_view_names_all_six_groups(demo):
    assert [group.id for group in cot.cot_view("fx").groups] == ["rates", "fx", "equity", "energy", "metals", "grains"]


def test_an_unknown_group_is_refused(demo):
    with pytest.raises(ValueError):
        cot.cot_view("crypto")


# cot_history


def test_history_is_the_weekly_net_position(demo):
    history = cot.cot_history("043602", "1Y")
    assert history.points[-1].date == REPORT and history.points[-1].value == -896481.0


def test_one_year_history_starts_within_the_year(demo):
    history = cot.cot_history("043602", "1Y")
    assert history.points[0].date >= date(2025, 10, 16)


def test_history_of_an_unlisted_contract_is_refused(demo):
    with pytest.raises(ValueError):
        cot.cot_history("999999", "1Y")


# live reads (fake publisher)


def fake_read(body: bytes | None, calls: list[dict] | None = None):
    def read(publisher, label, url, **kwargs):
        if calls is not None:
            calls.append({"url": url, **kwargs})
        if body is None:
            raise SourceError(f"{label} unavailable (HTTP 503)")
        return Fetched(body, datetime(2026, 10, 16, 13, 0, tzinfo=timezone.utc), "text/csv")
    return read


def test_a_group_read_asks_the_legacy_dataset_for_only_its_contracts(live, monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(cot, "read", fake_read(public_data.sample("cftc/rates.csv"), calls))
    cot.cot_view("rates", today=date(2026, 10, 16))
    where = calls[0]["params"]["$where"]
    assert "6dca-aqww" in calls[0]["url"] and all(f"'{code}'" in where for code in RATES)


def test_a_group_read_starts_thirty_seven_months_back():
    assert cot.group_start(date(2026, 10, 16)) == date(2023, 9, 1)


def test_live_view_is_current_and_unlabelled(live, monkeypatch):
    monkeypatch.setattr(cot, "read", fake_read(public_data.sample("cftc/metals.csv")))
    view = cot.cot_view("metals", today=date(2026, 10, 16))
    assert (view.provenance.is_synthetic, view.provenance.availability, view.provenance.message) == (False, "healthy", "")


def test_an_outage_with_no_good_read_shows_the_one_line_unavailable_state(live, monkeypatch):
    monkeypatch.setattr(cot, "read", fake_read(None))
    view = cot.cot_view("rates", today=date(2026, 10, 16))
    assert (view.rows, view.provenance.message) == ([], "CFTC feed unavailable")


def test_a_report_older_than_thirteen_days_is_flagged_as_quiet(live, monkeypatch):
    monkeypatch.setattr(cot, "read", fake_read(public_data.sample("cftc/fx.csv")))
    view = cot.cot_view("fx", today=date(2026, 10, 20))
    assert view.provenance.message == "No new CFTC feed data since 2026-10-06"


def test_a_changed_answer_format_is_a_safe_source_error(live, monkeypatch):
    monkeypatch.setattr(cot, "read", fake_read(b"not,a,cot,answer\n"))
    view = cot.cot_view("grains", today=date(2026, 10, 16))
    assert view.provenance.message == "CFTC feed unavailable"
