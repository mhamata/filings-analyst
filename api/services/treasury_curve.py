"""GC: the U.S. Treasury daily par yield curve and recent auction results.

Par yields come from Treasury's yearly CSV files (about 16 KB each); auction
results come from the Fiscal Data API. Both are U.S. government data that
Treasury allows for commercial use. Changes are exact: yields are parsed as
decimals and every bp difference is computed before any rounding. Reference
dates are the nearest observation on or before the calendar target, and the
payload names those dates.
"""
from __future__ import annotations

import bisect
import csv
import io
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from api.markets_schemas import (AuctionRow, AuctionsOut, CurveOut, CurvePoint, CurveSnapshot, MarketRange,
                                 SeriesOut, SeriesPoint, SourceRef, SpreadRow, TenorRow)
from api.services import public_data
from api.services.public_cache import LastGoodCache
from api.services.public_source import SourceError, read

PAR_URL = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{year}/all"
AUCTIONS_URL = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/auctions_query"
FIRST_YEAR = 1990
LABEL = "Treasury feed"
# (key, CSV header, years to maturity). Older years lack some columns.
TENORS: tuple[tuple[str, str, float], ...] = (
    ("1M", "1 Mo", 1 / 12), ("1.5M", "1.5 Month", 1.5 / 12), ("2M", "2 Mo", 2 / 12), ("3M", "3 Mo", 0.25),
    ("4M", "4 Mo", 4 / 12), ("6M", "6 Mo", 0.5), ("1Y", "1 Yr", 1.0), ("2Y", "2 Yr", 2.0), ("3Y", "3 Yr", 3.0),
    ("5Y", "5 Yr", 5.0), ("7Y", "7 Yr", 7.0), ("10Y", "10 Yr", 10.0), ("20Y", "20 Yr", 20.0), ("30Y", "30 Yr", 30.0))
_BY_HEADER = {header: key for key, header, _ in TENORS}
_YEARS = {key: years for key, _, years in TENORS}
SPREADS = {"2s10s": ("2s10s", "10Y minus 2Y par yield", "10Y", "2Y"),
           "3m10y": ("3m10y", "10Y minus 3M par yield", "10Y", "3M")}
SERIES_IDS = tuple(key for key, _, _ in TENORS) + tuple(SPREADS)

PAR_SOURCE = SourceRef(
    id="treasury-par", publisher="U.S. Treasury", name="Daily Treasury par yield curve rates",
    page_url="https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve",
    terms_url="https://fiscaldata.treasury.gov/about-us/",
    notices=["Par yields are indicative, based on bid-side market quotations obtained by the Federal Reserve Bank of New York at about 3:30 PM ET."])
AUCTION_SOURCE = SourceRef(
    id="treasury-auctions", publisher="U.S. Treasury", name="Treasury securities auctions data (Fiscal Data)",
    page_url="https://fiscaldata.treasury.gov/datasets/treasury-securities-auctions-data/treasury-securities-auctions-data",
    terms_url="https://fiscaldata.treasury.gov/about-us/")

Day = dict[str, Decimal]
History = dict[date, Day]


@dataclass(frozen=True)
class YearFile:
    rows: History
    retrieved_at: datetime


def parse_par_csv(text: str, year: int) -> History:
    """Rows of one yearly file; any malformed cell rejects the whole file."""
    reader = csv.reader(io.StringIO(text.lstrip("﻿")))
    header = next(reader, None)
    if not header or header[0].strip() != "Date":
        raise ValueError("unexpected Treasury par yield header")
    columns = {index: _BY_HEADER[name.strip()] for index, name in enumerate(header) if name.strip() in _BY_HEADER}
    if "10Y" not in columns.values() or len(columns) < 5:
        raise ValueError("Treasury par yield file lacks the standard tenors")
    rows: History = {}
    for record in reader:
        if not record or not record[0].strip():
            continue
        moment = datetime.strptime(record[0].strip(), "%m/%d/%Y").date()
        if moment.year != year or moment in rows:
            raise ValueError("Treasury par yield file has a misplaced or repeated date")
        values: Day = {}
        for index, key in columns.items():
            cell = record[index].strip() if index < len(record) else ""
            if not cell or cell.upper() == "N/A":
                continue
            try:
                value = Decimal(cell)
            except InvalidOperation as error:
                raise ValueError("Treasury par yield cell is not a number") from error
            if not value.is_finite() or not Decimal(-5) <= value <= Decimal(30) or -value.as_tuple().exponent > 3:
                raise ValueError("Treasury par yield is outside the plausible range")
            values[key] = value
        rows[moment] = values
    return rows


