"""NRG: EIA weekly petroleum stocks and production against their 5-year range."""
from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta, timezone

import pytest

from api.services import energy, public_cache, public_data
from api.services.public_source import Fetched, SourceError

WEEK = date(2026, 10, 9)
CRUDE = energy.SPECS[0]
PRODUCTION = energy.SPECS[3]


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setattr(public_data, "is_demo", lambda: True)


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(public_data, "is_demo", lambda: False)
    monkeypatch.setenv("EIA_API_KEY", "test-key-123")


def answer(*rows: dict, total: int | None = None) -> dict:
    return {"response": {"total": len(rows) if total is None else total, "data": list(rows)}}


def crude_row(period: str = "2026-10-09", value: str | None = "415577", units: str = "MBBL") -> dict:
    return {"period": period, "series": "WCESTUS1", "value": value, "units": units}


def sample_values(name: str, series: str) -> dict[date, float]:
    """Recorded EIA values for one series, read without the service."""
    rows = json.loads(public_data.sample(f"eia/{name}"))["response"]["data"]
    return {date.fromisoformat(row["period"]): float(row["value"]) for row in rows if row["series"] == series}


def weekly(values_by_year: dict[int, float], week: date = WEEK) -> dict[date, float]:
    """One value on the same Friday-ish week of each given year."""
    return {energy.years_back(week, week.year - year) + timedelta(days=(week.year - year) % 3): value
            for year, value in values_by_year.items()}


# parse_eia


def test_stocks_arrive_in_thousand_barrels_and_are_shown_in_million():
    assert energy.parse_eia(answer(crude_row()), [CRUDE])["WCESTUS1"][WEEK] == 415.577


def test_production_stays_in_thousand_barrels_per_day():
    row = {"period": "2026-10-09", "series": "WCRFPUS2", "value": "13679", "units": "MBBL/D"}
    assert energy.parse_eia(answer(row), [PRODUCTION])["WCRFPUS2"][WEEK] == 13679.0


def test_a_withheld_week_is_skipped():
    assert energy.parse_eia(answer(crude_row(value=None)), [CRUDE])["WCESTUS1"] == {}


@pytest.mark.parametrize("payload", [
    answer({**crude_row(), "series": "WCSSTUS1"}),                    # a series not asked for
    answer(crude_row(units="MMBBL")),                                  # units changed
    answer(crude_row(), total=2),                                      # cut short by the row cap
    answer(crude_row(value="-1")),                                     # negative
    answer(crude_row(), crude_row(value="1")),                         # repeated week, other number
], ids=["unexpected series", "units changed", "cut short", "negative", "conflicting repeat"])
def test_a_malformed_eia_answer_is_rejected(payload):
    with pytest.raises(ValueError):
        energy.parse_eia(payload, [CRUDE])


# five_year_band


def test_the_band_is_the_low_high_and_average_of_the_five_prior_years():
    series = weekly({2021: 10.0, 2022: 20.0, 2023: 30.0, 2024: 40.0, 2025: 50.0, 2026: 99.0})
    assert energy.five_year_band(series, WEEK) == (10.0, 50.0, 30.0)


def test_the_current_year_is_not_in_its_own_band():
    series = weekly({2021: 1.0, 2022: 1.0, 2023: 1.0, 2024: 1.0, 2025: 1.0, 2026: 1000.0})
    assert energy.five_year_band(series, WEEK)[1] == 1.0


def test_a_missing_prior_year_withholds_the_band():
    series = weekly({2022: 20.0, 2023: 30.0, 2024: 40.0, 2025: 50.0, 2026: 99.0})
    assert energy.five_year_band(series, WEEK) is None


def test_a_week_more_than_three_days_off_does_not_count_as_the_same_week():
    series = weekly({2021: 10.0, 2022: 20.0, 2023: 30.0, 2024: 40.0, 2026: 99.0})
    series[energy.years_back(WEEK, 1) + timedelta(days=4)] = 50.0
    assert energy.five_year_band(series, WEEK) is None


def test_twenty_ninth_of_february_steps_back_to_the_twenty_eighth():
    assert energy.years_back(date(2024, 2, 29), 1) == date(2023, 2, 28)


# energy_view (demo)


def test_crude_stocks_show_the_recorded_week_in_million_barrels(demo):
    row = energy.energy_view().rows[0]
    assert (row.id, row.week_ending, row.value, row.units) == ("crude", WEEK, 415.577, "M bbl")


def test_weekly_change_is_the_difference_from_the_prior_week(demo):
    values = sample_values("stocks.json", "WCESTUS1")
    expected = round((values[WEEK] - values[WEEK - timedelta(days=7)]) / 1000, 3)
    assert energy.energy_view().rows[0].change_1w == expected


