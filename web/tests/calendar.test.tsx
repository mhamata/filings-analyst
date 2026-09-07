// Exercise the calendar as a research workspace: filters and week navigation
// must describe the same events, and research keeps the existing chat route.
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { CalendarOut, EconomicEvent, EarningsEvent } from "../src/features/calendar/models";

const calendarQuery = vi.hoisted(() => ({
  value: {
    data: undefined as CalendarOut | undefined,
    isLoading: false,
    isError: false,
    error: null as Error | null,
    refetch: vi.fn().mockResolvedValue(undefined),
  },
}));

vi.mock("../src/features/calendar/useCalendar", () => ({ useCalendar: () => calendarQuery.value }));
vi.mock("../src/features/economic-releases/EconomicReleaseHistory", () => ({ EconomicReleaseHistory: () => <section aria-label="Published economic readings">Dated source readings</section> }));
vi.mock("../src/features/reported-earnings/ReportedEarningsHistory", () => ({ ReportedEarningsHistory: ({ tickers }: { tickers: string[] }) => <section aria-label="Reported earnings history">Indexed earnings for {tickers.join(", ")}</section> }));

import { CalendarTab } from "../src/features/calendar/CalendarTab";
import { CalendarPreview } from "../src/features/calendar/CalendarPreview";
import { addDays, dateLabel, inWeek, mondayOf } from "../src/features/calendar/models";
import { useSavedEvents } from "../src/features/calendar/savedEvents";
import { DEFAULT_CALENDAR_VIEW, useCalendarView } from "../src/features/calendar/viewState";
import { useChatStore } from "../src/state/chat";
import { useAppStore } from "../src/state/store";
import { useEconomicReleaseState } from "../src/features/economic-releases/state";

const originalAsk = useChatStore.getState().ask;
const ask = vi.fn<typeof originalAsk>().mockResolvedValue(undefined);

function earnings(id: string, ticker: string, date: string, status: EarningsEvent["status"] = "expected"): EarningsEvent {
  return {
    id, ticker, company: `${ticker} Example Company`, date, status,
    time: status === "reported" ? "Reported" : "After close",
    fiscal_period: "FY2026 Q3", context_period: "FY2026 Q2",
    revenue_b: 12.5, revenue_yoy: 0.032, eps: 1.24,
    growth_streak: 4, new_risks: 2, expected_filings: "Example 10-Q expected after earnings.",
    source_url: null,
  };
}

function economic(id: string, date: string, title: string, importance: EconomicEvent["importance"]): EconomicEvent {
  return {
    id, date, title, importance, time: "08:30", agency: "Example agency",
    previous: "2.7%", description: "Example economic release.", topic: "inflation",
    exposed_tickers: ["AAPL", "TSLA"], source_url: null,
  };
}

function calendar(): CalendarOut {
  return {
    earnings: [
      earnings("outside-watchlist", "TSLA", "2026-09-10"),
      earnings("apple-first", "AAPL", "2026-09-16"),
      earnings("microsoft-first", "MSFT", "2026-09-18", "confirmed"),
      earnings("apple-next", "AAPL", "2026-09-22"),
      earnings("apple-reported", "AAPL", "2026-08-27", "reported"),
      earnings("stale-unreported", "MSFT", "2026-09-04"),
    ],
    economic: [
      economic("employment", "2026-09-09", "Employment survey", "medium"),
      economic("inflation", "2026-09-17", "Inflation release", "high"),
      economic("housing", "2026-09-18", "Housing survey", "low"),
    ],
    source: "demo_calendar", availability: "healthy", is_synthetic: true,
    message: "A synthetic schedule for the demo.", as_of: "2026-09-07", timezone: "America/New_York",
  };
}

