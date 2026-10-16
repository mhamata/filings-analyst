"""ECST: rates and macro tiles from the primary publishers.

FRED is deliberately not used: its terms bar commercial use without the St.
Louis Fed's written consent and bar caching (docs/MARKETS-BUILD-PLAN.md §2).
Each tile names its publisher and series:

* NY Fed Markets API: EFFR, the FOMC target range (carried on EFFR rows), SOFR.
* Federal Reserve Board Data Download: prime rate (H.15 weekly average) and
  M2 (H.6, seasonally adjusted). Packages are checked by series identifier.
* BLS public API: CPI and core CPI (not seasonally adjusted indexes, so the
  12-month change matches what BLS publishes), unemployment rate, payrolls.

Derived values (YoY, monthly payroll change) are computed with decimals from
the published figures and rounded once, the way the publishers round them.
"""
from __future__ import annotations

import csv
import io
import json
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Callable

from api import runtime
from api.markets_schemas import MarketRange, Provenance, RateTile, RatesOut, SeriesOut, SeriesPoint, SourceRef
from api.services import public_data
from api.services.public_cache import LastGoodCache, Outcome
from api.services.public_source import SourceError, read

NYFED_SOURCE = SourceRef(
    id="nyfed-rates", publisher="Federal Reserve Bank of New York", name="Reference rates (Markets Data API)",
    page_url="https://www.newyorkfed.org/markets/reference-rates", terms_url="https://www.newyorkfed.org/privacy/termsofuse",
    notices=[
        "The EFFR and SOFR data are subject to the Terms of Use posted at newyorkfed.org. The New York Fed is not responsible "
        "for publication of the EFFR and SOFR data by Filings Analyst, does not sanction or endorse any particular "
        "republication, and has no liability for your use.",
        "Filings Analyst is not affiliated with the New York Fed. The New York Fed does not sanction, endorse, or recommend "
        "any products or services offered by Filings Analyst.",
        "The Secured Overnight Financing Rate (SOFR) Data are calculated using data provided under a license granted to the "
        "New York Fed by DTCC Solutions LLC (\"Solutions\"), an affiliate of The Depository Trust & Clearing Corporation. "
        "Solutions, its affiliates, and third parties from which they obtained data have no liability for the content of "
        "this material.",
    ])
BOARD_SOURCE = SourceRef(
    id="fedboard", publisher="Board of Governors of the Federal Reserve System", name="Data Download Program (H.15, H.6)",
    page_url="https://www.federalreserve.gov/datadownload/", terms_url="https://www.federalreserve.gov/disclaimer.htm",
    notices=["Source: Board of Governors of the Federal Reserve System."])
BLS_SOURCE = SourceRef(
    id="bls", publisher="U.S. Bureau of Labor Statistics", name="Public Data API",
    page_url="https://www.bls.gov/developers/", terms_url="https://www.bls.gov/developers/termsOfService.htm",
    notices=["BLS.gov cannot vouch for the data or analyses derived from these data after the data have been "
             "retrieved from BLS.gov."])

NYFED_URL = "https://markets.newyorkfed.org/api/rates/{kind}/{rate}/{tail}.json"
BOARD_URL = "https://www.federalreserve.gov/datadownload/Output.aspx"
BLS_URL = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
H15_PACKAGE = {"rel": "H15", "series": "8e83f7f17c5cea4d190d85ae6737639f"}
H6_PACKAGE = {"rel": "H6", "series": "798e2796917702a5f8423426ba7e6b42"}
BLS_SERIES = ("CUUR0000SA0", "CUUR0000SA0L1E", "LNS14000000", "CES0000000001")
NYFED_START = {"effr": date(2016, 3, 1), "sofr": date(2018, 4, 2)}

Obs = list[tuple[date, Decimal]]


# NY Fed


@dataclass(frozen=True)
class NyFedRows:
    rate: Obs
    target: list[tuple[date, Decimal, Decimal]]
    retrieved_at: datetime


