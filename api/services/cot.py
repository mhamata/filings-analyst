"""COT: weekly futures positioning from the CFTC Commitments of Traders.

Positions are as of Tuesday; the CFTC publishes them on Friday at 15:30 ET
through its Public Reporting Environment (Socrata). Rates, FX and equity-index
contracts use the Legacy futures-only report (non-commercial traders); energy,
metals and grains use the Disaggregated futures-only report (managed money).
Net is reported long minus reported short; spreading positions are left out.
The 3-year percentile is the share of the weekly readings in the three years
to the latest report (that week included) at or below the latest net.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

from api.markets_schemas import CotGroup, CotOut, CotRow, MarketRange, SeriesOut, SeriesPoint, SourceRef
from api.services import public_data
from api.services.public_cache import LastGoodCache, Outcome
from api.services.public_source import Fetched, SourceError, read

Report = Literal["legacy", "disaggregated"]
# Dataset ids confirmed from publicreporting.cftc.gov/api/views/<id>.json on
# 2026-10-16: "Legacy - Futures Only" and "Disaggregated - Futures Only".
DATASETS: dict[Report, str] = {"legacy": "6dca-aqww", "disaggregated": "72hh-3qpy"}
URL = "https://publicreporting.cftc.gov/resource/{dataset}.csv"
LABEL = "CFTC feed"
_DATE, _CODE, _OI = "report_date_as_yyyy_mm_dd", "cftc_contract_market_code", "open_interest_all"
_SIDES: dict[Report, tuple[str, str]] = {
    "legacy": ("noncomm_positions_long_all", "noncomm_positions_short_all"),
    "disaggregated": ("m_money_positions_long_all", "m_money_positions_short_all"),
}
CATEGORY: dict[Report, Literal["non-commercial", "managed money"]] = {
    "legacy": "non-commercial", "disaggregated": "managed money"}
SOURCE = SourceRef(
    id="cftc-cot", publisher="U.S. Commodity Futures Trading Commission", name="Commitments of Traders, futures only",
    page_url="https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm",
    terms_url="https://www.cftc.gov/WebPolicy/index.htm",
    notices=["Source: U.S. Commodity Futures Trading Commission, Commitments of Traders."])


@dataclass(frozen=True)
class Contract:
    code: str
    label: str
    # The CFTC's market and exchange name (2026-10-06 report), for tooltips.
    market: str


@dataclass(frozen=True)
class Group:
    id: str
    label: str
    report: Report
    contracts: tuple[Contract, ...]


_CBOT, _CME, _NYMEX, _COMEX = ("CHICAGO BOARD OF TRADE", "CHICAGO MERCANTILE EXCHANGE", "NEW YORK MERCANTILE EXCHANGE",
                               "COMMODITY EXCHANGE INC.")
# Contract market codes checked against the 2026-10-06 report.
GROUPS: tuple[Group, ...] = (
    Group("rates", "Rates", "legacy", (
        Contract("042601", "2Y note", f"UST 2Y NOTE - {_CBOT}"), Contract("044601", "5Y note", f"UST 5Y NOTE - {_CBOT}"),
        Contract("043602", "10Y note", f"UST 10Y NOTE - {_CBOT}"), Contract("020601", "T-bond", f"UST BOND - {_CBOT}"),
        Contract("020604", "Ultra bond", f"ULTRA UST BOND - {_CBOT}"), Contract("134741", "3M SOFR", f"SOFR-3M - {_CME}"),
        Contract("045601", "Fed funds", f"FED FUNDS - {_CBOT}"))),
    Group("fx", "FX", "legacy", (
        Contract("099741", "EUR", f"EURO FX - {_CME}"), Contract("097741", "JPY", f"JAPANESE YEN - {_CME}"),
        Contract("096742", "GBP", f"BRITISH POUND - {_CME}"), Contract("092741", "CHF", f"SWISS FRANC - {_CME}"),
        Contract("090741", "CAD", f"CANADIAN DOLLAR - {_CME}"), Contract("232741", "AUD", f"AUSTRALIAN DOLLAR - {_CME}"),
        Contract("095741", "MXN", f"MEXICAN PESO - {_CME}"), Contract("098662", "USD index", "USD INDEX - ICE FUTURES U.S."))),
    Group("equity", "Equity", "legacy", (
        Contract("13874A", "S&P 500", f"E-MINI S&P 500 - {_CME}"), Contract("209742", "Nasdaq-100", f"NASDAQ MINI - {_CME}"),
        Contract("239742", "Russell 2000", f"RUSSELL E-MINI - {_CME}"), Contract("124603", "DJIA ×$5", f"DJIA x $5 - {_CBOT}"),
        Contract("1170E1", "VIX", "VIX FUTURES - CBOE FUTURES EXCHANGE"))),
    Group("energy", "Energy", "disaggregated", (
        Contract("067651", "WTI crude", f"WTI-PHYSICAL - {_NYMEX}"), Contract("06765T", "Brent", f"BRENT LAST DAY - {_NYMEX}"),
        Contract("023651", "Natural gas", f"NAT GAS NYME - {_NYMEX}"), Contract("111659", "RBOB", f"GASOLINE RBOB - {_NYMEX}"),
        Contract("022651", "ULSD", f"NY HARBOR ULSD - {_NYMEX}"))),
    Group("metals", "Metals", "disaggregated", (
        Contract("088691", "Gold", f"GOLD - {_COMEX}"), Contract("084691", "Silver", f"SILVER - {_COMEX}"),
        Contract("085692", "Copper", f"COPPER- #1 - {_COMEX}"), Contract("076651", "Platinum", f"PLATINUM - {_NYMEX}"))),
    Group("grains", "Grains", "disaggregated", (
        Contract("002602", "Corn", f"CORN - {_CBOT}"), Contract("005602", "Soybeans", f"SOYBEANS - {_CBOT}"),
        Contract("001602", "Wheat SRW", f"WHEAT-SRW - {_CBOT}"), Contract("001612", "Wheat HRW", f"WHEAT-HRW - {_CBOT}"),
        Contract("026603", "Soy meal", f"SOYBEAN MEAL - {_CBOT}"), Contract("007601", "Soy oil", f"SOYBEAN OIL - {_CBOT}"))),
)
_GROUPS = {group.id: group for group in GROUPS}
_CONTRACTS = {contract.code: (group, contract) for group in GROUPS for contract in group.contracts}


@dataclass(frozen=True)
class Position:
    long: int
    short: int
    open_interest: int

    @property
    def net(self) -> int:
        return self.long - self.short


Table = dict[str, dict[date, Position]]


def parse_cot_csv(text: str, report: Report, codes: set[str]) -> Table:
    """Positions by contract code and report date from a Socrata CSV answer."""
    long_field, short_field = _SIDES[report]
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    required = {_DATE, _CODE, _OI, long_field, short_field}
    if not reader.fieldnames or not required <= set(reader.fieldnames):
        raise ValueError("unexpected CFTC header")
    table: Table = {}
    for row in reader:
        code = row[_CODE].strip()
        if code not in codes:
            raise ValueError("unexpected CFTC contract")
        day = date.fromisoformat(row[_DATE][:10])
        try:
            position = Position(int(row[long_field]), int(row[short_field]), int(row[_OI]))
        except ValueError as error:
            raise ValueError("CFTC position is not a whole number") from error
        if min(position.long, position.short, position.open_interest) < 0:
            raise ValueError("CFTC position is negative")
        seen = table.setdefault(code, {})
        if day in seen and seen[day] != position:
            raise ValueError("CFTC answer repeats a report with different numbers")
        seen[day] = position
    return table


def percentile_3y(series: dict[date, Position]) -> tuple[int | None, int | None, int | None, int]:
    """(percentile, low, high, weeks) of the latest net within its three years.

    The percentile is the share of weekly readings from the three years to
    the latest report, that report included, whose net is at or below the
    latest net, rounded to a whole percent. It is withheld when the readings
    do not reach back to within three weeks of the window's start.
    """
    if not series:
        return None, None, None, 0
    latest = max(series)
    start = public_data.months_back(latest, 36)
    window = [series[day].net for day in sorted(series) if day > start]
    current = series[latest].net
    earliest = min(day for day in series if day > start)
    if (earliest - start).days > 21:
        return None, min(window), max(window), len(window)
    at_or_below = sum(1 for value in window if value <= current)
    return round(100 * at_or_below / len(window)), min(window), max(window), len(window)


def _row(group: Group, contract: Contract, series: dict[date, Position]) -> CotRow:
    category = CATEGORY[group.report]
    if not series:
        return CotRow(code=contract.code, label=contract.label, market=contract.market, group=group.id, category=category,
                      report_date=None, net=None, change_1w=None, net_pct_oi=None, percentile_3y=None, low_3y=None,
                      high_3y=None, weeks_3y=0, long=None, short=None, open_interest=None)
    dates = sorted(series)
    latest = series[dates[-1]]
    prior = series[dates[-2]] if len(dates) > 1 and (dates[-1] - dates[-2]).days <= 14 else None
    percentile, low, high, weeks = percentile_3y(series)
    share = round(100 * latest.net / latest.open_interest, 1) if latest.open_interest else None
    return CotRow(code=contract.code, label=contract.label, market=contract.market, group=group.id, category=category,
                  report_date=dates[-1], net=latest.net, change_1w=None if prior is None else latest.net - prior.net,
                  net_pct_oi=share, percentile_3y=percentile, low_3y=low, high_3y=high, weeks_3y=weeks,
                  long=latest.long, short=latest.short, open_interest=latest.open_interest)


@dataclass(frozen=True)
class _Read:
    table: Table
    retrieved_at: datetime


def _params(report: Report, codes: list[str], start: date | None) -> dict[str, str]:
    long_field, short_field = _SIDES[report]
    where = f"{_CODE} in ({', '.join(repr(code) for code in codes)})"
    if start is not None:
        where += f" AND {_DATE} >= '{start.isoformat()}T00:00:00'"
    return {"$select": ",".join([_DATE, _CODE, _OI, long_field, short_field]), "$where": where,
            "$order": f"{_DATE},{_CODE}", "$limit": "5000"}


def fetch(report: Report, codes: list[str], start: date | None) -> Fetched:
    """One CSV answer from the CFTC (also used to record the demo samples)."""
    return read("cftc", LABEL, URL.format(dataset=DATASETS[report]), params=_params(report, codes, start),
                max_bytes=1_500_000, deadline=20, accept="text/csv")


def _load(group: Group, codes: list[str], start: date | None) -> _Read:
    """Demo mode serves the group's recorded sample whatever ``codes`` asks."""
    if public_data.is_demo():
        body = public_data.sample(f"cftc/{group.id}.csv") or b""
        retrieved = datetime.combine(public_data.SAMPLE_DATE, datetime.min.time())
        codes = [contract.code for contract in group.contracts]
    else:
        fetched = fetch(group.report, codes, start)
        body, retrieved = fetched.body, fetched.retrieved_at
    try:
        return _Read(parse_cot_csv(body.decode("utf-8"), group.report, set(codes)), retrieved)
    except (UnicodeDecodeError, ValueError) as error:
        raise SourceError(f"{LABEL} format changed ({error})") from None