def _load_year(year: int) -> YearFile:
    if public_data.is_demo():
        body = public_data.sample(f"treasury/par_{year}.csv")
        rows = parse_par_csv(body.decode("utf-8"), year) if body else {}
        return YearFile(rows, datetime.combine(public_data.SAMPLE_DATE, datetime.min.time()))
    fetched = read("treasury", LABEL, PAR_URL.format(year=year),
                   params={"type": "daily_treasury_yield_curve", "field_tdr_date_value": year, "_format": "csv"},
                   max_bytes=400_000, accept="text/csv")
    try:
        return YearFile(parse_par_csv(fetched.body.decode("utf-8"), year), fetched.retrieved_at)
    except (UnicodeDecodeError, ValueError) as error:
        raise SourceError(f"{LABEL} format changed ({error})") from None


# The current year changes daily; past years are effectively fixed.
_current_years = LastGoodCache(ttl=1800, max_age=3 * 86400, retry_after=60, maxsize=4)
_past_years = LastGoodCache(ttl=7 * 86400, max_age=30 * 86400, retry_after=300, maxsize=48)


@dataclass(frozen=True)
class _Read:
    rows: History
    retrieved_at: datetime | None
    stale: bool
    error: str | None
    withdrawn: date | None


def _years(years: list[int], today: date) -> _Read:
    """Merge yearly files; a missing current-year file falls back on its cache."""
    def one(year: int):
        cache = _current_years if year >= today.year - 1 else _past_years
        return year, cache.get(("par", public_data.is_demo(), year), lambda: _load_year(year))

    with ThreadPoolExecutor(max_workers=3) as pool:
        outcomes = list(pool.map(one, years))
    rows: History = {}
    retrieved: list[datetime] = []
    stale, error, withdrawn = False, None, None
    for _, outcome in outcomes:
        if outcome.value is None:
            error = outcome.error
            if outcome.expired and outcome.expired.rows:
                withdrawn = max(withdrawn or date.min, max(outcome.expired.rows))
            continue
        stale = stale or outcome.stale
        error = error or outcome.error
        rows.update(outcome.value.rows)
        retrieved.append(outcome.value.retrieved_at)
    if any(outcome.value is None for _, outcome in outcomes):
        # Never chart a range with a silent hole: a failed year withdraws it.
        return _Read({}, None, False, error, withdrawn or (max(rows) if rows else None))
    return _Read(rows, min(retrieved) if retrieved else None, stale, error, None)


def _on_or_before(dates: list[date], target: date) -> date | None:
    index = bisect.bisect_right(dates, target)
    return dates[index - 1] if index else None


def reference_dates(dates: list[date]) -> dict[str, date | None]:
    """Latest, prior observation, and nearest on-or-before 1W, 1M and 1Y."""
    latest = dates[-1]
    return {"today": latest, "1D": dates[-2] if len(dates) > 1 else None,
            "1W": _on_or_before(dates, latest - timedelta(days=7)),
            "1M": _on_or_before(dates, public_data.months_back(latest, 1)),
            "1Y": _on_or_before(dates, public_data.months_back(latest, 12))}


def _value(rows: History, day: date | None, series: str) -> Decimal | None:
    if day is None:
        return None
    values = rows.get(day, {})
    if series in SPREADS:
        _, _, long, short = SPREADS[series]
        if long in values and short in values:
            return (values[long] - values[short]) * 100
        return None
    return values.get(series)