def parse_nyfed(payload: dict, rate: str) -> tuple[Obs, list[tuple[date, Decimal, Decimal]]]:
    observed: dict[date, Decimal] = {}
    target: dict[date, tuple[Decimal, Decimal]] = {}
    for row in payload["refRates"]:
        if str(row.get("type", "")).lower() != rate:
            raise ValueError("unexpected rate type")
        day = date.fromisoformat(row["effectiveDate"])
        value = _decimal(row["percentRate"], -5, 30)
        observed[day] = value
        if rate == "effr" and row.get("targetRateFrom") is not None and row.get("targetRateTo") is not None:
            target[day] = (_decimal(row["targetRateFrom"], -5, 30), _decimal(row["targetRateTo"], -5, 30))
    return sorted(observed.items()), sorted((day, low, high) for day, (low, high) in target.items())


def _decimal(value: object, low: int, high: int) -> Decimal:
    try:
        number = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError("value is not a number") from error
    if not number.is_finite() or not Decimal(low) <= number <= Decimal(high):
        raise ValueError("value outside the plausible range")
    return number


def _load_nyfed(rate: str, start: date | None) -> NyFedRows:
    kind = "unsecured" if rate == "effr" else "secured"
    if public_data.is_demo():
        body = public_data.sample(f"nyfed/{rate}_last.json")
        retrieved = datetime.combine(public_data.SAMPLE_DATE, datetime.min.time())
    else:
        tail, params = ("last/400", None) if start is None else ("search", {
            "startDate": start.isoformat(), "endDate": public_data.today().isoformat()})
        fetched = read("nyfed", "NY Fed feed", NYFED_URL.format(kind=kind, rate=rate, tail=tail), params=params,
                       max_bytes=2_500_000, deadline=15, accept="application/json")
        body, retrieved = fetched.body, fetched.retrieved_at
    try:
        observed, target = parse_nyfed(json.loads(body or b'{"refRates": []}'), rate)
    except (ValueError, KeyError, TypeError) as error:
        raise SourceError(f"NY Fed feed format changed ({type(error).__name__})") from None
    return NyFedRows(observed, target, retrieved)


# Federal Reserve Board


def parse_board_csv(text: str, identifier: str) -> Obs:
    """One column of a Data Download package, located by its unique identifier."""
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    ids = next((row for row in rows[:8] if row and row[0].strip().startswith("Unique Identifier")), None)
    header_index = next((index for index, row in enumerate(rows[:8]) if row and row[0].strip() == "Time Period"), None)
    if ids is None or header_index is None:
        raise ValueError("unexpected Board package header")
    matches = [index for index, value in enumerate(ids) if value.strip().endswith("/" + identifier)]
    if len(matches) != 1:
        raise ValueError(f"Board package lacks {identifier}")
    column = matches[0]
    observed: Obs = []
    for row in rows[header_index + 1:]:
        if not row or not row[0].strip():
            continue
        stamp, cell = row[0].strip(), row[column].strip() if column < len(row) else ""
        day = date.fromisoformat(stamp if len(stamp) == 10 else f"{stamp}-01")
        if cell in {"", "ND", "NC", "NA"}:
            continue
        observed.append((day, _decimal(cell, -100, 10_000_000)))
    observed.sort()
    if any(a[0] == b[0] for a, b in zip(observed, observed[1:])):
        raise ValueError("Board package repeats a date")
    return observed


@dataclass(frozen=True)
class BoardRows:
    prime: Obs
    m2: Obs
    retrieved_at: datetime


def _board_package(package: dict, sample_name: str) -> tuple[str, datetime]:
    if public_data.is_demo():
        body = public_data.sample(f"fedboard/{sample_name}") or b""
        return body.decode("utf-8"), datetime.combine(public_data.SAMPLE_DATE, datetime.min.time())
    fetched = read("fedboard", "Federal Reserve Board feed", BOARD_URL, params={
        **package, "lastobs": "", "from": "", "to": "", "filetype": "csv", "label": "include",
        "layout": "seriescolumn", "type": "package"}, max_bytes=1_000_000, deadline=15, accept="text/csv")
    return fetched.body.decode("utf-8-sig", errors="strict"), fetched.retrieved_at