def test_five_year_average_uses_the_same_week_of_2021_to_2025(demo):
    values = sample_values("stocks.json", "WCESTUS1")
    same_weeks = [date(2025, 10, 10), date(2024, 10, 11), date(2023, 10, 6), date(2022, 10, 7), date(2021, 10, 8)]
    row = energy.energy_view().rows[0]
    assert (row.avg_5y, row.range_years) == (round(sum(values[day] for day in same_weeks) / 5000, 3), "2021–2025")


def test_the_gap_to_the_five_year_average_is_a_percentage(demo):
    row = energy.energy_view().rows[0]
    assert row.vs_avg_pct == round((row.value / row.avg_5y - 1) * 100, 1)


def test_production_row_is_in_thousand_barrels_per_day(demo):
    row = energy.energy_view().rows[3]
    assert (row.id, row.units, row.value) == ("production", "K b/d", 13679.0)


def test_the_view_cites_the_eia_release_of_the_week(demo):
    view = energy.energy_view()
    assert (view.release_date, view.provenance.sources[0].notices) == (
        date(2026, 10, 15), ["Source: U.S. Energy Information Administration (Oct 15, 2026)."])


def test_no_spot_price_is_served_while_gate_g25_is_open(demo):
    assert [row.series for row in energy.energy_view().rows] == ["WCESTUS1", "WGTSTUS1", "WDISTUS1", "WCRFPUS2"]


# match_release


def test_a_release_six_days_after_the_week_is_that_weeks_release():
    assert energy.match_release(WEEK, date(2026, 10, 15)) == (date(2026, 10, 15), None)


def test_a_release_two_weeks_after_the_week_means_the_answer_is_old():
    assert energy.match_release(date(2026, 10, 2), date(2026, 10, 15)) == (None, date(2026, 10, 15))


def test_a_page_older_than_the_data_gives_no_release_date():
    assert energy.match_release(WEEK, date(2026, 10, 8)) == (None, None)


# energy_history


def test_one_year_history_carries_the_band_at_each_week(demo):
    points = energy.energy_history("crude", "1Y").points
    assert len(points) == 52 and all(point.avg is not None for point in points)


def test_history_of_an_unknown_series_is_refused(demo):
    with pytest.raises(ValueError):
        energy.energy_history("wti", "1Y")


# live reads (fake publisher)


def fake_read(calls: list[dict], fail: dict[str, list[str]] | None = None, release: bytes | None = None):
    """Serve the recorded samples; ``fail`` maps a URL fragment to errors to raise first."""
    pending = {key: list(errors) for key, errors in (fail or {}).items()}

    def read(publisher, label, url, **kwargs):
        calls.append({"url": url, **kwargs})
        for fragment, errors in pending.items():
            if fragment in url and errors:
                raise SourceError(errors.pop(0))
        if url == energy.RELEASE_URL:
            body = release if release is not None else public_data.sample("eia/release.html")
        else:
            body = public_data.sample("eia/stocks.json" if energy.STOCKS_ROUTE in url else "eia/production.json")
        return Fetched(body, datetime(2026, 10, 16, 13, 0, tzinfo=timezone.utc), None)
    return read


