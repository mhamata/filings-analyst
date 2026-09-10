"""Calendar fixtures recovered from the full-workspace prototype.

Demo dates, confirmations, readings and exposures remain synthetic examples.
Live schedules have their own providers and availability. Filing-database
readiness selects the app mode, but never proves a calendar provider is live.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from api import runtime
from api.calendar_schemas import CalendarOut, EconomicEvent, EarningsEvent
from api.services import calendar_earnings, calendar_sources
from fa import demo_data

DEMO_AS_OF = date(2026, 9, 6)
CALENDAR_TIMEZONE = "America/New_York"

# Preserve the prototype schedule without claiming these are verified release dates.
_UPCOMING = (
    ("MU", "2026-09-23", True, "Q4 FY2026"),
    ("NFLX", "2026-10-15", True, "Q3 2026"),
    ("TSLA", "2026-10-21", True, "Q3 2026"),
    ("GOOGL", "2026-10-27", False, "Q3 2026"),
    ("F", "2026-10-27", False, "Q3 2026"),
    ("MSFT", "2026-10-28", False, "Q1 FY2027"),
    ("META", "2026-10-28", False, "Q3 2026"),
    ("HOOD", "2026-10-28", False, "Q3 2026"),
    ("AAPL", "2026-10-29", False, "Q4 FY2026"),
    ("AMZN", "2026-10-29", False, "Q3 2026"),
    ("NVDA", "2026-11-18", False, "Q3 FY2027"),
)
_ADDITIONAL_NAMES = {
    "MU": "Micron Technology, Inc.",
    "F": "Ford Motor Company",
    "HOOD": "Robinhood Markets, Inc.",
}

_ECONOMIC = (
    ("2026-09-10", "08:30", "Consumer Price Index · August", "BLS", "high", "Jul: +0.2% m/m · 2.9% y/y", "inflation", "Inflation sets the path for rates and consumer spending power."),
    ("2026-09-10", "08:30", "Initial jobless claims · weekly", "DOL", "low", "Prior week: 229k", "employment", "A weekly read on the labor market."),
    ("2026-09-11", "08:30", "Producer Price Index · August", "BLS", "medium", "Jul: +0.3% m/m", "inflation", "Pipeline pressure on the cost of goods sold."),
    ("2026-09-11", "10:00", "Consumer sentiment · September preliminary", "U. Michigan", "medium", "Aug final: 58.2", "consumer", "Households' willingness to spend."),
    ("2026-09-16", "08:30", "Retail sales · August", "Census", "high", "Jul: +0.5% m/m", "consumer", "The broadest monthly read on consumer demand."),
    ("2026-09-16", "14:00", "FOMC decision, projections and press conference", "Federal Reserve", "high", "Target range 4.25 to 4.50%", "rates", "Rates drive net interest revenues, financing demand and the discount rate on everything."),
    ("2026-09-17", "08:30", "Housing starts · August", "Census", "low", "Jul: 1.32M annualized", "none", "Construction activity; little direct exposure on this watchlist."),
    ("2026-09-24", "08:30", "GDP · Q2 third estimate", "BEA", "medium", "Second estimate: +3.0% annualized", "gdp", "The size of the economy the companies sell into."),
    ("2026-09-24", "08:30", "Durable goods orders · August", "Census", "medium", "Jul: -2.8%", "manufacturing", "Capital-goods demand and industrial supply chains."),
    ("2026-09-25", "08:30", "PCE price index, income and spending · August", "BEA", "high", "Jul core PCE: 2.8% y/y", "inflation", "The Fed's preferred inflation gauge, with spending in the same release."),
    ("2026-10-01", "10:00", "ISM Manufacturing PMI · September", "ISM", "medium", "Aug: 48.7", "manufacturing", "Factory activity and component demand."),
    ("2026-10-02", "08:30", "Employment situation · September", "BLS", "high", "Aug: +22k payrolls · 4.3% unemployment", "employment", "Jobs and wages feed consumer demand and trading activity."),
    ("2026-10-05", "10:00", "ISM Services PMI · September", "ISM", "medium", "Aug: 52.0", "consumer", "Most of the economy is services."),
    ("2026-10-07", "14:00", "FOMC minutes · September meeting", "Federal Reserve", "medium", None, "rates", "How the committee weighed the last decision."),
    ("2026-10-14", "08:30", "Consumer Price Index · September", "BLS", "high", None, "inflation", "Inflation sets the path for rates and consumer spending power."),
    ("2026-10-15", "08:30", "Retail sales · September", "Census", "high", None, "consumer", "Consumer demand into the holiday quarter."),
    ("2026-10-28", "14:00", "FOMC decision and press conference", "Federal Reserve", "high", None, "rates", "Rates drive net interest revenues and financing demand."),
    ("2026-10-29", "08:30", "GDP · Q3 advance estimate", "BEA", "high", None, "gdp", "First read on third-quarter growth."),
    ("2026-10-30", "08:30", "PCE price index, income and spending · September", "BEA", "high", None, "inflation", "The Fed's preferred inflation gauge."),
    ("2026-11-04", "08:30", "Treasury quarterly refunding announcement", "Treasury", "medium", None, "rates", "Supply of government debt and term premium."),
    ("2026-11-06", "08:30", "Employment situation · October", "BLS", "high", None, "employment", "Jobs and wages feed consumer demand."),
)
_EXPOSURE = {
    "rates": ["HOOD", "F", "TSLA", "AAPL"],
    "inflation": ["AMZN", "AAPL", "NFLX", "F", "TSLA"],
    "consumer": ["AMZN", "AAPL", "TSLA", "NFLX", "F"],
    "employment": ["AMZN", "HOOD", "F"],
    "manufacturing": ["MU", "NVDA", "F", "TSLA"],
    "gdp": ["AAPL", "MSFT", "NVDA", "HOOD", "TSLA", "AMZN", "META", "GOOGL", "F", "MU", "NFLX"],
    "none": [],
}


def _growth_streak(ticker: str) -> int:
    values = demo_data.series(ticker, "revenue")
    streak = 0
    for index in range(len(values) - 1, 3, -1):
        if values[index] <= values[index - 4]:
            break
        streak += 1
    return streak


def _demo_earnings() -> list[EarningsEvent]:
    events = []
    for ticker, scheduled_date, confirmed, period in _UPCOMING:
        # The calendar and company console must show the same synthetic figures.
        # Missing company/risk fixtures remain null rather than becoming zeroes.
        context = demo_data.overview(ticker) if ticker in demo_data.COMPANIES else {}
        event = EarningsEvent(
            id=f"earnings-{ticker}-{scheduled_date}", ticker=ticker,
            company=context.get("name") or _ADDITIONAL_NAMES[ticker],
            date=scheduled_date, time="Before open" if ticker == "F" else "After close",
            fiscal_period=period, context_period=context.get("period"),
            status="confirmed" if confirmed else "expected",
            revenue_b=context.get("revenue_b"), revenue_yoy=context.get("revenue_yoy"),
            eps=context.get("eps"), growth_streak=_growth_streak(ticker) if context else None,
            new_risks=None, source_url=None,
            expected_filings=("8-K release same day · 10-K within about 30 days" if period.startswith("Q4")
                              else "8-K release same day · 10-Q within about 5 days"),
        )
        events.append(event)
        if not context:
            continue
        release = next((filing for filing in demo_data.filings_for(ticker)
                        if filing["form"] == "8-K"), None)
        if release is None:
            continue
        reported_date = datetime.strptime(release["date"], "%b %d, %Y").date()
        # A demo EDGAR index link is not evidence of a real earnings event.
        events.append(event.model_copy(update={
            "id": f"earnings-{ticker}-{reported_date.isoformat()}",
            "date": reported_date, "time": "Reported", "status": "reported",
            "fiscal_period": context["period"], "expected_filings": None,
            "growth_streak": None,
        }))
    return sorted(events, key=lambda event: (event.date, event.ticker))


def _demo_economic() -> list[EconomicEvent]:
    return [EconomicEvent(
        id=f"economic-{scheduled_date}-{time.replace(':', '')}-{topic}-{index}",
        date=scheduled_date, time=time, title=title, agency=agency,
        importance=importance, previous=previous, description=description,
        topic=topic, exposed_tickers=_EXPOSURE[topic], source_url=None,
    ) for index, (scheduled_date, time, title, agency, importance, previous,
                  topic, description) in enumerate(_ECONOMIC)]


def calendar_view(tickers: tuple[str, ...] | None = None, *, include_earnings: bool = True) -> CalendarOut:
    """Serve only the data allowed by the already resolved app trust mode."""
    if runtime.runtime_status().effective_mode is not runtime.AppMode.DEMO:
        today = datetime.now(ZoneInfo(CALENDAR_TIMEZONE)).date()
        # An empty UI selection must not widen into default-company provider,
        # indexed-filing or official-IR reads just to retain economic dates.
        if not include_earnings:
            economic, feeds = calendar_sources.economic_calendar(today)
            healthy = bool(feeds) and all(feed.availability is runtime.Availability.HEALTHY for feed in feeds)
            availability = (runtime.Availability.HEALTHY if healthy else runtime.Availability.DEGRADED if economic else runtime.Availability.UNAVAILABLE)
            return CalendarOut(earnings=[], economic=economic, source="PUBLISHED ECONOMIC SCHEDULES",
                availability=availability, is_synthetic=False, feeds=feeds,
                message="Economic schedules only. No companies were requested for earnings; schedule rows do not establish published readings or company exposure.",
                as_of=today, coverage_start=today - timedelta(days=7), coverage_end=today + timedelta(days=90))
        # Independent calendar providers remain useful when the filing database is down.
        symbols = tuple(sorted(set(tickers or calendar_earnings.DEFAULT_COMPANIES)))
        from api.services import calendar_announcements, calendar_company_ir
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix="calendar") as pool:
            economic_future = pool.submit(calendar_sources.economic_calendar, today)
            earnings_future = pool.submit(calendar_earnings.earnings_calendar, symbols, today)
            announcement_future = pool.submit(calendar_announcements.confirmed_earnings, symbols, today)
            official_future = pool.submit(calendar_company_ir.official_earnings, symbols, today)
            economic, economic_feeds = economic_future.result()
            earnings, earnings_feed = earnings_future.result()
            confirmed, announcement_feed = announcement_future.result()
            official, official_feed = official_future.result()
        confirmed, conflicts = calendar_company_ir.reconcile_confirmations([*confirmed, *official],
            [*announcement_feed.confirmation_conflicts, *official_feed.confirmation_conflicts])
        if conflicts:
            notice = f" Conflicting company announcement dates or periods for {', '.join(conflicts)}; confirmation withheld."
            announcement_feed = announcement_feed.model_copy(update={"availability": runtime.Availability.DEGRADED, "message": announcement_feed.message+notice})
            official_feed = official_feed.model_copy(update={"availability": runtime.Availability.DEGRADED, "message": official_feed.message+notice})
            earnings = [event.model_copy(update={"data_note": (event.data_note or "")+notice}) if event.ticker in conflicts else event for event in earnings]
        earnings = calendar_announcements.merge_upcoming(earnings, confirmed)
        feeds = [earnings_feed, announcement_feed, official_feed, *economic_feeds]
        available = sum(feed.availability is runtime.Availability.HEALTHY for feed in feeds)
        availability = (runtime.Availability.HEALTHY if available == len(feeds)
                        else runtime.Availability.DEGRADED if economic or earnings
                        else runtime.Availability.UNAVAILABLE)
        return CalendarOut(
            earnings=earnings, economic=economic, source="PUBLISHED SCHEDULES · COMPANY ANNOUNCEMENTS · PROVIDER ESTIMATES",
            availability=availability, is_synthetic=False, feeds=feeds,
            message=("Economic dates come from agency schedules. Earnings dates distinguish explicit company announcements from provider estimates. "
                     "Company announcement coverage is limited to inspected indexed filings and the supported official Micron source; a missing confirmation does not establish that no announcement exists. "
                     "Schedule sources cover BEA, Census, BLS, selected Federal Reserve releases, Michigan's next notice, ISM, DOL's dated holiday exceptions and Treasury's next refunding announcement, subject to each feed's source status and limits. "
                     "Published economic readings and reported earnings are available in their separate views when supported sources exist. Schedule rows do not supply previous/actual readings or establish company exposure. "
                     + ("Some sources are unavailable; see source status." if available != len(feeds) else "")),
            as_of=today, coverage_start=today - timedelta(days=7), coverage_end=today + timedelta(days=90),
        )
    return CalendarOut(
        earnings=[event for event in _demo_earnings() if tickers is None or event.ticker in tickers] if include_earnings else [], economic=_demo_economic(),
        source="DEMO · SYNTHETIC", availability=runtime.Availability.HEALTHY,
        is_synthetic=True, as_of=DEMO_AS_OF,
        message=("Synthetic demo: dates, confirmation statuses, release times, financial figures, "
                 "previous readings, filing timelines and company exposures are illustrative, "
                 "not verified live data. Reference date: September 6, 2026."),
    )