def _load_board() -> BoardRows:
    try:
        h15, first = _board_package(H15_PACKAGE, "h15_weekly.csv")
        h6, second = _board_package(H6_PACKAGE, "h6_monthly.csv")
        return BoardRows(parse_board_csv(h15, "RIFSPBLP_N.WW"), parse_board_csv(h6, "M2.M"), min(first, second))
    except (UnicodeDecodeError, ValueError) as error:
        raise SourceError(f"Federal Reserve Board feed format changed ({error})") from None


# BLS


@dataclass(frozen=True)
class BlsRows:
    series: dict[str, Obs]
    preliminary: dict[str, set[date]]
    retrieved_at: datetime


def parse_bls(payload: dict) -> tuple[dict[str, Obs], dict[str, set[date]]]:
    if payload.get("status") != "REQUEST_SUCCEEDED":
        # Quota and key messages are BLS's own short text; keep only the status.
        raise ValueError(f"BLS status {payload.get('status')}")
    series: dict[str, Obs] = {}
    preliminary: dict[str, set[date]] = {}
    for block in payload["Results"]["series"]:
        identifier = block["seriesID"]
        observed: dict[date, Decimal] = {}
        for row in block["data"]:
            period = str(row["period"])
            if not (period.startswith("M") and period[1:].isdigit() and 1 <= int(period[1:]) <= 12):
                continue  # M13 is an annual average
            day = date(int(row["year"]), int(period[1:]), 1)
            if row["value"] in {"-", ""}:
                continue
            observed[day] = _decimal(row["value"], -1_000, 1_000_000)
            if any(isinstance(note, dict) and note.get("code") == "P" for note in row.get("footnotes") or []):
                preliminary.setdefault(identifier, set()).add(day)
        series[identifier] = sorted(observed.items())
    missing = [identifier for identifier in BLS_SERIES if not series.get(identifier)]
    if missing:
        raise ValueError(f"BLS answer lacks {', '.join(missing)}")
    return series, preliminary


def _load_bls() -> BlsRows:
    if public_data.is_demo():
        body = public_data.sample("bls/timeseries.json") or b"{}"
        retrieved = datetime.combine(public_data.SAMPLE_DATE, datetime.min.time())
    else:
        today = public_data.today()
        request: dict = {"seriesid": list(BLS_SERIES), "startyear": str(today.year - 9), "endyear": str(today.year)}
        key = os.environ.get("BLS_API_KEY", "").strip()
        if key:
            request["registrationkey"] = key
        fetched = read("bls", "BLS feed", BLS_URL, json_body=request, max_bytes=1_000_000, deadline=15,
                       accept="application/json")
        body, retrieved = fetched.body, fetched.retrieved_at
    try:
        series, preliminary = parse_bls(json.loads(body))
    except (ValueError, KeyError, TypeError) as error:
        raise SourceError(f"BLS feed unavailable ({error})" if isinstance(error, ValueError) else
                          f"BLS feed format changed ({type(error).__name__})") from None
    return BlsRows(series, preliminary, retrieved)


# Caches: daily rates hourly; weekly and monthly packages every few hours.
# BLS backs off 15 minutes after a failure to protect its daily quota.
_nyfed = LastGoodCache(ttl=3600, max_age=4 * 86400, retry_after=120, maxsize=8)
_board = LastGoodCache(ttl=6 * 3600, max_age=21 * 86400, retry_after=300, maxsize=4)
_bls = LastGoodCache(ttl=3 * 3600, max_age=40 * 86400, retry_after=900, maxsize=4)