def group_start(today: date) -> date:
    """First day a group read covers: the month 37 months back, so the
    three-year window of a report up to two weeks old is complete."""
    return public_data.months_back(today, 37).replace(day=1)


# The CFTC publishes weekly; a group refreshes hourly and is kept as last
# good for two weeks of outage, long histories every six hours.
_groups = LastGoodCache(ttl=3600, max_age=14 * 86400, retry_after=120, maxsize=12)
_history = LastGoodCache(ttl=6 * 3600, max_age=14 * 86400, retry_after=300, maxsize=24)
# Positions are Tuesday's; Friday's release makes them ten days old by the next
# release, and a holiday can delay it three more days.
QUIET_AFTER_DAYS = 13


def _group_read(group: Group, today: date) -> Outcome[_Read]:
    start = group_start(today)
    codes = [contract.code for contract in group.contracts]
    return _groups.get(("group", public_data.is_demo(), group.id, start), lambda: _load(group, codes, start))


def cot_view(group_id: str, today: date | None = None) -> CotOut:
    group = _GROUPS.get(group_id)
    if group is None:
        raise ValueError("Choose a COT group: " + ", ".join(_GROUPS))
    today = today or public_data.today()
    outcome = _group_read(group, today)
    table = outcome.value.table if outcome.value else {}
    rows = [_row(group, contract, table.get(contract.code, {})) for contract in group.contracts]
    dates = [row.report_date for row in rows if row.report_date]
    groups = [CotGroup(id=item.id, label=item.label, category=CATEGORY[item.report]) for item in GROUPS]
    if not dates:
        expired = outcome.expired.table if outcome.expired else {}
        last = max((day for series in expired.values() for day in series), default=None)
        return CotOut(group=group.id, groups=groups, report_date=None, rows=[],
                      provenance=public_data.provenance([SOURCE], label=LABEL, units="contracts", as_of=None,
                                                        retrieved_at=None, error=outcome.error, withdrawn_as_of=last))
    report_date = max(dates)
    return CotOut(group=group.id, groups=groups, report_date=report_date, rows=rows,
                  provenance=public_data.provenance([SOURCE], label=LABEL, units="contracts", as_of=report_date,
                                                    retrieved_at=outcome.value.retrieved_at, stale=outcome.stale,
                                                    error=outcome.error, quiet_after_days=QUIET_AFTER_DAYS, today=today))


