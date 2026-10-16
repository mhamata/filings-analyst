"""FXC: an 8-currency cross-rate grid from the ECB euro reference rates.

The ECB publishes, around 16:00 CET on TARGET business days, units of each
currency per one euro. Every other cross is derived here (quote per EUR
divided by base per EUR) with decimals, then rounded for display; the
payload says so. Rates are for information only, never for transactions.
"""
from __future__ import annotations

import bisect
import csv
import io
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from api.markets_schemas import FxCell, FxOut, MarketRange, SeriesOut, SeriesPoint, SourceRef
from api.services import public_data
from api.services.public_cache import LastGoodCache, Outcome
from api.services.public_source import SourceError, read

CURRENCIES = ("USD", "EUR", "JPY", "GBP", "CHF", "CAD", "AUD", "CNY")
_QUOTED = tuple(code for code in CURRENCIES if code != "EUR")
ECB_URL = "https://data-api.ecb.europa.eu/service/data/EXR/{freq}.{codes}.EUR.SP00.A"
LABEL = "ECB feed"
ECB_SOURCE = SourceRef(
    id="ecb-exr", publisher="European Central Bank", name="Euro foreign exchange reference rates",
    page_url="https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html",
    terms_url="https://www.ecb.europa.eu/services/disclaimer/html/index.en.html",
    notices=["Source: European Central Bank. The euro reference rates are available free of charge from the ECB website.",
             "The reference rates are published for information purposes only. Using the rates for transaction purposes is "
             "strongly discouraged.",
             "Crosses that do not involve the euro are derived by Filings Analyst from the ECB's euro rates."])

Table = dict[date, dict[str, Decimal]]


def parse_ecb_csv(text: str, monthly: bool = False) -> Table:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    required = {"CURRENCY", "CURRENCY_DENOM", "TIME_PERIOD", "OBS_VALUE"}
    if not reader.fieldnames or not required <= set(reader.fieldnames):
        raise ValueError("unexpected ECB header")
    table: Table = {}
    for row in reader:
        currency = row["CURRENCY"]
        if currency not in _QUOTED or row["CURRENCY_DENOM"] != "EUR":
            raise ValueError("unexpected ECB series")
        if not row["OBS_VALUE"]:
            continue
        stamp = row["TIME_PERIOD"]
        day = date.fromisoformat(f"{stamp}-01" if monthly else stamp)
        try:
            value = Decimal(row["OBS_VALUE"])
        except InvalidOperation as error:
            raise ValueError("ECB value is not a number") from error
        if not value.is_finite() or value <= 0:
            raise ValueError("ECB value is not a positive rate")
        day_values = table.setdefault(day, {})
        if currency in day_values:
            raise ValueError("ECB answer repeats an observation")
        day_values[currency] = value
    return table


def cross(table_day: dict[str, Decimal], base: str, quote: str) -> Decimal | None:
    """Units of ``quote`` per one ``base`` on one day, from euro rates."""
    per_eur = {**table_day, "EUR": Decimal(1)}
    if base not in per_eur or quote not in per_eur:
        return None
    return per_eur[quote] / per_eur[base]


def _significant(value: Decimal, digits: int = 6) -> float:
    return float(round(value, max(0, digits - value.adjusted() - 1)))


def _pct(now: Decimal | None, then: Decimal | None) -> float | None:
    if now is None or then is None:
        return None
    return float(((now / then - 1) * 100).quantize(Decimal("0.01")))


@dataclass(frozen=True)
class _Rates:
    table: Table
    retrieved_at: datetime


def _load(freq: str, start: date | None) -> _Rates:
    sample_name = "ecb/monthly.csv" if freq == "M" else "ecb/daily.csv"
    if public_data.is_demo():
        body = public_data.sample(sample_name) or b""
        retrieved = datetime.combine(public_data.SAMPLE_DATE, datetime.min.time())
    else:
        params = {"format": "csvdata", "detail": "dataonly"}
        if start is not None:
            params["startPeriod"] = start.isoformat()
        fetched = read("ecb", LABEL, ECB_URL.format(freq=freq, codes="+".join(_QUOTED)), params=params,
                       max_bytes=1_500_000, deadline=15, accept="text/csv")
        body, retrieved = fetched.body, fetched.retrieved_at
    try:
        return _Rates(parse_ecb_csv(body.decode("utf-8"), monthly=freq == "M"), retrieved)
    except (UnicodeDecodeError, ValueError) as error:
        raise SourceError(f"{LABEL} format changed ({error})") from None


