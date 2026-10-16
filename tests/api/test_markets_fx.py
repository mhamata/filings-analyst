"""FXC: ECB euro reference rates and the derived 8-currency grid."""
from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal

import pytest

from api.services import fx_rates, public_data

HEADER = "KEY,FREQ,CURRENCY,CURRENCY_DENOM,EXR_TYPE,EXR_SUFFIX,TIME_PERIOD,OBS_VALUE\n"
USD_ROW = "EXR.D.USD.EUR.SP00.A,D,USD,EUR,SP00,A,2026-10-15,1.1208\n"
LATEST = date(2026, 10, 15)


def daily_text() -> str:
    return public_data.sample("ecb/daily.csv").decode("utf-8")


@pytest.fixture
def latest_day() -> dict[str, Decimal]:
    return fx_rates.parse_ecb_csv(daily_text())[LATEST]


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setattr(public_data, "is_demo", lambda: True)


# parse_ecb_csv


def test_ecb_daily_answer_gives_seven_currencies_per_euro_on_the_latest_date(latest_day):
    assert set(latest_day) == {"USD", "JPY", "GBP", "CHF", "CAD", "AUD", "CNY"}


def test_ecb_daily_answer_keeps_the_published_value(latest_day):
    assert latest_day["USD"] == Decimal("1.1208")


@pytest.mark.parametrize("text", [
    HEADER + USD_ROW.replace(",USD,EUR,", ",USD,GBP,"),          # not per euro
    HEADER + USD_ROW.replace(",1.1208", ",0"),                  # non-positive
    HEADER + USD_ROW + USD_ROW,                                 # repeated observation
], ids=["non-EUR denominator", "non-positive value", "repeated observation"])
def test_a_malformed_ecb_answer_is_rejected(text):
    with pytest.raises(ValueError):
        fx_rates.parse_ecb_csv(text)


# cross


def test_eur_to_usd_is_the_ecb_usd_rate(latest_day):
    assert fx_rates.cross(latest_day, "EUR", "USD") == Decimal("1.1208")


def test_usd_to_eur_is_the_inverse_of_the_ecb_usd_rate(latest_day):
    assert fx_rates.cross(latest_day, "USD", "EUR") == Decimal(1) / Decimal("1.1208")


def test_usd_to_jpy_divides_the_two_euro_rates(latest_day):
    assert fx_rates.cross(latest_day, "USD", "JPY") == Decimal("177.06") / Decimal("1.1208")


def test_a_currency_against_itself_is_one(latest_day):
    assert fx_rates.cross(latest_day, "GBP", "GBP") == 1


# fx_view (demo)


def test_demo_grid_has_sixty_four_cells(demo):
    assert len(fx_rates.fx_view().cells) == 64


def test_grid_diagonal_is_one_with_no_changes(demo):
    diagonal = [cell for cell in fx_rates.fx_view().cells if cell.base == cell.quote]
    assert {(cell.rate, cell.change_1d_pct, cell.change_1m_pct) for cell in diagonal} == {(1.0, None, None)}


def test_grid_is_dated_by_the_latest_ecb_observation(demo):
    assert fx_rates.fx_view().date == LATEST


def test_usd_to_eur_one_day_change_matches_the_sample(demo):
    # Independent of the service: read the USD rows straight from the CSV.
    usd = sorted((row["TIME_PERIOD"], Decimal(row["OBS_VALUE"]))
                 for row in csv.DictReader(io.StringIO(daily_text())) if row["CURRENCY"] == "USD" and row["OBS_VALUE"])
    (_, prior_usd), (today_stamp, today_usd) = usd[-2], usd[-1]
    expected = float((((Decimal(1) / today_usd) / (Decimal(1) / prior_usd) - 1) * 100).quantize(Decimal("0.01")))
    cell = next(cell for cell in fx_rates.fx_view().cells if (cell.base, cell.quote) == ("USD", "EUR"))
    assert (today_stamp, cell.change_1d_pct) == ("2026-10-15", expected)


# fx_history


def test_max_history_uses_ecb_monthly_averages(demo):
    history = fx_rates.fx_history("USD", "JPY", "MAX")
    assert "monthly" in history.sampling and history.points


def test_history_of_a_currency_against_itself_is_refused(demo):
    with pytest.raises(ValueError):
        fx_rates.fx_history("USD", "USD", "1Y")
