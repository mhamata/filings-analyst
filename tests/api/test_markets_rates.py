"""ECST: NY Fed, Federal Reserve Board and BLS tiles, against the recorded samples."""
from __future__ import annotations

import copy
import json
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from api import runtime
from api.services import macro_rates, public_data
from api.services.public_source import Fetched, SourceError

BOARD_HEADER = ('"Series Description","Prime"\n"Unit:","Percent"\n"Multiplier:","1"\n"Currency:","NA"\n'
                '"Unique Identifier: ","H15/H15/RIFSPBLP_N.WW"\n"Time Period","RIFSPBLP_N.WW"\n')
TILE_IDS = ["effr", "target", "sofr", "prime", "m2", "cpi", "core-cpi", "unemployment", "payrolls"]


def sample_json(relative: str) -> dict:
    return json.loads(public_data.sample(relative))


def sample_text(relative: str) -> str:
    return public_data.sample(relative).decode("utf-8")


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setattr(public_data, "is_demo", lambda: True)


# NY Fed


def test_nyfed_rates_are_parsed_by_effective_date():
    observed, _ = macro_rates.parse_nyfed(sample_json("nyfed/effr_last.json"), "effr")
    assert observed[-1] == (date(2026, 10, 14), Decimal("3.88"))


def test_nyfed_effr_rows_carry_the_target_range():
    _, target = macro_rates.parse_nyfed(sample_json("nyfed/effr_last.json"), "effr")
    assert target[-1] == (date(2026, 10, 14), Decimal("3.75"), Decimal("4.00"))


def test_nyfed_rejects_a_row_of_another_rate_type():
    with pytest.raises(ValueError):
        macro_rates.parse_nyfed(sample_json("nyfed/effr_last.json"), "sofr")


# Federal Reserve Board


def test_board_weekly_package_yields_the_prime_rate_column():
    observed = macro_rates.parse_board_csv(sample_text("fedboard/h15_weekly.csv"), "RIFSPBLP_N.WW")
    assert (observed[0], observed[-1]) == ((date(2000, 1, 5), Decimal("8.50")), (date(2026, 10, 14), Decimal("7.00")))


def test_board_monthly_stamps_become_the_first_of_the_month():
    observed = macro_rates.parse_board_csv(sample_text("fedboard/h6_monthly.csv"), "M2.M")
    assert observed[0] == (date(2000, 1, 1), Decimal("4666.1"))


def test_board_package_without_the_identifier_is_rejected():
    with pytest.raises(ValueError):
        macro_rates.parse_board_csv(sample_text("fedboard/h15_weekly.csv"), "NOPE.WW")


def test_board_package_skips_no_data_cells():
    observed = macro_rates.parse_board_csv(BOARD_HEADER + "2026-10-07,ND\n2026-10-14,7.00\n", "RIFSPBLP_N.WW")
    assert observed == [(date(2026, 10, 14), Decimal("7.00"))]


# BLS


def test_bls_answer_yields_the_four_series():
    series, _ = macro_rates.parse_bls(sample_json("bls/timeseries.json"))
    assert set(series) == set(macro_rates.BLS_SERIES)


def test_bls_annual_average_rows_are_dropped():
    payload = sample_json("bls/timeseries.json")
    block = payload["Results"]["series"][0]
    block["data"].insert(0, {"year": "2025", "period": "M13", "periodName": "Annual", "value": "999.0", "footnotes": [{}]})
    series, _ = macro_rates.parse_bls(payload)
    assert Decimal("999.0") not in {value for _, value in series[block["seriesID"]]}


def test_bls_preliminary_footnotes_are_flagged():
    _, preliminary = macro_rates.parse_bls(sample_json("bls/timeseries.json"))
    assert date(2026, 9, 1) in preliminary["CES0000000001"]


def test_bls_answer_with_a_failed_status_is_rejected():
    payload = sample_json("bls/timeseries.json")
    payload["status"] = "REQUEST_NOT_PROCESSED"
    with pytest.raises(ValueError):
        macro_rates.parse_bls(payload)


def test_bls_answer_missing_a_series_is_rejected():
    payload = sample_json("bls/timeseries.json")
    payload["Results"]["series"] = payload["Results"]["series"][1:]
    with pytest.raises(ValueError):
        macro_rates.parse_bls(payload)


# Derived series


