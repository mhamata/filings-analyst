"""Pure valuation arithmetic, separated from quote objects and pydantic models.

``ev_to_ebitda`` is the enterprise-value multiple the company metrics page
shows: (market capitalization + period-end total debt − period-end cash and
securities) ÷ TTM EBITDA. It takes plain numbers, ISO date strings and None, so
the guard order can be tested here, captured as golden cases and ported to the
Rust core without a ``MarketObservation`` or a ``FinancialValueBuilder``.

The guard order is part of the behaviour: when several inputs are unusable, the
first failing guard names the reason a reader sees. The reason strings are the
same text ``api.services.company_metrics`` shows for every valuation figure.
"""
from __future__ import annotations

from collections.abc import Sequence
import math

from fa.core_backend import dispatch

MISSING_INPUT = ("A required timestamped market input or compatible filing value is unavailable. "
                 "Missing EPS is never reconstructed from income or share counts.")
INVALID_PRICE = "A valid regular-session price from the same quote observation is unavailable."
NONPOSITIVE_MARKET_INPUT = "A required market price or capitalization is zero or negative."
CURRENCY_MISMATCH = "Market currency must match the USD filing inputs; no currency conversion is estimated."
MISSING_OBSERVATION_TIME = "The market quote has no valid provider observation time."
INCOMPLETE_SOURCES = "The complete filing-source dependency chain is unavailable."
OBSERVATION_PREDATES_FILING = "The market observation predates a required filing period or filing date."
NONPOSITIVE_DENOMINATOR = "A required price, capitalization or earnings denominator is zero or negative."
PERIOD_END_MISMATCH = "The enterprise-value balance inputs and EBITDA period ends do not match."
NOT_FINITE = "The formula did not produce a finite value."


@dispatch("valuation.ev_to_ebitda")
def ev_to_ebitda(market_cap: float | None, total_debt: float | None,
                 cash_and_securities: float | None, ttm_ebitda: float | None, *,
                 price: float | None, currency: str | None, observed_on: str | None,
                 debt_period_end: str | None, cash_period_end: str | None,
                 ebitda_period_end: str | None, sources_complete: bool,
                 source_filed_dates: Sequence[str | None]) -> tuple[float | None, str | None]:
    """Return ``(value, None)`` or ``(None, reason)``, checking guards in order.

    ``observed_on`` is the quote observation's ISO date (None when the quote has
    no observation time). Period ends and filing dates are ISO strings and are
    compared as strings, exactly as the metrics service compares them.
    ``sources_complete`` is False when the filing-source closure is missing or
    no filing input carries an evidence id; ``source_filed_dates`` lists the
    filing dates of that closure.
    """
    if any(value is None for value in (market_cap, total_debt, cash_and_securities, ttm_ebitda)):
        return None, MISSING_INPUT
    if price is None or price <= 0:
        return None, INVALID_PRICE
    # Market capitalization is the only market-sourced input of this figure.
    if market_cap <= 0:
        return None, NONPOSITIVE_MARKET_INPUT
    if currency != "USD":
        return None, CURRENCY_MISMATCH
    if observed_on is None:
        return None, MISSING_OBSERVATION_TIME
    if not sources_complete:
        return None, INCOMPLETE_SOURCES
    if (any(end and end > observed_on for end in (debt_period_end, cash_period_end, ebitda_period_end))
            or any(filed and filed > observed_on for filed in source_filed_dates)):
        return None, OBSERVATION_PREDATES_FILING
    if ttm_ebitda <= 0:
        return None, NONPOSITIVE_DENOMINATOR
    if cash_period_end != debt_period_end or cash_period_end != ebitda_period_end:
        return None, PERIOD_END_MISMATCH
    # Evaluation order is part of the contract: ((cap + debt) − cash) ÷ EBITDA.
    computed = (market_cap + total_debt - cash_and_securities) / ttm_ebitda
    if not math.isfinite(computed):
        return None, NOT_FINITE
    return computed, None