def _bls_ttl_hint() -> None:
    # A registered key lifts the daily quota; refresh BLS more often then.
    _bls.ttl = 1800 if os.environ.get("BLS_API_KEY", "").strip() else 3 * 3600


def _nyfed_read(rate: str, start: date | None = None) -> Outcome[NyFedRows]:
    return _nyfed.get((rate, start, public_data.is_demo()), lambda: _load_nyfed(rate, start))


def _board_read() -> Outcome[BoardRows]:
    return _board.get(("board", public_data.is_demo()), _load_board)


def _bls_read() -> Outcome[BlsRows]:
    _bls_ttl_hint()
    return _bls.get(("bls", public_data.is_demo()), _load_bls)


# Derived series


def _round(value: Decimal, places: str) -> Decimal:
    return value.quantize(Decimal(places), rounding=ROUND_HALF_UP)


def yoy(observed: Obs) -> Obs:
    """12-month % change, only where the same month a year earlier exists."""
    by_month = dict(observed)
    out: Obs = []
    for day, value in observed:
        prior = by_month.get(date(day.year - 1, day.month, 1))
        if prior is not None and prior != 0:
            out.append((day, _round((value / prior - 1) * 100, "0.1")))
    return out


def monthly_change(observed: Obs) -> Obs:
    """Month-over-month change, only between consecutive months."""
    out: Obs = []
    for (before, prior), (day, value) in zip(observed, observed[1:]):
        consecutive = (day.year * 12 + day.month) - (before.year * 12 + before.month) == 1
        if consecutive:
            out.append((day, value - prior))
    return out


def _spark(observed: Obs, end: date, points: int = 60) -> list[float]:
    window = [value for day, value in observed if day > end - timedelta(days=366)]
    if len(window) > points:
        step = len(window) / points
        window = [window[int(index * step)] for index in range(points - 1)] + [window[-1]]
    return [float(value) for value in window]


@dataclass(frozen=True)
class TileSpec:
    id: str
    label: str
    definition: str
    publisher: str
    series: str
    units: str
    change_units: str
    period_kind: str  # "day" | "week" | "month"
    source_url: str


SPECS: tuple[TileSpec, ...] = (
    TileSpec("effr", "EFFR", "Effective federal funds rate: volume-weighted median of overnight fed funds trades.",
             "NY Fed", "EFFR", "%", "bp", "day", "https://www.newyorkfed.org/markets/reference-rates/effr"),
    TileSpec("target", "Fed target", "FOMC target range for the federal funds rate (as carried on NY Fed EFFR rows).",
             "NY Fed", "EFFR target range", "%", "bp", "day", "https://www.newyorkfed.org/markets/reference-rates/effr"),
    TileSpec("sofr", "SOFR", "Secured overnight financing rate: overnight Treasury repo.",
             "NY Fed", "SOFR", "%", "bp", "day", "https://www.newyorkfed.org/markets/reference-rates/sofr"),
    TileSpec("prime", "Prime", "Bank prime loan rate, weekly average of business days (H.15).",
             "Fed Board", "H.15 RIFSPBLP_N.WW", "%", "bp", "week", "https://www.federalreserve.gov/releases/h15/"),
    TileSpec("m2", "M2 YoY", "M2 money stock, seasonally adjusted (H.6): 12-month % change, derived.",
             "Fed Board", "H.6 M2.M", "%", "pp", "month", "https://www.federalreserve.gov/releases/h6/"),
    TileSpec("cpi", "CPI YoY", "CPI-U all items, not seasonally adjusted: 12-month % change as BLS publishes it, derived.",
             "BLS", "CUUR0000SA0", "%", "pp", "month", "https://data.bls.gov/timeseries/CUUR0000SA0"),
    TileSpec("core-cpi", "Core CPI YoY", "CPI-U less food and energy, not seasonally adjusted: 12-month % change, derived.",
             "BLS", "CUUR0000SA0L1E", "%", "pp", "month", "https://data.bls.gov/timeseries/CUUR0000SA0L1E"),
    TileSpec("unemployment", "Jobless rate", "Unemployment rate, seasonally adjusted (CPS).",
             "BLS", "LNS14000000", "%", "pp", "month", "https://data.bls.gov/timeseries/LNS14000000"),
    TileSpec("payrolls", "Payrolls Δ", "Total nonfarm payrolls, seasonally adjusted: monthly change in thousands, derived.",
             "BLS", "CES0000000001", "K", "K", "month", "https://data.bls.gov/timeseries/CES0000000001"),
)
SPEC_BY_ID = {spec.id: spec for spec in SPECS}