def _bp(rows: History, now: date, then: date | None, series: str, already_bp: bool = False) -> float | None:
    current, prior = _value(rows, now, series), _value(rows, then, series)
    if current is None or prior is None:
        return None
    change = (current - prior) * (1 if already_bp else 100)
    return float(change.quantize(Decimal("0.1")))


def _float(value: Decimal | None, places: str = "0.01") -> float | None:
    return None if value is None else float(value.quantize(Decimal(places)))


def curve_view(today: date | None = None) -> CurveOut:
    today = today or public_data.today()
    read_ = _years([today.year - 1, today.year], today)
    rows = read_.rows
    dates = sorted(day for day, values in rows.items() if values)
    if not dates:
        return CurveOut(curves=[], tenors=[], spreads=[], provenance=public_data.provenance(
            [PAR_SOURCE], label=LABEL, units="% · bp", as_of=None, retrieved_at=read_.retrieved_at,
            error=read_.error, withdrawn_as_of=read_.withdrawn))
    refs = reference_dates(dates)
    latest = refs["today"]
    curves = []
    for label in ("Today", "1W", "1M", "1Y"):
        day = refs["today" if label == "Today" else label]
        if day is None:
            continue
        curves.append(CurveSnapshot(label=label, date=day, points=[
            CurvePoint(tenor=key, years=years, yield_pct=_float(rows[day].get(key)))
            for key, _, years in TENORS if key in rows[day]]))
    tenors = [TenorRow(tenor=key, years=years, yield_pct=_float(rows[latest].get(key)),
                       change_1d_bp=_bp(rows, latest, refs["1D"], key), change_1w_bp=_bp(rows, latest, refs["1W"], key),
                       change_1m_bp=_bp(rows, latest, refs["1M"], key))
              for key, _, years in TENORS if any(key in rows[day] for day in dates[-30:])]
    spreads = [SpreadRow(id=spread_id, label=label, definition=definition,
                         value_bp=_float(_value(rows, latest, spread_id), "0.1"),
                         change_1d_bp=_bp(rows, latest, refs["1D"], spread_id, True),
                         change_1w_bp=_bp(rows, latest, refs["1W"], spread_id, True),
                         change_1m_bp=_bp(rows, latest, refs["1M"], spread_id, True))
               for spread_id, (label, definition, _, _) in SPREADS.items()]
    return CurveOut(curves=curves, tenors=tenors, spreads=spreads, provenance=public_data.provenance(
        [PAR_SOURCE], label=LABEL, units="% · bp", as_of=latest, retrieved_at=read_.retrieved_at,
        stale=read_.stale, error=read_.error, quiet_after_days=6, today=today))


def history_view(series: str, range_key: MarketRange, today: date | None = None) -> SeriesOut:
    if series not in SERIES_IDS:
        raise ValueError("Choose a Treasury tenor or spread.")
    today = today or public_data.today()
    start = public_data.range_start(range_key, today, date(FIRST_YEAR, 1, 1))
    read_ = _years(list(range(max(FIRST_YEAR, start.year), today.year + 1)), today)
    spread = series in SPREADS
    points = [SeriesPoint(date=day, value=float(value.quantize(Decimal("0.1" if spread else "0.01"))))
              for day in sorted(read_.rows) if day >= start
              for value in [_value(read_.rows, day, series)] if value is not None]
    sampling = None
    if range_key == "MAX":
        points, sampling = public_data.weekly(points), "weekly (last observation of each week)"
    label = SPREADS[series][0] if spread else f"{series} par yield"
    as_of = points[-1].date if points else None
    return SeriesOut(id=series, label=label, units="bp" if spread else "%", range=range_key, sampling=sampling,
                     points=points, provenance=public_data.provenance(
                         [PAR_SOURCE], label=LABEL, units="bp" if spread else "%", as_of=as_of,
                         retrieved_at=read_.retrieved_at, stale=read_.stale, error=read_.error,
                         withdrawn_as_of=read_.withdrawn, quiet_after_days=6, today=today))