def cot_history(code: str, range_key: MarketRange, today: date | None = None) -> SeriesOut:
    found = _CONTRACTS.get(code)
    if found is None:
        raise ValueError("Choose a contract from the COT list.")
    group, contract = found
    today = today or public_data.today()
    if range_key in ("1M", "3M", "1Y") or public_data.is_demo():
        outcome = _group_read(group, today)
    else:
        start = None if range_key == "MAX" else public_data.months_back(today, 61).replace(month=1, day=1)
        outcome = _history.get(("history", public_data.is_demo(), code, start), lambda: _load(group, [code], start))
    series = (outcome.value.table if outcome.value else {}).get(code, {})
    first = public_data.range_start(range_key, today)
    points = [SeriesPoint(date=day, value=float(series[day].net)) for day in sorted(series) if day >= first]
    expired = (outcome.expired.table if outcome.expired else {}).get(code, {})
    units = f"net {CATEGORY[group.report]} contracts"
    return SeriesOut(id=code, label=contract.label, units=units, range=range_key, sampling="weekly (Tuesday positions)",
                     points=points,
                     provenance=public_data.provenance(
                         [SOURCE], label=LABEL, units="contracts", as_of=points[-1].date if points else None,
                         retrieved_at=outcome.value.retrieved_at if outcome.value else None, stale=outcome.stale,
                         error=outcome.error, withdrawn_as_of=max(expired) if expired else None,
                         quiet_after_days=QUIET_AFTER_DAYS, today=today))
