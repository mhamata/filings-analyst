"""EV/EBITDA is (market cap + debt − cash) ÷ TTM EBITDA, refused in a fixed guard order."""
from datetime import datetime, timezone

import pytest

from fa import valuation
from fa.valuation import ev_to_ebitda
# The Apple fixture's filed book and market snapshot, reused so the service
# figure is checked against the pure function on real statement inputs.
from tests.api.test_company_metrics_api import _builder, _market, filed_data  # noqa: F401
from api.services import company_metrics as metrics


def call(*numbers, **changes):
    """A valid observation: cap 3e12, debt 1e11, cash 2e11, EBITDA 1.5e11."""
    market_cap, total_debt, cash, ebitda = numbers or (3e12, 1e11, 2e11, 1.5e11)
    arguments = dict(price=200.0, currency="USD", observed_on="2026-09-04",
                     debt_period_end="2026-06-27", cash_period_end="2026-06-27",
                     ebitda_period_end="2026-06-27", sources_complete=True,
                     source_filed_dates=["2026-08-01", "2025-10-31"])
    arguments.update(changes)
    return ev_to_ebitda(market_cap, total_debt, cash, ebitda, **arguments)


def test_returns_market_cap_plus_debt_minus_cash_over_ebitda():
    assert call() == ((3e12 + 1e11 - 2e11) / 1.5e11, None)


def test_evaluates_left_to_right_so_the_result_is_bit_exact():
    assert call(0.1, 0.2, 0.3, 0.7)[0] == ((0.1 + 0.2) - 0.3) / 0.7


def test_net_cash_larger_than_market_cap_gives_a_negative_multiple():
    assert call(1e9, 0.0, 5e9, 1e9) == (-4.0, None)


@pytest.mark.parametrize("position", range(4))
def test_any_missing_input_is_refused_as_unavailable(position):
    numbers = [3e12, 1e11, 2e11, 1.5e11]
    numbers[position] = None
    assert call(*numbers) == (None, valuation.MISSING_INPUT)


@pytest.mark.parametrize("price", [None, 0.0, -1.0])
def test_a_missing_or_non_positive_price_is_refused(price):
    assert call(price=price) == (None, valuation.INVALID_PRICE)


@pytest.mark.parametrize("market_cap", [0.0, -5.0])
def test_a_non_positive_market_cap_is_refused(market_cap):
    assert call(market_cap, 1e11, 2e11, 1.5e11) == (None, valuation.NONPOSITIVE_MARKET_INPUT)


@pytest.mark.parametrize("currency", ["EUR", "GBp", "usd", None])
def test_a_non_usd_quote_is_refused_rather_than_converted(currency):
    assert call(currency=currency) == (None, valuation.CURRENCY_MISMATCH)


def test_a_quote_without_observation_time_is_refused():
    assert call(observed_on=None) == (None, valuation.MISSING_OBSERVATION_TIME)


def test_an_incomplete_source_chain_is_refused():
    assert call(sources_complete=False) == (None, valuation.INCOMPLETE_SOURCES)


@pytest.mark.parametrize("change", [{"debt_period_end": "2026-09-05"}, {"ebitda_period_end": "2026-12-31"},
                                    {"source_filed_dates": ["2026-08-01", "2026-09-05"]}])
def test_a_quote_observed_before_a_period_end_or_filing_date_is_refused(change):
    assert call(**change) == (None, valuation.OBSERVATION_PREDATES_FILING)


def test_a_quote_observed_on_the_filing_date_is_accepted():
    assert call(source_filed_dates=["2026-09-04"])[1] is None


@pytest.mark.parametrize("ebitda", [0.0, -1.0])
def test_zero_or_negative_ebitda_is_refused(ebitda):
    assert call(3e12, 1e11, 2e11, ebitda) == (None, valuation.NONPOSITIVE_DENOMINATOR)


@pytest.mark.parametrize("change", [{"cash_period_end": "2026-03-28"}, {"ebitda_period_end": "2026-03-28"},
                                    {"debt_period_end": None}])
def test_balance_and_ebitda_inputs_from_different_period_ends_are_refused(change):
    assert call(**change) == (None, valuation.PERIOD_END_MISMATCH)


def test_an_overflowing_enterprise_value_is_refused_as_not_finite():
    assert call(1.7e308, 1.7e308, 0.0, 1.0) == (None, valuation.NOT_FINITE)


def test_a_missing_input_is_reported_before_a_bad_price_or_currency():
    assert call(None, 1e11, 2e11, 1.5e11, price=0.0, currency="EUR") == (None, valuation.MISSING_INPUT)


def test_a_bad_price_is_reported_before_a_bad_market_cap():
    assert call(-1.0, 1e11, 2e11, 1.5e11, price=0.0) == (None, valuation.INVALID_PRICE)


def test_a_late_period_end_is_reported_before_a_non_positive_ebitda():
    assert call(3e12, 1e11, 2e11, -1.0, ebitda_period_end="2026-12-31") == (None, valuation.OBSERVATION_PREDATES_FILING)


def test_a_non_positive_ebitda_is_reported_before_mismatched_period_ends():
    assert call(3e12, 1e11, 2e11, 0.0, cash_period_end="2026-03-28") == (None, valuation.NONPOSITIVE_DENOMINATOR)


def test_the_metrics_service_reports_the_pure_function_value_for_the_apple_book(filed_data):
    builder = _builder(filed_data)
    figure = next(f for f in metrics._valuation_figures(builder, _market())[0] if f.key == "ev_ebitda")
    cap, debt, cash, ebitda = figure.inputs
    assert figure.value is not None and figure.value == ev_to_ebitda(
        cap.value, debt.value, cash.value, ebitda.value, price=200, currency="USD", observed_on="2026-09-04",
        debt_period_end=debt.period_end, cash_period_end=cash.period_end, ebitda_period_end=ebitda.period_end,
        sources_complete=True, source_filed_dates=[])[0]


def test_the_metrics_service_refuses_ev_ebitda_with_the_pure_function_reason(filed_data):
    early = _market().model_copy(update={"observed_at": datetime(2020, 1, 1, tzinfo=timezone.utc)})
    figure = next(f for f in metrics._valuation_figures(_builder(filed_data), early)[0] if f.key == "ev_ebitda")
    assert (figure.value, figure.reason) == (None, valuation.OBSERVATION_PREDATES_FILING)