# Auctions

_AUCTION_FIELDS = ("auction_date,issue_date,security_type,security_term,cusip,high_yield,high_investment_rate,"
                   "high_discnt_margin,bid_to_cover_ratio,offering_amt,reopening,inflation_index_security,floating_rate")


def _number(value: object) -> Decimal | None:
    if value is None or value == "null" or value == "":
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError("auction value is not a number") from error
    if not number.is_finite():
        raise ValueError("auction value is not finite")
    return number


def parse_auctions(payload: dict, limit: int = 30) -> list[AuctionRow]:
    """Completed auctions only (announced ones have no bid-to-cover yet)."""
    rows = []
    for record in payload["data"]:
        bid_to_cover = _number(record.get("bid_to_cover_ratio"))
        if bid_to_cover is None:
            continue
        floating = record.get("floating_rate") == "Yes"
        bill = record.get("security_type") == "Bill"
        tips = record.get("inflation_index_security") == "Yes"
        if floating:
            rate, kind = _number(record.get("high_discnt_margin")), "discount margin"
        elif bill:
            rate, kind = _number(record.get("high_investment_rate")), "investment rate"
        else:
            rate, kind = _number(record.get("high_yield")), "real yield" if tips else "high yield"
        offering = _number(record.get("offering_amt"))
        issue = record.get("issue_date")
        rows.append(AuctionRow(
            auction_date=date.fromisoformat(record["auction_date"]),
            issue_date=date.fromisoformat(issue) if issue and issue != "null" else None,
            security_type=str(record["security_type"]) + (" (TIPS)" if tips else " (FRN)" if floating else ""),
            security_term=str(record["security_term"]), cusip=str(record["cusip"]),
            rate_pct=None if rate is None else float(rate.quantize(Decimal("0.001"))), rate_kind=kind,
            bid_to_cover=float(bid_to_cover.quantize(Decimal("0.01"))),
            offering_usd=None if offering is None else float(offering), reopening=record.get("reopening") == "Yes"))
    rows.sort(key=lambda row: row.auction_date, reverse=True)
    return rows[:limit]


@dataclass(frozen=True)
class _Auctions:
    rows: list[AuctionRow]
    retrieved_at: datetime


def _load_auctions(today: date) -> _Auctions:
    if public_data.is_demo():
        body = public_data.sample("treasury/auctions.json") or b'{"data": []}'
        return _Auctions(parse_auctions(json.loads(body)), datetime.combine(public_data.SAMPLE_DATE, datetime.min.time()))
    fetched = read("fiscaldata", "Auction feed", AUCTIONS_URL, params={
        "fields": _AUCTION_FIELDS, "filter": f"auction_date:lte:{today.isoformat()}",
        "sort": "-auction_date", "page[size]": 60}, max_bytes=400_000, accept="application/json")
    try:
        return _Auctions(parse_auctions(json.loads(fetched.body)), fetched.retrieved_at)
    except (ValueError, KeyError, TypeError) as error:
        raise SourceError(f"Auction feed format changed ({type(error).__name__})") from None


_auctions = LastGoodCache(ttl=1800, max_age=2 * 86400, retry_after=60, maxsize=4)


def auctions_view(today: date | None = None) -> AuctionsOut:
    today = today or public_data.today()
    outcome = _auctions.get(("auctions", public_data.is_demo()), lambda: _load_auctions(today))
    value = outcome.value
    rows = value.rows if value else []
    expired = outcome.expired.rows if outcome.expired else []
    return AuctionsOut(auctions=rows, provenance=public_data.provenance(
        [AUCTION_SOURCE], label="Auction feed", units="% · ratio · USD",
        as_of=rows[0].auction_date if rows else None, retrieved_at=value.retrieved_at if value else None,
        stale=outcome.stale, error=outcome.error,
        withdrawn_as_of=expired[0].auction_date if expired else None, quiet_after_days=10, today=today))