def test_yoy_is_the_twelve_month_percent_change():
    observed = [(date(2025, 9, 1), Decimal("100.0")), (date(2026, 9, 1), Decimal("103.7"))]
    assert macro_rates.yoy(observed) == [(date(2026, 9, 1), Decimal("3.7"))]


def test_yoy_skips_a_month_without_a_year_earlier_value():
    observed = [(date(2025, 8, 1), Decimal("100.0")), (date(2026, 9, 1), Decimal("103.7"))]
    assert macro_rates.yoy(observed) == []


def test_yoy_rounds_half_up_to_one_decimal():
    observed = [(date(2025, 9, 1), Decimal("100")), (date(2026, 9, 1), Decimal("100.25"))]
    assert macro_rates.yoy(observed)[0][1] == Decimal("0.3")


def test_monthly_change_skips_non_consecutive_months():
    observed = [(date(2026, 1, 1), Decimal(100)), (date(2026, 2, 1), Decimal(110)), (date(2026, 4, 1), Decimal(130))]
    assert macro_rates.monthly_change(observed) == [(date(2026, 2, 1), Decimal(10))]


# rates_view (demo)


def test_demo_rates_view_returns_the_nine_tiles_in_order(demo):
    assert [tile.id for tile in macro_rates.rates_view().tiles] == TILE_IDS


def test_target_tile_shows_a_range_below_its_upper_bound(demo):
    target = next(tile for tile in macro_rates.rates_view().tiles if tile.id == "target")
    assert target.value_low is not None and target.value_low < target.value


def test_target_tile_change_is_the_last_move_of_the_range(demo):
    target = next(tile for tile in macro_rates.rates_view().tiles if tile.id == "target")
    assert target.change_basis.startswith(("move on", "unchanged"))


def test_payrolls_tile_is_in_thousands(demo):
    payrolls = next(tile for tile in macro_rates.rates_view().tiles if tile.id == "payrolls")
    assert payrolls.units == "K"


# rates_view (live, BLS failing)


def bls_down_read(publisher, label, url, *, params=None, json_body=None, **kwargs):
    retrieved = datetime(2026, 10, 16, 12, tzinfo=timezone.utc)
    if publisher == "bls":
        raise SourceError(f"{label} unavailable (HTTP 503)")
    if publisher == "nyfed":
        rate = "sofr" if "/sofr/" in url else "effr"
        return Fetched(public_data.sample(f"nyfed/{rate}_last.json"), retrieved, "application/json")
    if publisher == "fedboard":
        name = {"H15": "h15_weekly.csv", "H6": "h6_monthly.csv"}[params["rel"]]
        return Fetched(public_data.sample(f"fedboard/{name}"), retrieved, "text/csv")
    raise AssertionError(f"unexpected publisher {publisher}")


@pytest.fixture
def bls_down(monkeypatch):
    monkeypatch.setattr(public_data, "is_demo", lambda: False)
    monkeypatch.setattr(macro_rates, "read", bls_down_read)
    return macro_rates.rates_view(today=date(2026, 10, 16))


def test_bls_tiles_are_unavailable_when_bls_fails_with_nothing_cached(bls_down):
    bls_tiles = [tile for tile in bls_down.tiles if tile.publisher == "BLS"]
    assert [(tile.availability, tile.message) for tile in bls_tiles] == [
        (runtime.Availability.UNAVAILABLE, "BLS feed unavailable")] * 4


def test_nyfed_and_board_tiles_stay_healthy_when_bls_fails(bls_down):
    others = [tile for tile in bls_down.tiles if tile.publisher != "BLS"]
    assert {tile.availability for tile in others} == {runtime.Availability.HEALTHY} and len(others) == 5


def test_rates_provenance_counts_the_unavailable_tiles(bls_down):
    assert (bls_down.provenance.availability, bls_down.provenance.message) == (
        runtime.Availability.DEGRADED, "4 of 9 tiles unavailable")


# rate_history


@pytest.mark.parametrize("range_key", ["1M", "3M"])
def test_rate_history_refuses_short_ranges(demo, range_key):
    with pytest.raises(ValueError):
        macro_rates.rate_history("effr", range_key)


def test_rate_history_refuses_an_unknown_tile(demo):
    with pytest.raises(ValueError):
        macro_rates.rate_history("libor", "1Y")