beforeEach(() => {
  useChatStore.getState().reset();
  useChatStore.setState({ ask, streaming: false, mobile: "nav" });
  useAppStore.setState({ ticker: "NVDA", watchlist: ["AAPL", "MSFT"], workTab: "calendar", evidenceOpen: false });
  useSavedEvents.setState({ ids: [] });
  useCalendarView.setState(DEFAULT_CALENDAR_VIEW);
  calendarQuery.value = { data: calendar(), isLoading: false, isError: false, error: null, refetch: vi.fn().mockResolvedValue(undefined) };
  ask.mockClear();
});

afterEach(() => {
  cleanup();
  useChatStore.setState({ ask: originalAsk });
  useSavedEvents.setState({ ids: [] });
  vi.unstubAllEnvs();
});

describe("calendar filters and weeks", () => {
  it("keeps a partial source warning visible while the full policy and evidence can be opened", () => {
    calendarQuery.value.data = { ...calendar(), is_synthetic: false, availability: "degraded", source: "Official schedules",
      message: "Some dates come from issuer announcements; other dates remain estimates.", coverage_start: "2026-09-01", coverage_end: "2026-09-30",
      feeds: [
        { id: "available", name: "Official release calendar", availability: "healthy", event_count: 2, checked_at: "2026-09-07T12:00:00Z", source_url: "https://example.com/calendar", message: "Two published release dates." },
        { id: "missing", name: "Issuer schedule", availability: "unavailable", event_count: 0, checked_at: "invalid", source_url: "javascript:alert(1)", message: "Issuer dates could not be verified." },
      ] };
    render(<CalendarTab />);
    expect(screen.getByText("Some sources are unavailable; available events are shown.")).toBeVisible();
    expect(screen.getByText(calendarQuery.value.data.message)).not.toBeVisible();
    fireEvent.click(screen.getByText("Sources and coverage · 1 of 2 available"));
    expect(screen.getByText(calendarQuery.value.data.message)).toBeVisible();
    expect(screen.getByText(/Schedule window: Sep 1, 2026–Sep 30, 2026/)).toBeVisible();
    expect(screen.getByRole("link", { name: "Original source ↗" })).toHaveAttribute("href", "https://example.com/calendar");
    expect(screen.getByText(/Issuer dates could not be verified/)).toBeVisible();
    expect(screen.getByText(/Time unavailable/)).toBeVisible();
  });

  it("keeps a published date when its release clock is unverified", () => {
    calendarQuery.value.data!.economic = [
      { ...economic("unknown", "2026-09-09", "Unknown-clock release", "high"), time: null },
      economic("known", "2026-09-09", "Dated morning release", "high"),
    ];
    useCalendarView.setState({ kind: "economic" });
    render(<CalendarTab />);
    const rows = screen.getAllByRole("article");
    expect(rows.map((row) => row.textContent)).toEqual([expect.stringContaining("Dated morning release"), expect.stringContaining("Unknown-clock release")]);
    expect(rows[1]).toHaveTextContent("Release time unverified");
    expect(rows[1]).not.toHaveTextContent("null ET");
  });

  it("labels an unverified clock in the calendar preview without claiming Eastern time", () => {
    calendarQuery.value.data!.economic = [{ ...economic("unknown", "2026-09-09", "Unknown-clock release", "high"), time: null }];
    calendarQuery.value.data!.earnings = [];
    render(<CalendarPreview />);
    const preview = screen.getByRole("button", { name: /Unknown-clock release/ });
    expect(preview).toHaveTextContent("Release time unverified");
    expect(preview).not.toHaveTextContent("Eastern Time");
  });

  it("opens indexed reported earnings even when the upcoming schedule fails", () => {
    calendarQuery.value = { ...calendarQuery.value, data: undefined, isError: true, error: new Error("Schedule unavailable") };
    render(<CalendarTab />);
    fireEvent.change(screen.getByRole("combobox", { name: "Earnings period" }), { target: { value: "reported" } });
    expect(screen.getByRole("region", { name: "Reported earnings history" })).toHaveTextContent("AAPL, MSFT");
    expect(screen.queryByText("Schedule unavailable")).not.toBeInTheDocument();
  });

  it("keeps an empty reported watchlist empty instead of substituting other companies", () => {
    calendarQuery.value.data = { ...calendar(), is_synthetic: false };
    useAppStore.setState({ watchlist: [] });
    useCalendarView.setState({ period: "reported" });
    render(<CalendarTab />);
    expect(screen.getByRole("region", { name: "Reported earnings history" })).toHaveTextContent(/^Indexed earnings for$/);
  });

  it("opens the earliest watchlist week and excludes past unreported earnings", () => {
    render(<CalendarTab />);
    expect(screen.getByRole("heading", { name: "Week of Sep 14, 2026" })).toBeInTheDocument();
    expect(screen.getAllByRole("article").map((article) => article.getAttribute("aria-label"))).toEqual([
      "AAPL earnings on Sep 16, 2026", "MSFT earnings on Sep 18, 2026",
    ]);
    expect(screen.getByText("2 events this week · 3 in this schedule")).toBeInTheDocument();
    expect(screen.getByText("DEMO · SYNTHETIC SCHEDULE")).toBeInTheDocument();
  });

  it("resets the selected week when all companies reveal an earlier event", () => {
    render(<CalendarTab />);
    fireEvent.click(screen.getByRole("button", { name: "Next week" }));
    fireEvent.click(screen.getByRole("button", { name: "All demo companies" }));
    expect(screen.getByRole("heading", { name: "Week of Sep 7, 2026" })).toBeInTheDocument();
    expect(screen.getByRole("article", { name: "TSLA earnings on Sep 10, 2026" })).toBeInTheDocument();
    expect(screen.getByText("1 event this week · 4 in this schedule")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Watchlist" }));
    expect(screen.getByRole("heading", { name: "Week of Sep 14, 2026" })).toBeInTheDocument();
  });

  it("moves the event list and summary together with the selected week", () => {
    render(<CalendarTab />);
    fireEvent.click(screen.getByRole("button", { name: "Next week" }));
    expect(screen.getByRole("heading", { name: "Week of Sep 21, 2026" })).toBeInTheDocument();
    expect(screen.getAllByRole("article")).toHaveLength(1);
    expect(screen.getByRole("article", { name: "AAPL earnings on Sep 22, 2026" })).toBeInTheDocument();
    expect(screen.getByText("1 event this week · 3 in this schedule")).toBeInTheDocument();
    expect(screen.queryByRole("article", { name: "MSFT earnings on Sep 18, 2026" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Previous week" }));
    expect(screen.getByText("2 events this week · 3 in this schedule")).toBeInTheDocument();
  });

  it("shows an empty week and can return to the next scheduled week", () => {
    render(<CalendarTab />);
    fireEvent.click(screen.getByRole("button", { name: "Demo date" }));
    expect(screen.getByText("No events scheduled for this week.")).toBeInTheDocument();
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    expect(screen.getByText("0 events this week · 3 in this schedule")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next scheduled week" }));
    expect(screen.getAllByRole("article")).toHaveLength(2);
  });

  it("switches to economic releases without retaining the earnings week", () => {
    render(<CalendarTab />);
    fireEvent.click(screen.getByRole("button", { name: "Economic" }));
    expect(screen.getByRole("heading", { name: "Week of Sep 7, 2026" })).toBeInTheDocument();
    expect(screen.getByRole("article", { name: "Employment survey on Sep 9, 2026" })).toBeInTheDocument();
    expect(screen.queryByRole("article", { name: /earnings on/ })).not.toBeInTheDocument();
    expect(screen.getByText("1 event this week · 3 in this schedule")).toBeInTheDocument();
  });

  it("shows only high importance events and jumps to the first matching week", () => {
    render(<CalendarTab />);
    fireEvent.click(screen.getByRole("button", { name: "Economic" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "High importance only" }));
    expect(screen.getByRole("heading", { name: "Week of Sep 14, 2026" })).toBeInTheDocument();
    expect(screen.getAllByRole("article").map((article) => article.getAttribute("aria-label"))).toEqual(["Inflation release on Sep 17, 2026"]);
    expect(screen.getByText("1 event this week · 1 in this schedule")).toBeInTheDocument();
  });

  it("opens the latest reported week and offers the earnings research action", () => {
    render(<CalendarTab />);
    fireEvent.change(screen.getByRole("combobox", { name: "Earnings period" }), { target: { value: "reported" } });
    expect(screen.getByRole("heading", { name: "Week of Aug 24, 2026" })).toBeInTheDocument();
    expect(screen.getByRole("article", { name: "AAPL earnings on Aug 27, 2026" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ask about earnings" }));
    expect(ask).toHaveBeenCalledWith("What did AAPL's latest earnings release say?");
  });

  it("saves an event in this browser and removes it from saved results when toggled off", () => {
    render(<CalendarTab />);
    const apple = screen.getByRole("article", { name: "AAPL earnings on Sep 16, 2026" });
    fireEvent.click(within(apple).getByRole("button", { name: "Save event" }));
    expect(useSavedEvents.getState().ids).toEqual(["apple-first"]);
    expect(within(apple).getByRole("button", { name: "Saved in this browser" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("checkbox", { name: "Saved only" }));
    expect(screen.getByText("1 event this week · 1 in this schedule")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Saved in this browser" }));
    expect(screen.getByText("No events match these filters.")).toBeInTheDocument();
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    expect(useSavedEvents.getState().ids).toEqual([]);
  });

  it("shows an empty watchlist without pretending other companies are watched", () => {
    useAppStore.setState({ watchlist: [] });
    render(<CalendarTab />);
    expect(screen.getByText("No events match these filters.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next scheduled week" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "All demo companies" }));
    expect(screen.getByRole("article", { name: "TSLA earnings on Sep 10, 2026" })).toBeInTheDocument();
  });

  it("moves keyboard focus to the event details when a week event is activated", () => {
    render(<CalendarTab />);
    const eventDetails = screen.getByRole("article", { name: "AAPL earnings on Sep 16, 2026" }).parentElement!;
    const scrollIntoView = vi.fn();
    eventDetails.scrollIntoView = scrollIntoView;
    const weekEvent = screen.getByRole("button", { name: "AAPL After close" });
    weekEvent.focus();
    // Native button activation must carry keyboard focus to the same details
    // that are revealed to a user navigating visually.
    fireEvent.click(weekEvent);
    expect(eventDetails).toHaveFocus();
    expect(scrollIntoView).toHaveBeenCalledOnce();
  });

  it.each([
    [0.032, "+3.2%"],
    [-0.042, "-4.2%"],
    [0, "0%"],
  ])("renders a revenue growth fraction of %s as %s", (growth, expected) => {
    calendarQuery.value.data!.earnings.find((event) => event.id === "apple-first")!.revenue_yoy = growth;
    render(<CalendarTab />);
    expect(screen.getByRole("article", { name: "AAPL earnings on Sep 16, 2026" })).toHaveTextContent(`revenue $12.5B (${expected} y/y)`);
  });
});

describe("calendar research actions", () => {
  it("selects the event company before asking its filing question and opening Ask", () => {
    ask.mockImplementationOnce(async () => {
      expect(useAppStore.getState().ticker).toBe("AAPL");
      expect(useAppStore.getState().workTab).toBe("ask");
    });
    render(<CalendarTab />);
    fireEvent.click(within(screen.getByRole("article", { name: "AAPL earnings on Sep 16, 2026" })).getByRole("button", { name: "Ask what changed" }));
    expect(ask).toHaveBeenCalledWith("What changed in AAPL's risk factors between its two latest 10-Ks?");
    expect(useChatStore.getState().mobile).toBe("work");
  });

  it("opens the selected company evidence pane from its ticker", () => {
    render(<CalendarTab />);
    fireEvent.click(screen.getByRole("button", { name: "Open MSFT company" }));
    expect(useAppStore.getState().ticker).toBe("MSFT");
    expect(useAppStore.getState().evidenceOpen).toBe(true);
    expect(useChatStore.getState().etab).toBe("company");
    expect(useChatStore.getState().mobile).toBe("evid");
    expect(ask).not.toHaveBeenCalled();
  });

  it("asks about economic exposure only for companies on the watchlist", () => {
    render(<CalendarTab />);
    fireEvent.click(screen.getByRole("button", { name: "Economic" }));
    expect(screen.queryByRole("button", { name: "Ask about TSLA exposure to inflation" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ask about AAPL exposure to inflation" }));
    expect(useAppStore.getState().ticker).toBe("AAPL");
    expect(useAppStore.getState().workTab).toBe("ask");
    expect(ask).toHaveBeenCalledWith("What do AAPL's filed risk factors and market-risk disclosures say about inflation?");
  });

  it("keeps the economic filter and selected week when returning from research", () => {
    calendarQuery.value.data!.economic.push(economic("next-inflation", "2026-09-23", "Next inflation release", "high"));
    const view = render(<CalendarTab />);
    fireEvent.click(screen.getByRole("button", { name: "Economic" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "High importance only" }));
    fireEvent.click(screen.getByRole("button", { name: "Next week" }));
    fireEvent.click(screen.getByRole("button", { name: "Ask about AAPL exposure to inflation" }));
    expect(useAppStore.getState().workTab).toBe("ask");
    expect(ask).toHaveBeenCalledWith("What do AAPL's filed risk factors and market-risk disclosures say about inflation?");

    view.unmount();
    useAppStore.setState({ workTab: "calendar" });
    render(<CalendarTab />);
    expect(screen.getByRole("button", { name: "Economic" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("checkbox", { name: "High importance only" })).toBeChecked();
    expect(screen.getByRole("heading", { name: "Week of Sep 21, 2026" })).toBeInTheDocument();
    expect(screen.getByRole("article", { name: "Next inflation release on Sep 23, 2026" })).toBeInTheDocument();
    expect(screen.getByText("1 event this week · 2 in this schedule")).toBeInTheDocument();
  });

  it("holds research actions while another answer streams", () => {
    useChatStore.setState({ streaming: true });
    render(<CalendarTab />);
    const apple = within(screen.getByRole("article", { name: "AAPL earnings on Sep 16, 2026" }));
    expect(apple.getByRole("button", { name: "Ask what changed" })).toBeDisabled();
    expect(apple.getByRole("button", { name: "Revenue mix" })).toBeDisabled();
    fireEvent.click(apple.getByRole("button", { name: "Revenue mix" }));
    expect(ask).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Economic" }));
    expect(screen.getByRole("button", { name: "Ask about AAPL exposure to inflation" })).toBeDisabled();
  });
});

describe("calendar availability", () => {
  it("keeps published readings reachable when the schedule request fails", () => {
    calendarQuery.value.isError = true;
    calendarQuery.value.error = new Error("The schedule is unavailable.");
    render(<CalendarTab />);
    fireEvent.click(screen.getByRole("button", { name: "Economic" }));
    fireEvent.click(screen.getByRole("button", { name: "Published readings" }));
    expect(screen.getByRole("region", { name: "Published economic readings" })).toBeInTheDocument();
  });
  it("keeps an active estimated date range visible across the current week", () => {
    calendarQuery.value.data = { ...calendar(), is_synthetic: false, earnings: [{ ...earnings("window", "AAPL", "2026-09-04"), date_end: "2026-09-10", data_note: "Provider date range; not confirmed." }] };
    render(<CalendarTab />);
    expect(screen.getByRole("heading", { name: "Week of Sep 7, 2026" })).toBeInTheDocument();
    expect(screen.getByText("through Sep 10, 2026")).toBeInTheDocument();
    expect(screen.getByRole("article")).toHaveTextContent("Provider date range; not confirmed.");
    expect(screen.getByText("1 event this week · 1 in this schedule")).toBeInTheDocument();
  });

  it("does not display event data when live feeds are unavailable", () => {
    calendarQuery.value.data = { ...calendar(), is_synthetic: false, availability: "unavailable", source: "Live calendar", message: "Feeds are not connected." };
    render(<CalendarTab />);
    expect(screen.getByRole("heading", { name: "Live calendar sources are unavailable" })).toBeInTheDocument();
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    // Source-independent navigation still offers the published-readings view.
    expect(screen.getByRole("group", { name: "Calendar type" })).toBeInTheDocument();
    expect(screen.queryByText("DEMO · SYNTHETIC SCHEDULE")).not.toBeInTheDocument();
  });

  it("shows a retryable transport error without rendering cached event data", () => {
    calendarQuery.value.isError = true;
    calendarQuery.value.error = new Error("The calendar request timed out.");
    render(<CalendarTab />);
    expect(screen.getByRole("alert")).toHaveTextContent("The calendar request timed out.");
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry calendar" }));
    expect(calendarQuery.value.refetch).toHaveBeenCalledOnce();
  });

  it("shows loading status without displaying cached event data", () => {
    calendarQuery.value.isLoading = true;
    render(<CalendarTab />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading the calendar");
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
  });

  it("waits for the runtime mode when no calendar data is available", () => {
    calendarQuery.value.data = undefined;
    render(<CalendarTab />);
    expect(screen.getByRole("status")).toHaveTextContent("Waiting for the workspace data mode.");
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
  });
});

it("opens published claims from a live DOL exception without creating a question", () => {
  calendarQuery.value.data = { ...calendar(), is_synthetic: false, economic: [{
    ...economic("claims-exception", "2026-09-09", "Initial jobless claims · weekly", "low"),
    agency: "DOL", topic: "employment", exposed_tickers: [], previous: null,
  }] };
  useCalendarView.setState({ kind: "economic" });
  render(<CalendarTab />);
  fireEvent.click(screen.getByRole("button", { name: "Inspect earlier published readings" }));
  expect(useEconomicReleaseState.getState().family).toBe("jobless_claims");
  expect(screen.getByRole("region", { name: "Published economic readings" })).toBeVisible();
  expect(ask).not.toHaveBeenCalled();
});

describe("calendar dates", () => {
  it.each([
    ["2026-03-08", 1, "2026-03-09"],
    ["2026-11-01", 1, "2026-11-02"],
    ["2026-12-31", 1, "2027-01-01"],
    ["2028-02-28", 1, "2028-02-29"],
  ])("advances %s by %i calendar day without a daylight-saving or month-boundary shift", (date, count, expected) => {
    expect(addDays(date, count)).toBe(expected);
  });

  it.each(["America/Los_Angeles", "Pacific/Auckland"])("keeps date-only labels unchanged in %s", (timezone) => {
    vi.stubEnv("TZ", timezone);
    expect(dateLabel("2026-09-07")).toBe("Sep 7, 2026");
    expect(dateLabel("2026-09-07", true)).toBe("Mon, Sep 7");
  });

  it("assigns Sunday to the previous Monday across a year boundary", () => {
    expect(mondayOf("2027-01-03")).toBe("2026-12-28");
  });

  it.each([
    ["2026-09-06", false],
    ["2026-09-07", true],
    ["2026-09-13", true],
    ["2026-09-14", false],
  ])("includes %s in the week only when it falls from Monday through Sunday", (date, expected) => {
    expect(inWeek(date, "2026-09-07")).toBe(expected);
  });
});

it("opens published employment from a live BLS Employment Situation schedule without creating a question", () => {
  calendarQuery.value.data = { ...calendar(), is_synthetic: false, economic: [{
    ...economic("employment-schedule", "2026-09-09", "Employment Situation", "high"),
    agency: "BLS", topic: "employment", exposed_tickers: [], previous: null,
  }] };
  useCalendarView.setState({ kind: "economic" });
  render(<CalendarTab />);
  fireEvent.click(screen.getByRole("button", { name: "Inspect earlier published readings" }));
  expect(useEconomicReleaseState.getState().family).toBe("employment");
  expect(screen.getByRole("region", { name: "Published economic readings" })).toBeVisible();
  expect(ask).not.toHaveBeenCalled();
});

it.each([
  ["Advance Monthly Sales for Retail and Food Services", "retail_sales"],
  ["New Residential Construction", "housing_starts"],
  ["Advance Report on Durable Goods", "durable_goods"],
])("opens the matching Census release family for %s without a question", (title, family) => {
  calendarQuery.value.data = { ...calendar(), is_synthetic: false, economic: [{
    ...economic("census-schedule", "2026-09-09", `${title} · August 2026`, "high"),
    agency: "Census", topic: "consumer", exposed_tickers: [], previous: null,
  }] };
  useCalendarView.setState({ kind: "economic" });
  render(<CalendarTab />);
  fireEvent.click(screen.getByRole("button", { name: "Inspect earlier published readings" }));
  expect(useEconomicReleaseState.getState().family).toBe(family);
  expect(ask).not.toHaveBeenCalled();
});

it("opens prior policy decisions from a live FOMC meeting without spending a question", () => {
  calendarQuery.value.data = { ...calendar(), is_synthetic: false, economic: [{
    ...economic("fomc-meeting", "2026-09-09", "FOMC Meeting", "high"), agency: "Federal Reserve", topic: "rates", previous: null,
  }] };
  useCalendarView.setState({ kind: "economic" }); render(<CalendarTab />);
  fireEvent.click(screen.getByRole("button", { name: "Inspect earlier published readings" }));
  expect(useEconomicReleaseState.getState().family).toBe("fomc");
  expect(ask).not.toHaveBeenCalled();
});

it.each([
  { agency: "Federal Reserve", title: "FOMC Meeting", synthetic: true },
  { agency: "Another publisher", title: "FOMC Meeting", synthetic: false },
  { agency: "Federal Reserve", title: "FOMC Meeting Minutes", synthetic: false },
  { agency: "Federal Reserve", title: "FOMC Press Conference", synthetic: false },
])("does not treat another event as a published policy decision: %j", ({ agency, title, synthetic }) => {
  calendarQuery.value.data = { ...calendar(), is_synthetic: synthetic, economic: [{ ...economic("fomc-other", "2026-09-09", title, "high"), agency }] };
  useCalendarView.setState({ kind: "economic" }); render(<CalendarTab />);
  expect(screen.queryByRole("button", { name: "Inspect earlier published readings" })).not.toBeInTheDocument();
});

it.each([
  { agency: "Census", title: "Advance Monthly Sales for Retail and Food Services", synthetic: true },
  { agency: "Other agency", title: "Advance Monthly Sales for Retail and Food Services", synthetic: false },
  { agency: "Census", title: "Retail Inventories", synthetic: false },
])("does not attach retail readings to an unmatched release: %j", ({ agency, title, synthetic }) => {
  calendarQuery.value.data = { ...calendar(), is_synthetic: synthetic, economic: [{ ...economic("retail-other", "2026-09-09", title, "high"), agency }] };
  useCalendarView.setState({ kind: "economic" });
  render(<CalendarTab />);
  expect(screen.queryByRole("button", { name: "Inspect earlier published readings" })).not.toBeInTheDocument();
});

it("does not attach an employment reading shortcut to a different agency or a synthetic event", () => {
  calendarQuery.value.data = { ...calendar(), economic: [{
    ...economic("example-employment", "2026-09-09", "Employment Situation", "high"), agency: "BLS",
  }] };
  useCalendarView.setState({ kind: "economic" });
  const view = render(<CalendarTab />);
  expect(screen.queryByRole("button", { name: "Inspect earlier published readings" })).not.toBeInTheDocument();
  view.unmount();
  calendarQuery.value.data = { ...calendarQuery.value.data!, is_synthetic: false, economic: [{
    ...economic("other-employment", "2026-09-09", "Employment Situation", "high"), agency: "Other agency",
  }] };
  render(<CalendarTab />);
  expect(screen.queryByRole("button", { name: "Inspect earlier published readings" })).not.toBeInTheDocument();
});
