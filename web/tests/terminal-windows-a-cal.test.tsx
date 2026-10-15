// CAL and ECO host the existing calendar feature (A14): each window shows one
// calendar kind with its own view state, a company chip loads that issuer
// into the window's link group, ECO has no consensus column, and loading,
// error and empty states stay visible.
import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { CalendarOut } from "../src/features/calendar/models";

const calendarQuery = vi.hoisted(() => ({
  value: { data: undefined as CalendarOut | undefined, isLoading: false, isError: false, error: null as Error | null, refetch: vi.fn() },
}));
vi.mock("../src/features/calendar/useCalendar", () => ({ useCalendar: () => calendarQuery.value }));
vi.mock("../src/features/economic-releases/EconomicReleaseHistory", () => ({ EconomicReleaseHistory: () => <section aria-label="Published economic readings">Dated source readings</section> }));
vi.mock("../src/features/reported-earnings/ReportedEarningsHistory", () => ({ ReportedEarningsHistory: ({ tickers }: { tickers: string[] }) => <section aria-label="Reported earnings history">Indexed earnings for {tickers.join(", ")}</section> }));

import { dateLabel } from "../src/features/calendar/models";
import { DEFAULT_CALENDAR_VIEW, useCalendarView } from "../src/features/calendar/viewState";
import { useSavedEvents } from "../src/features/calendar/savedEvents";
import { CALWindow } from "../src/terminal/windows/CAL";
import { ECOWindow } from "../src/terminal/windows/ECO";
import { useTerminalStore } from "../src/terminal/store";
import { useAppStore } from "../src/state/store";
import { earningsEvent, liveScope, renderWindow, storeWindow } from "./terminal-windows-a-fixtures";

function calendar(): CalendarOut {
  return {
    earnings: [earningsEvent("AAPL", "2026-09-16", "expected"), earningsEvent("MSFT", "2026-09-18", "confirmed")] as CalendarOut["earnings"],
    economic: [
      { id: "jobs", date: "2026-09-09", time: "08:30", title: "Employment survey", agency: "Example agency", importance: "medium", previous: "142K", description: "Payrolls.", topic: "labor", exposed_tickers: ["AAPL"], source_url: null },
      { id: "cpi", date: "2026-09-17", time: "08:30", title: "Inflation release", agency: "Example agency", importance: "high", previous: "2.7%", description: "Prices.", topic: "inflation", exposed_tickers: ["MSFT"], source_url: null },
    ],
    source: "demo_calendar", availability: "healthy", is_synthetic: true, message: "A synthetic schedule.", as_of: "2026-09-07", timezone: "America/New_York",
  };
}

beforeEach(() => {
  localStorage.clear();
  useAppStore.setState({ watchlist: ["AAPL", "MSFT"] });
  useSavedEvents.setState({ ids: [] });
  useCalendarView.setState(DEFAULT_CALENDAR_VIEW);
  calendarQuery.value = { data: calendar(), isLoading: false, isError: false, error: null, refetch: vi.fn() };
});
afterEach(() => { cleanup(); });