def test_the_key_travels_in_params_and_never_in_the_url(live, monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(energy, "read", fake_read(calls))
    energy.energy_view(today=date(2026, 10, 16))
    api_calls = [call for call in calls if "api.eia.gov" in call["url"]]
    assert all(call["params"]["api_key"] == "test-key-123" and "test-key" not in call["url"] for call in api_calls)


def test_the_row_cap_changes_every_hour_and_stays_above_any_series_length():
    noon = datetime(2026, 10, 16, 12, tzinfo=timezone.utc)
    lengths = {energy.hourly_length(noon + timedelta(hours=hour)) for hour in range(3)}
    assert len(lengths) == 3 and min(int(length) for length in lengths) >= 4000


def test_a_timeout_is_retried_once(live, monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(energy, "read", fake_read(calls, fail={energy.STOCKS_ROUTE: ["EIA feed could not be reached (ReadTimeout)"]}))
    energy.fetch(energy.STOCKS_ROUTE, list(energy.SPECS[:3]), date(2020, 1, 1))
    assert len(calls) == 2


def test_a_refused_request_is_not_retried(live, monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(energy, "read", fake_read(calls, fail={energy.STOCKS_ROUTE: ["EIA feed unavailable (HTTP 403)"]}))
    with pytest.raises(SourceError):
        energy.fetch(energy.STOCKS_ROUTE, list(energy.SPECS[:3]), date(2020, 1, 1))
    assert len(calls) == 1


def test_the_six_year_query_is_stable_and_the_six_week_query_changes_hourly(live, monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(energy, "read", fake_read(calls))
    energy.energy_view(today=date(2026, 10, 16))
    lengths = {call["params"]["start"]: call["params"]["length"] for call in calls if energy.STOCKS_ROUTE in call["url"]}
    assert lengths["2020-01-01"] == "5000" and lengths["2026-09-04"] == energy.hourly_length(datetime.now(timezone.utc))


def test_the_six_week_read_wins_over_the_six_year_read_for_the_same_week():
    long = energy._Read({"WCESTUS1": {WEEK: 400.0, WEEK - timedelta(days=7): 410.0}}, datetime(2026, 10, 16))
    recent = energy._Read({"WCESTUS1": {WEEK: 415.577}}, datetime(2026, 10, 16))
    table = energy.merged(public_cache.Outcome(long, 0.0, False, None), public_cache.Outcome(recent, 0.0, False, None))
    assert table["WCESTUS1"] == {WEEK - timedelta(days=7): 410.0, WEEK: 415.577}


def test_a_failed_six_week_read_keeps_the_six_year_table_with_its_reason(live, monkeypatch):
    real = fake_read([])

    def read(publisher, label, url, **kwargs):
        if kwargs.get("params", {}).get("length", "5000") != "5000":
            raise SourceError("EIA feed answered too slowly")
        return real(publisher, label, url, **kwargs)
    monkeypatch.setattr(energy, "read", read)
    view = energy.energy_view(today=date(2026, 10, 16))
    assert (view.rows[0].value, view.provenance.message) == (415.577, "EIA feed answered too slowly")


def test_without_a_key_the_window_shows_the_one_line_unavailable_state(live, monkeypatch):
    monkeypatch.delenv("EIA_API_KEY")
    monkeypatch.setattr(energy, "read", fake_read([]))
    view = energy.energy_view(today=date(2026, 10, 16))
    assert (view.rows, view.provenance.message) == ([], "EIA feed unavailable")


def test_an_answer_older_than_the_latest_release_is_flagged(live, monkeypatch):
    page = b"<p>Release Date: 10/22/2026</p><p>Next Release Date: 10/28/2026</p>"
    monkeypatch.setattr(energy, "read", fake_read([], release=page))
    view = energy.energy_view(today=date(2026, 10, 22))
    assert (view.release_date, view.provenance.message) == (None, "EIA answer predates its 2026-10-22 release")


def test_an_unreadable_release_page_leaves_the_data_and_drops_the_date(live, monkeypatch):
    monkeypatch.setattr(energy, "read", fake_read([], fail={"dnav": ["EIA feed answered too slowly"]}))
    view = energy.energy_view(today=date(2026, 10, 16))
    assert (view.week_ending, view.release_date, view.provenance.message) == (WEEK, None, "")


def test_the_table_does_not_wait_for_a_slow_release_page_and_the_next_request_has_its_date(live, monkeypatch):
    serve = fake_read([])

    def read(publisher, label, url, **kwargs):
        if url == energy.RELEASE_URL:
            time.sleep(0.3)
        return serve(publisher, label, url, **kwargs)
    monkeypatch.setattr(energy, "read", read)
    monkeypatch.setattr(energy, "RELEASE_WAIT_SECONDS", 0.05)
    first = energy.energy_view(today=date(2026, 10, 16)).release_date
    energy._page_reader.submit(lambda: None).result()  # the page read finishes in the background
    assert (first, energy.energy_view(today=date(2026, 10, 16)).release_date) == (None, date(2026, 10, 15))


def test_the_release_page_uses_its_own_connection_slots(live, monkeypatch):
    seen: list[str] = []
    serve = fake_read([])

    def read(publisher, label, url, **kwargs):
        seen.append(f"{publisher} {'page' if url == energy.RELEASE_URL else 'api'}")
        return serve(publisher, label, url, **kwargs)
    monkeypatch.setattr(energy, "read", read)
    energy.energy_view(today=date(2026, 10, 16))
    assert sorted(set(seen)) == ["eia api", "eia-web page"]


def test_the_release_page_is_allowed_fifteen_seconds_off_the_request_path(live, monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(energy, "read", fake_read(calls))
    energy.energy_view(today=date(2026, 10, 16))
    page = next(call for call in calls if call["url"] == energy.RELEASE_URL)
    assert (page["read_timeout"], page["deadline"]) == (15, 20)


def test_the_release_page_line_is_read_not_the_next_release():
    assert energy.parse_release("Release Date: 10/15/2026 ... Next Release Date: 10/21/2026") == date(2026, 10, 15)