@dataclass(frozen=True)
class _SeriesRead:
    observed: Obs
    low: Obs | None
    preliminary: set[date]
    retrieved_at: datetime | None
    stale: bool
    error: str | None
    expired_as_of: date | None


def _series(spec: TileSpec, start: date | None = None) -> _SeriesRead:
    """The tile's displayed series (derived where the tile says so)."""
    if spec.publisher == "NY Fed":
        outcome = _nyfed_read("sofr" if spec.id == "sofr" else "effr", start)
        def pick(rows: NyFedRows) -> tuple[Obs, Obs | None]:
            if spec.id == "target":
                return [(day, high) for day, _, high in rows.target], [(day, low) for day, low, _ in rows.target]
            return rows.rate, None
        preliminary: Callable = lambda rows: set()
    elif spec.publisher == "Fed Board":
        outcome = _board_read()
        def pick(rows: BoardRows) -> tuple[Obs, Obs | None]:
            return (rows.prime if spec.id == "prime" else yoy(rows.m2)), None
        preliminary = lambda rows: set()
    else:
        outcome = _bls_read()
        def pick(rows: BlsRows) -> tuple[Obs, Obs | None]:
            raw = rows.series[spec.series]
            if spec.id in {"cpi", "core-cpi"}:
                return yoy(raw), None
            if spec.id == "payrolls":
                return monthly_change(raw), None
            return raw, None
        preliminary = lambda rows: rows.preliminary.get(spec.series, set())
    if outcome.value is None:
        expired = pick(outcome.expired)[0] if outcome.expired is not None else []
        return _SeriesRead([], None, set(), None, False, outcome.error, expired[-1][0] if expired else None)
    observed, low = pick(outcome.value)
    return _SeriesRead(observed, low, preliminary(outcome.value), outcome.value.retrieved_at, outcome.stale,
                       outcome.error, None)


def _period(spec: TileSpec, day: date) -> str:
    if spec.period_kind == "month":
        return day.strftime("%b %Y")
    if spec.period_kind == "week":
        return f"wk to {day.isoformat()}"
    return day.isoformat()


def _change(spec: TileSpec, observed: Obs) -> tuple[Decimal | None, str]:
    if len(observed) < 2:
        return None, "no prior value"
    (prior_day, prior), (_, latest) = observed[-2], observed[-1]
    if spec.id == "target":
        # The last move of the range, not the day-to-day (always zero) change.
        for (before_day, before), (day, value) in reversed(list(zip(observed, observed[1:]))):
            if value != before:
                return (value - before) * 100, f"move on {day.isoformat()}"
        return Decimal(0), f"unchanged since {observed[0][0].isoformat()}"
    if spec.id == "payrolls":
        return prior, f"prior: {_period(spec, prior_day)}"
    scale = 100 if spec.change_units == "bp" else 1
    return (latest - prior) * scale, f"vs {_period(spec, prior_day)}"


