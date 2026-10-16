"""NRG: U.S. petroleum stocks and crude production from the EIA (API v2).

Weekly Petroleum Status Report series, EIA's own survey data (public
domain): commercial crude oil stocks excluding the SPR, total gasoline and
distillate fuel oil stocks, and crude oil field production. Each week is set
against its 5-year range: the observations within three days of the same
date one to five years earlier, so the current year is excluded. EIA asks
for an acknowledgment with the publication date; the release date comes from
the "Release Date:" line of EIA's weekly stocks table page.

Spot prices (WTI, Brent, Henry Hub) are not shown: EIA sources them from
Refinitiv, an LSEG business, so they wait on gate G25.
"""
from __future__ import annotations

import bisect
import json
import math
import os
import re
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from api.markets_schemas import BandPoint, BandSeriesOut, EnergyOut, EnergyRow, MarketRange, SourceRef
from api.services import public_data
from api.services.public_cache import LastGoodCache, Outcome
from api.services.public_source import Fetched, SourceError, read

EIA_URL = "https://api.eia.gov/v2/{route}/data/"
RELEASE_URL = "https://www.eia.gov/dnav/pet/pet_stoc_wstk_dcu_nus_w.htm"
LABEL = "EIA feed"
STOCKS_ROUTE = "petroleum/stoc/wstk"
PRODUCTION_ROUTE = "petroleum/sum/sndw"


@dataclass(frozen=True)
class Spec:
    id: str
    label: str
    definition: str
    series: str
    route: str
    kind: Literal["stocks", "production"]
    eia_units: str


SPECS: tuple[Spec, ...] = (
    Spec("crude", "Crude ex SPR", "U.S. commercial crude oil ending stocks, excluding the Strategic Petroleum Reserve",
         "WCESTUS1", STOCKS_ROUTE, "stocks", "MBBL"),
    Spec("gasoline", "Gasoline", "U.S. ending stocks of total gasoline (finished and blending components)",
         "WGTSTUS1", STOCKS_ROUTE, "stocks", "MBBL"),
    Spec("distillate", "Distillate", "U.S. ending stocks of distillate fuel oil",
         "WDISTUS1", STOCKS_ROUTE, "stocks", "MBBL"),
    Spec("production", "Crude output", "U.S. field production of crude oil, weekly estimate",
         "WCRFPUS2", PRODUCTION_ROUTE, "production", "MBBL/D"),
)
_SPECS = {spec.id: spec for spec in SPECS}
# Stocks arrive in thousand barrels and are shown in million; production
# arrives and is shown in thousand barrels per day.
UNITS: dict[str, Literal["M bbl", "K b/d"]] = {"stocks": "M bbl", "production": "K b/d"}
_SCALE = {"stocks": 1000.0, "production": 1.0}

Series = dict[date, float]


def source(release: date | None) -> SourceRef:
    when = f" ({release:%b} {release.day}, {release.year})" if release else ""
    return SourceRef(
        id="eia-wpsr", publisher="U.S. Energy Information Administration", name="Weekly Petroleum Status Report",
        page_url="https://www.eia.gov/petroleum/supply/weekly/",
        terms_url="https://www.eia.gov/about/copyrights_reuse.php",
        notices=[f"Source: U.S. Energy Information Administration{when}."])


def parse_eia(payload: object, specs: list[Spec]) -> dict[str, Series]:
    """Values by series id and period from an API v2 data answer, in display units."""
    wanted = {spec.series: spec for spec in specs}
    response = payload["response"]  # type: ignore[index]
    rows = response["data"]
    if int(response["total"]) > len(rows):
        raise ValueError("EIA answer was cut short")
    table: dict[str, Series] = {spec.series: {} for spec in specs}
    for row in rows:
        spec = wanted.get(row["series"])
        if spec is None:
            raise ValueError("unexpected EIA series")
        if row.get("units") != spec.eia_units:
            raise ValueError("EIA units changed")
        if row["value"] is None:
            continue
        value = float(row["value"])
        if not math.isfinite(value) or value < 0:
            raise ValueError("EIA value is not a non-negative number")
        day = date.fromisoformat(row["period"])
        series = table[spec.series]
        shown = value / _SCALE[spec.kind]
        if day in series and series[day] != shown:
            raise ValueError("EIA answer repeats a week with different numbers")
        series[day] = shown
    return table