# The ECB publishes once a day; the grid refreshes every 30 minutes, the
# five-year window every 6 hours and monthly averages daily.
_grid = LastGoodCache(ttl=1800, max_age=4 * 86400, retry_after=60, maxsize=4)
_daily = LastGoodCache(ttl=6 * 3600, max_age=4 * 86400, retry_after=120, maxsize=4)
_monthly = LastGoodCache(ttl=86400, max_age=40 * 86400, retry_after=300, maxsize=2)


def _grid_read(today: date) -> Outcome[_Rates]:
    start = today - timedelta(days=50)
    return _grid.get(("grid", public_data.is_demo(), start), lambda: _load("D", start))


def fx_view(today: date | None = None) -> FxOut:
    today = today or public_data.today()
    outcome = _grid_read(today)
    table = outcome.value.table if outcome.value else {}
    dates = sorted(day for day, values in table.items() if "USD" in values)
    if not dates:
        expired = outcome.expired.table if outcome.expired else {}
        return FxOut(currencies=list(CURRENCIES), date=None, prior_date=None, month_date=None, cells=[],
                     provenance=public_data.provenance([ECB_SOURCE], label=LABEL, units="rate · %", as_of=None,
                                                       retrieved_at=None, error=outcome.error,
                                                       withdrawn_as_of=max(expired) if expired else None))
    latest = dates[-1]
    prior = dates[-2] if len(dates) > 1 else None
    index = bisect.bisect_right(dates, public_data.months_back(latest, 1))
    month = dates[index - 1] if index else None
    cells = []
    for base in CURRENCIES:
        for quote in CURRENCIES:
            now = cross(table[latest], base, quote)
            day_before = cross(table[prior], base, quote) if prior else None
            month_before = cross(table[month], base, quote) if month else None
            same = base == quote
            cells.append(FxCell(base=base, quote=quote, rate=None if now is None else _significant(now),
                                change_1d_pct=None if same else _pct(now, day_before),
                                change_1m_pct=None if same else _pct(now, month_before)))
    return FxOut(currencies=list(CURRENCIES), date=latest, prior_date=prior, month_date=month, cells=cells,
                 provenance=public_data.provenance([ECB_SOURCE], label=LABEL, units="rate · %", as_of=latest,
                                                   retrieved_at=outcome.value.retrieved_at, stale=outcome.stale,
                                                   error=outcome.error, quiet_after_days=5, today=today))


def fx_history(base: str, quote: str, range_key: MarketRange, today: date | None = None) -> SeriesOut:
    if base not in CURRENCIES or quote not in CURRENCIES or base == quote:
        raise ValueError("Choose two different currencies from the grid.")
    today = today or public_data.today()
    monthly = range_key == "MAX"
    if monthly:
        outcome = _monthly.get(("monthly", public_data.is_demo()), lambda: _load("M", None))
        start = date.min
    else:
        window = public_data.months_back(today, 61)
        outcome = _daily.get(("daily", public_data.is_demo(), window.year), lambda: _load("D", date(window.year, 1, 1)))
        start = public_data.range_start(range_key, today)
    table = outcome.value.table if outcome.value else {}
    points = [SeriesPoint(date=day, value=_significant(value)) for day in sorted(table) if day >= start
              for value in [cross(table[day], base, quote)] if value is not None]
    expired = outcome.expired.table if outcome.expired else {}
    return SeriesOut(id=f"{base}{quote}", label=f"{base}/{quote}", units=f"{quote} per {base}", range=range_key,
                     sampling="monthly averages (ECB)" if monthly else None, points=points,
                     provenance=public_data.provenance(
                         [ECB_SOURCE], label=LABEL, units=f"{quote} per {base}",
                         as_of=points[-1].date if points else None,
                         retrieved_at=outcome.value.retrieved_at if outcome.value else None, stale=outcome.stale,
                         error=outcome.error, withdrawn_as_of=max(expired) if expired else None,
                         quiet_after_days=5 if not monthly else 70, today=today))