def _tile(spec: TileSpec, today: date) -> RateTile:
    read_ = _series(spec)
    if not read_.observed:
        last = f" · last good {read_.expired_as_of.isoformat()}" if read_.expired_as_of else ""
        return RateTile(id=spec.id, label=spec.label, definition=spec.definition, publisher=spec.publisher,
                        series=spec.series, value=None, units=spec.units, change=None, change_units=spec.change_units,
                        change_basis="", period="", as_of=None, spark=[], source_url=spec.source_url,
                        availability=runtime.Availability.UNAVAILABLE, message=f"{spec.publisher} feed unavailable{last}")
    day, value = read_.observed[-1]
    change, basis = _change(spec, read_.observed)
    places = "1" if spec.units == "K" else "0.01"
    change_places = "1" if spec.change_units in {"bp", "K"} else "0.1"
    stale_line = f"Stale · {spec.publisher} feed unavailable · last good {day.isoformat()}" if read_.stale else ""
    return RateTile(
        id=spec.id, label=spec.label, definition=spec.definition, publisher=spec.publisher, series=spec.series,
        value=float(_round(value, places)), value_low=float(_round(read_.low[-1][1], places)) if read_.low else None,
        units=spec.units, change=None if change is None else float(_round(change, change_places)),
        change_units=spec.change_units, change_basis=basis, period=_period(spec, day), as_of=day,
        preliminary=day in read_.preliminary, spark=_spark(read_.observed, day), source_url=spec.source_url,
        availability=runtime.Availability.DEGRADED if read_.stale else runtime.Availability.HEALTHY,
        stale=read_.stale, message=stale_line)


SOURCES = [NYFED_SOURCE, BOARD_SOURCE, BLS_SOURCE]


def rates_view(today: date | None = None) -> RatesOut:
    today = today or public_data.today()
    tiles = [_tile(spec, today) for spec in SPECS]
    dated = [tile.as_of for tile in tiles if tile.as_of]
    missing = sum(tile.availability is runtime.Availability.UNAVAILABLE for tile in tiles)
    stale = sum(tile.stale for tile in tiles)
    base = public_data.provenance(SOURCES, label="Rates feeds", units="% · bp · pp · K",
                                  as_of=max(dated) if dated else None, retrieved_at=None)
    if base.is_synthetic or not dated:
        return RatesOut(tiles=tiles, provenance=base)
    if missing or stale:
        parts = [f"{missing} of {len(tiles)} tiles unavailable" if missing else "",
                 f"{stale} stale" if stale else ""]
        base = base.model_copy(update={"availability": runtime.Availability.DEGRADED,
                                       "message": " · ".join(part for part in parts if part)})
    return RatesOut(tiles=tiles, provenance=base)


def rate_history(tile_id: str, range_key: MarketRange, today: date | None = None) -> SeriesOut:
    spec = SPEC_BY_ID.get(tile_id)
    if spec is None or range_key not in {"1Y", "5Y", "MAX"}:
        raise ValueError("Choose a rates tile and a 1Y, 5Y or MAX range.")
    today = today or public_data.today()
    start = public_data.range_start(range_key, today)
    # Daily NY Fed rates fetch the longer window only when it is asked for.
    nyfed_start = None if range_key == "1Y" else max(start, NYFED_START["sofr" if spec.id == "sofr" else "effr"])
    read_ = _series(spec, nyfed_start if spec.publisher == "NY Fed" and not public_data.is_demo() else None)
    points = [SeriesPoint(date=day, value=float(value)) for day, value in read_.observed if day >= start]
    sampling = None
    if spec.period_kind == "day" and range_key == "MAX":
        points, sampling = public_data.weekly(points), "weekly (last observation of each week)"
    units = {"bp": "%", "pp": "%", "K": "K"}[spec.change_units]
    as_of = points[-1].date if points else None
    return SeriesOut(id=spec.id, label=spec.label, units=units, range=range_key, sampling=sampling, points=points,
                     provenance=public_data.provenance(
                         [{"NY Fed": NYFED_SOURCE, "Fed Board": BOARD_SOURCE, "BLS": BLS_SOURCE}[spec.publisher]],
                         label=f"{spec.publisher} feed", units=units, as_of=as_of, retrieved_at=read_.retrieved_at,
                         stale=read_.stale, error=read_.error, withdrawn_as_of=read_.expired_as_of, today=today))