def years_back(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:  # 29 February
        return day.replace(year=day.year - years, day=28)


def five_year_band(series: Series, day: date, dates: list[date] | None = None) -> tuple[float, float, float] | None:
    """(low, high, average) of the same week in each of the five prior years.

    For each of one to five years back, the observation within three days of
    the same date counts as that year's week. Any missing year withholds the
    band rather than averaging fewer years.
    """
    dates = dates if dates is not None else sorted(series)
    values = []
    for years in range(1, 6):
        target = years_back(day, years)
        index = bisect.bisect_left(dates, target)
        near = [dates[i] for i in (index - 1, index) if 0 <= i < len(dates) and abs((dates[i] - target).days) <= 3]
        if not near:
            return None
        values.append(series[min(near, key=lambda candidate: abs((candidate - target).days))])
    return min(values), max(values), sum(values) / len(values)


def _round(value: float | None, digits: int) -> float | None:
    return None if value is None else round(value, digits)


def _row(spec: Spec, series: Series) -> EnergyRow:
    units = UNITS[spec.kind]
    digits = 3 if spec.kind == "stocks" else 0
    base = dict(id=spec.id, label=spec.label, definition=spec.definition, series=spec.series, kind=spec.kind, units=units)
    if not series:
        return EnergyRow(**base, week_ending=None, value=None, change_1w=None, avg_5y=None, low_5y=None, high_5y=None,
                         vs_avg_pct=None, range_years=None)
    dates = sorted(series)
    latest, value = dates[-1], series[dates[-1]]
    prior = series[dates[-2]] if len(dates) > 1 and (latest - dates[-2]).days <= 8 else None
    band = five_year_band(series, latest, dates)
    low, high, average = band if band else (None, None, None)
    return EnergyRow(**base, week_ending=latest, value=_round(value, digits),
                     change_1w=None if prior is None else _round(value - prior, digits),
                     avg_5y=_round(average, digits), low_5y=_round(low, digits), high_5y=_round(high, digits),
                     vs_avg_pct=None if not average else round((value / average - 1) * 100, 1),
                     range_years=f"{latest.year - 5}–{latest.year - 1}" if band else None)


# ------------------------------------------------------------ reads


@dataclass(frozen=True)
class _Read:
    table: dict[str, Series]
    retrieved_at: datetime


# EIA's API caches answers by query. On 2026-10-16 it kept serving one
# six-year query's pre-release answer a day after the release, and a query it
# had not seen before was current but took 2–25 s when long. So the long
# history uses a stable query (usually cached, fast; a week's lag there only
# touches the band), and the last six weeks use a small query that changes
# every hour (new to EIA, about a second, current).
RECENT_DAYS = 42


def hourly_length(now: datetime) -> str:
    """A row cap that changes every hour, far above a six-week answer's rows."""
    return str(4000 + int(now.timestamp() // 3600) % 1000)


def fetch(route: str, specs: list[Spec], start: date | None, *, recent: bool = False,
          now: datetime | None = None) -> Fetched:
    """One API v2 answer (also used to record the demo samples). The key
    travels in the query parameters, which no message ever echoes."""
    key = os.environ.get("EIA_API_KEY", "").strip()
    if not key:
        raise SourceError(f"{LABEL} has no API key configured")
    params: dict[str, object] = {"api_key": key, "frequency": "weekly", "data[0]": "value",
                                 "facets[series][]": [spec.series for spec in specs],
                                 "sort[0][column]": "period", "sort[0][direction]": "asc",
                                 "length": hourly_length(now or datetime.now(timezone.utc)) if recent else "5000"}
    if start is not None:
        params["start"] = start.isoformat()
    try:
        return read("eia", LABEL, EIA_URL.format(route=route), params=params, max_bytes=1_800_000, deadline=20,
                    accept="application/json")
    except SourceError as error:
        # The API now and then answers a new query with a 504 or not at all
        # for eight seconds, then answers the same query in under a second.
        if not _transient(error):
            raise
        return read("eia", LABEL, EIA_URL.format(route=route), params=params, max_bytes=1_800_000, deadline=20,
                    accept="application/json")


def _transient(error: SourceError) -> bool:
    message = str(error)
    return "Timeout" in message or "(HTTP 50" in message


def _sample_name(route: str) -> str:
    return "eia/stocks.json" if route == STOCKS_ROUTE else "eia/production.json"


def _load(route: str, specs: list[Spec], start: date | None, recent: bool = False) -> _Read:
    if public_data.is_demo():
        body = public_data.sample(_sample_name(route)) or b"{}"
        retrieved = datetime.combine(public_data.SAMPLE_DATE, datetime.min.time())
    else:
        fetched = fetch(route, specs, start, recent=recent)
        body, retrieved = fetched.body, fetched.retrieved_at
    try:
        return _Read(parse_eia(json.loads(body), specs), retrieved)
    except (ValueError, KeyError, TypeError) as error:
        detail = str(error) if isinstance(error, ValueError) else type(error).__name__
        raise SourceError(f"{LABEL} format changed ({detail})") from None


_RELEASE = re.compile(r"(?<!Next )Release Date:\s*(\d{1,2})/(\d{1,2})/(\d{4})")


def parse_release(html: str) -> date:
    match = _RELEASE.search(html)
    if not match:
        raise ValueError("no release date on the EIA page")
    month, day, year = (int(part) for part in match.groups())
    return date(year, month, day)


def _load_release() -> date:
    if public_data.is_demo():
        body = public_data.sample("eia/release.html") or b""
    else:
        # www.eia.gov is another host than the API: its own connection slots,
        # so a page read never waits behind the four API reads.
        body = read("eia-web", LABEL, RELEASE_URL, max_bytes=600_000, deadline=20, accept="text/html",
                    read_timeout=15).body
    try:
        return parse_release(body.decode("utf-8", errors="replace"))
    except ValueError as error:
        raise SourceError(f"{LABEL} release date missing ({error})") from None


# The report is weekly (Wednesday 10:30 ET, Thursday after a Monday holiday):
# the last six weeks refresh hourly, the six-year table and longer histories
# every six hours; each is kept as last good for ten days of outage.
_recent = LastGoodCache(ttl=3600, max_age=10 * 86400, retry_after=120, maxsize=4)
_weekly = LastGoodCache(ttl=6 * 3600, max_age=10 * 86400, retry_after=300, maxsize=4)
_history = LastGoodCache(ttl=6 * 3600, max_age=10 * 86400, retry_after=300, maxsize=12)
# EIA's website can take 8–10 s to answer when busy (the API stays fast), so
# the page is read on its own thread: a request waits for it at most
# RELEASE_WAIT_SECONDS, and a slower read finishes in the background and
# fills the cache for the next request. A failed read is retried after 30
# minutes, not per request.
_release = LastGoodCache(ttl=3600, max_age=8 * 86400, retry_after=1800, maxsize=2)
_page_reader = ThreadPoolExecutor(max_workers=1, thread_name_prefix="eia-release")
RELEASE_WAIT_SECONDS = 1.5
# A week ending Friday is released five or six days later, and the next
# release comes a week after that; a holiday adds a day or two.
QUIET_AFTER_DAYS = 14


def table_start(today: date) -> date:
    """Six calendar years back: the latest year plus its five prior years."""
    return date(today.year - 6, 1, 1)


def _route_read(route: str, today: date) -> Outcome[_Read]:
    specs = [spec for spec in SPECS if spec.route == route]
    start = table_start(today)
    return _weekly.get(("weekly", public_data.is_demo(), route, start), lambda: _load(route, specs, start))


def _recent_read(route: str, today: date) -> Outcome[_Read]:
    specs = [spec for spec in SPECS if spec.route == route]
    start = today - timedelta(days=RECENT_DAYS)
    return _recent.get(("recent", public_data.is_demo(), route, start), lambda: _load(route, specs, start, recent=True))


def merged(*outcomes: Outcome[_Read]) -> dict[str, Series]:
    """Series from several reads of one route; a later read's weeks win."""
    table: dict[str, Series] = {}
    for outcome in outcomes:
        for series_id, series in (outcome.value.table if outcome.value else {}).items():
            table.setdefault(series_id, {}).update(series)
    return table


def _release_read() -> date | None:
    return _release.get(("release", public_data.is_demo()), _load_release).value


def release_now() -> date | None:
    """The cached release date, waiting briefly for a read in progress."""
    future = _page_reader.submit(_release_read)
    try:
        return future.result(timeout=RELEASE_WAIT_SECONDS)
    except FuturesTimeout:
        return None


# A week's report comes out five to ten days after the week ends (ten over
# Christmas 2025); a later release on EIA's page means the API answer is old.
RELEASE_LAG_DAYS = range(0, 11)


def match_release(week_ending: date | None, released: date | None) -> tuple[date | None, date | None]:
    """(release of ``week_ending``, newer release the answer predates)."""
    if week_ending is None or released is None or released < week_ending:
        return None, None
    if (released - week_ending).days in RELEASE_LAG_DAYS:
        return released, None
    return None, released


def energy_view(today: date | None = None) -> EnergyOut:
    today = today or public_data.today()
    routes = (STOCKS_ROUTE, PRODUCTION_ROUTE)
    # EIA can take seconds per answer: read both routes' history and recent
    # weeks in parallel (three at a time, the reader's slots per publisher),
    # while the release page is read on its own thread.
    with ThreadPoolExecutor(max_workers=3) as pool:
        long_reads = {route: pool.submit(_route_read, route, today) for route in routes}
        recent_reads = {route: pool.submit(_recent_read, route, today) for route in routes}
        page_release = release_now()
        reads = {route: (long_reads[route].result(), recent_reads[route].result()) for route in routes}
    tables = {route: merged(*pair) for route, pair in reads.items()}
    outcomes = [outcome for pair in reads.values() for outcome in pair]
    rows = [_row(spec, tables[spec.route].get(spec.series, {})) for spec in SPECS]
    weeks = [row.week_ending for row in rows if row.week_ending]
    errors = [outcome.error for outcome in outcomes if outcome.error]
    if not weeks:
        expired = [day for outcome in outcomes if outcome.expired
                   for series in outcome.expired.table.values() for day in series]
        return EnergyOut(week_ending=None, release_date=None, rows=[],
                         provenance=public_data.provenance([source(None)], label=LABEL, units="M bbl · K b/d · %",
                                                           as_of=None, retrieved_at=None,
                                                           error=errors[0] if errors else None,
                                                           withdrawn_as_of=max(expired) if expired else None))
    week = max(weeks)
    released, newer = match_release(week, page_release)
    if newer is not None:
        errors.insert(0, f"EIA answer predates its {newer.isoformat()} release")
    retrieved = [outcome.value.retrieved_at for outcome in outcomes if outcome.value]
    return EnergyOut(week_ending=week, release_date=released, rows=rows,
                     provenance=public_data.provenance(
                         [source(released)], label=LABEL, units="M bbl · K b/d · %", as_of=week,
                         retrieved_at=min(retrieved), stale=any(outcome.stale for outcome in outcomes),
                         error=errors[0] if errors else None, quiet_after_days=QUIET_AFTER_DAYS, today=today))


def energy_history(series_id: str, range_key: MarketRange, today: date | None = None) -> BandSeriesOut:
    spec = _SPECS.get(series_id)
    if spec is None:
        raise ValueError("Choose a series from the energy table.")
    today = today or public_data.today()
    if range_key in ("1M", "3M", "1Y") or public_data.is_demo():
        outcome = _route_read(spec.route, today)
    else:
        # The band needs five years before the range's first week.
        start = None if range_key == "MAX" else date(today.year - 11, 1, 1)
        outcome = _history.get(("history", public_data.is_demo(), spec.id, start), lambda: _load(spec.route, [spec], start))
    recent = _recent_read(spec.route, today)
    series = merged(outcome, recent).get(spec.series, {})
    dates = sorted(series)
    first = public_data.range_start(range_key, today)
    digits = 3 if spec.kind == "stocks" else 0
    points = []
    for day in dates:
        if day < first:
            continue
        band = five_year_band(series, day, dates)
        low, high, average = band if band else (None, None, None)
        points.append(BandPoint(date=day, value=round(series[day], digits), low=_round(low, digits),
                                high=_round(high, digits), avg=_round(average, digits)))
    expired = (outcome.expired.table if outcome.expired else {}).get(spec.series, {})
    as_of = points[-1].date if points else None
    read_ok = outcome.value or recent.value
    return BandSeriesOut(id=spec.id, label=spec.label, units=UNITS[spec.kind], range=range_key, points=points,
                         provenance=public_data.provenance(
                             [source(match_release(as_of, release_now())[0])], label=LABEL, units=UNITS[spec.kind],
                             as_of=as_of, retrieved_at=read_ok.retrieved_at if read_ok else None,
                             stale=outcome.stale or recent.stale, error=outcome.error or recent.error,
                             withdrawn_as_of=max(expired) if expired else None,
                             quiet_after_days=QUIET_AFTER_DAYS, today=today))