describe("CAL window", () => {
  it("hosts the earnings calendar without a kind switch, in Eastern Time", () => {
    renderWindow(<CALWindow />, storeWindow("CAL", "market"));
    const calendarRegion = screen.getByRole("region", { name: "Earnings calendar" });
    expect(within(calendarRegion).queryByRole("group", { name: "Calendar type" })).not.toBeInTheDocument();
    expect(within(calendarRegion).getByRole("group", { name: "Calendar companies" })).toBeInTheDocument();
    expect(screen.getByRole("article", { name: `MSFT earnings on ${dateLabel("2026-09-18")}` })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: `Week of ${dateLabel("2026-09-14")}` })).toBeInTheDocument();
    expect(screen.getAllByText("Eastern Time").length).toBeGreaterThan(0);
  });

  it("names its source-status region by calendar kind, so CAL and ECO on one page stay distinct landmarks", () => {
    renderWindow(<CALWindow />, storeWindow("CAL", "market"));
    renderWindow(<ECOWindow />, storeWindow("ECO", "market"));
    expect(screen.getByRole("region", { name: "Earnings calendar source status" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Economic calendar source status" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Calendar source status" })).not.toBeInTheDocument();
  });

  it("loads a clicked company into the window's link group", () => {
    const scope = storeWindow("CAL", "market");
    renderWindow(<CALWindow />, scope);
    expect(useTerminalStore.getState().groups[scope.link]).toBe("AAPL");
    const classic = { ...useAppStore.getState() };
    fireEvent.click(screen.getByRole("button", { name: "Open MSFT company" }));
    expect(useTerminalStore.getState().groups[scope.link]).toBe("MSFT");
    expect(useTerminalStore.getState().toasts.at(-1)?.text).toMatch(/group → MSFT/);
    // The classic workspace's ticker and panes are not touched.
    expect(useAppStore.getState()).toMatchObject({ ticker: classic.ticker, evidenceOpen: classic.evidenceOpen });
  });

  it("shows loading, error and empty states", () => {
    calendarQuery.value = { ...calendarQuery.value, data: undefined, isLoading: true };
    renderWindow(<CALWindow />, storeWindow("CAL", "market"));
    expect(screen.getByText("Loading the calendar…")).toBeInTheDocument();
    cleanup();
    calendarQuery.value = { ...calendarQuery.value, isLoading: false, isError: true, error: new Error("Calendar feed failed.") };
    renderWindow(<CALWindow />, storeWindow("CAL", "market"));
    // Hosted in a window, the calendar's load error is polite (role="status").
    expect(screen.getByText("Calendar feed failed.").closest("[role=status]")).toHaveTextContent("Calendar unavailable");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("button", { name: "Retry calendar" })).toBeInTheDocument();
    cleanup();
    calendarQuery.value = { ...calendarQuery.value, isError: false, error: null, data: { ...calendar(), earnings: [] } };
    renderWindow(<CALWindow />, storeWindow("CAL", "market"));
    expect(screen.getByText("No events match these filters.")).toBeInTheDocument();
  });
});

describe("ECO window", () => {
  it("hosts the economic calendar with previous values, the importance filter and no consensus column", () => {
    renderWindow(<ECOWindow />, storeWindow("ECO", "market"));
    const calendarRegion = screen.getByRole("region", { name: "Economic calendar" });
    expect(within(calendarRegion).getByRole("group", { name: "Economic view" })).toBeInTheDocument();
    expect(within(calendarRegion).getByLabelText("High importance only")).toBeInTheDocument();
    expect(screen.getByRole("article", { name: `Employment survey on ${dateLabel("2026-09-09")}` })).toHaveTextContent("142K");
    expect(calendarRegion).not.toHaveTextContent(/consensus/i);
  });

  it("keeps its own view state: paging CAL does not move ECO, and state survives a remount", () => {
    storeWindow("CAL", "market");
    const cal = renderWindow(<CALWindow />, liveScope("CAL"));
    const eco = renderWindow(<ECOWindow />, liveScope("ECO"));
    fireEvent.click(within(cal.container).getByRole("button", { name: "Next week" }));
    expect(within(cal.container).getByRole("heading", { name: `Week of ${dateLabel("2026-09-21")}` })).toBeInTheDocument();
    expect(within(eco.container).getByRole("heading", { name: `Week of ${dateLabel("2026-09-07")}` })).toBeInTheDocument();
    expect(useCalendarView.getState().selectedWeek).toBeNull();
    cal.unmount();
    const again = renderWindow(<CALWindow />, liveScope("CAL"));
    expect(within(again.container).getByRole("heading", { name: `Week of ${dateLabel("2026-09-21")}` })).toBeInTheDocument();
  });
});
