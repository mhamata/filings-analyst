// EVT derives its state (upcoming, released, 10-Q filed) only from the
// calendar, the indexed 8-K Item 2.02 releases and the indexed filings feed,
// against the real clock; consensus, frozen snapshot, implied move and call
// states are never derived. The next-day move uses daily bars only when a
// source states the release session.
import { cleanup, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/features/documents/queries", async () => ({ useWorkspaceQuery: (await import("./terminal-windows-b.harness")).resolve }));
vi.mock("../src/api/queries", () => ({ useRuntime: () => ({ data: { mode: "live", is_synthetic: false }, isError: false, isLoading: false }) }));

import type { EarningsEvent } from "../src/features/calendar/models";
import type { PriceBar } from "../src/features/charts/models";
import type { ReportedEarningsEvent } from "../src/features/reported-earnings/models";
import type { RecentFiling } from "../src/terminal/windows/dataB";
import { EVTWindow } from "../src/terminal/windows/EVT";
import { countdownText, countdownTarget, deriveEventState, newYorkInstant, releaseSession } from "../src/terminal/windows/eventState";
import { releaseMove } from "../src/terminal/windows/marketMove";
import {
  calendarEvent, calendarOut, metricsOut, recentOut, renderWindow, reportedEvent, reportedOut, resetRoutes, route, loadingEverywhere, errorBox,
} from "./terminal-windows-b.harness";

const calendar = (...rows: ReturnType<typeof calendarEvent>[]) => rows as unknown as EarningsEvent[];
const reported = (...rows: ReturnType<typeof reportedEvent>[]) => rows as unknown as ReportedEarningsEvent[];
const tenQ = (accepted: string | null, ticker = "AAPL"): RecentFiling => ({ ticker, form: "10-Q", what: "Quarterly report", when: "Aug 1", acceptance_datetime: accepted, accession: null });
const at = (iso: string) => new Date(iso);

describe("deriveEventState", () => {
  it("is upcoming when the next print is scheduled and the last release is old", () => {
    const state = deriveEventState({ issuer: "AAPL", now: at("2026-10-15T14:00:00Z"), calendar: calendar(calendarEvent("AAPL", "2026-10-29")),
      reported: reported(reportedEvent("AAPL", "2026-07-30")), filings: [tenQ("2026-08-01T20:30:00Z")] });
    expect(state.phase).toBe("upcoming");
    expect(state.upcoming?.date).toBe("2026-10-29");
  });

  it("is released the day an indexed 8-K Item 2.02 release appears", () => {
    const state = deriveEventState({ issuer: "AAPL", now: at("2026-07-30T22:00:00Z"), calendar: calendar(calendarEvent("AAPL", "2026-07-30")),
      reported: reported(reportedEvent("AAPL", "2026-07-30")), filings: [] });
    expect(state.phase).toBe("released");
    expect(state.release?.accession).toBe("0000320193-26-000067");
  });

  it("is 10-Q filed once a 10-Q is accepted on or after the release", () => {
    const state = deriveEventState({ issuer: "AAPL", now: at("2026-08-05T14:00:00Z"), calendar: calendar(),
      reported: reported(reportedEvent("AAPL", "2026-07-30")), filings: [tenQ("2026-08-01T20:30:00Z")] });
    expect(state.phase).toBe("10q");
    expect(state.tenQ?.date).toBe("2026-08-01");
  });

  it("ignores a 10-Q filed before the release", () => {
    const state = deriveEventState({ issuer: "AAPL", now: at("2026-08-05T14:00:00Z"), calendar: calendar(),
      reported: reported(reportedEvent("AAPL", "2026-07-30")), filings: [tenQ("2026-05-02T20:30:00Z")] });
    expect(state.phase).toBe("released");
  });

  it("does not use a 10-Q row that has no acceptance time", () => {
    const state = deriveEventState({ issuer: "AAPL", now: at("2026-08-05T14:00:00Z"), calendar: calendar(),
      reported: reported(reportedEvent("AAPL", "2026-07-30")), filings: [tenQ(null)] });
    expect([state.phase, state.undatedTenQ]).toEqual(["released", 1]);
  });

  it("lets a print within 14 days take over from a month-old release", () => {
    const state = deriveEventState({ issuer: "AAPL", now: at("2026-10-20T14:00:00Z"), calendar: calendar(calendarEvent("AAPL", "2026-10-29")),
      reported: reported(reportedEvent("AAPL", "2026-09-20")), filings: [] });
    expect(state.phase).toBe("upcoming");
  });

  it("never uses another issuer's calendar, release or filing", () => {
    const state = deriveEventState({ issuer: "AAPL", now: at("2026-08-05T14:00:00Z"), calendar: calendar(calendarEvent("MSFT", "2026-10-29")),
      reported: reported(reportedEvent("MSFT", "2026-07-30")), filings: [tenQ("2026-08-01T20:30:00Z", "MSFT")] });
    expect(state).toMatchObject({ phase: "none", upcoming: null, release: null, tenQ: null });
  });

  it("does not treat a calendar row marked reported as a release", () => {
    const state = deriveEventState({ issuer: "AAPL", now: at("2026-08-05T14:00:00Z"),
      calendar: calendar(calendarEvent("AAPL", "2026-07-30", { status: "reported", time: "Reported" })), reported: reported(), filings: [] });
    expect(state.phase).toBe("none");
  });

  it("keeps the company filing that announced the date", () => {
    const announcement = { source_kind: "indexed_sec", source: { accession: "0000320193-26-000090", document_id: 77, filing_date: "2026-10-01", form: "8-K" },
      chunk_id: 555, release_date: "2026-10-29", release_session: "After close", fiscal_period: "Q4", checked_at: "", date_note: "", source_excerpt: "", source_sha256: "" };
    const state = deriveEventState({ issuer: "AAPL", now: at("2026-10-15T14:00:00Z"), calendar: calendar(calendarEvent("AAPL", "2026-10-29", { announcement })),
      reported: reported(), filings: [] });
    expect(state.upcoming?.announcement).toEqual({ accession: "0000320193-26-000090", documentId: 77, chunkId: 555, filingDate: "2026-10-01", form: "8-K" });
  });
});

describe("countdown from the real clock", () => {
  it("counts to the 16:00 ET close for an after-close print (EDT and EST)", () => {
    expect(countdownTarget("2026-10-29", "After close").target.toISOString()).toBe("2026-10-29T20:00:00.000Z");
    expect(newYorkInstant("2026-12-01", 16, 0).toISOString()).toBe("2026-12-01T21:00:00.000Z");
  });

  it("counts to the open for a before-open print and to the date when the time is unannounced", () => {
    expect(countdownTarget("2026-10-29", "Before open").target.toISOString()).toBe("2026-10-29T13:30:00.000Z");
    expect(countdownTarget("2026-10-29", "Time unannounced").basis).toMatch(/time of day not announced/);
  });

  it("formats days, hours and minutes and stops once the target passes", () => {
    expect(countdownText(at("2026-10-29T20:00:00Z"), at("2026-10-15T14:00:00Z"))).toBe("14d 06h 00m");
    expect(countdownText(at("2026-10-29T20:00:00Z"), at("2026-10-29T20:00:01Z"))).toBeNull();
  });
});

describe("next-day move from bars", () => {
  const bars = ([["2026-07-29", 210], ["2026-07-30", 200], ["2026-07-31", 210]] as const)
    .map(([session_date, close]) => ({ timestamp: `${session_date}T13:30:00Z`, session_date, open: close, high: close, low: close, close, volume: 1 })) as PriceBar[];

  it("uses the release-day close and the next close after the close", () => {
    expect(releaseMove(bars, "2026-07-30", "After close", "2026-10-15")).toEqual({ ok: true, base: { date: "2026-07-30", close: 200 }, reaction: { date: "2026-07-31", close: 210 }, change: expect.closeTo(0.05, 10) });
  });

  it("uses the prior close and the release-day close before the open", () => {
    const move = releaseMove(bars, "2026-07-30", "Before open", "2026-10-15");
    expect(move.ok && [move.base.date, move.reaction.date]).toEqual(["2026-07-29", "2026-07-30"]);
  });

  it("refuses when the session is not stated, the bars are missing or the session is still trading", () => {
    expect(releaseMove(bars, "2026-07-30", null, "2026-10-15").ok).toBe(false);
    expect(releaseMove(bars, "2026-08-30", "After close", "2026-10-15").ok).toBe(false);
    expect(releaseMove(bars, "2026-07-30", "After close", "2026-07-31")).toMatchObject({ ok: false, reason: expect.stringContaining("has not closed yet") });
  });

  it("takes the session only from the exhibit or a calendar row for the same date", () => {
    const event = { date: "2026-07-30", date_basis: "release_date" as const, release_time: null };
    expect(releaseSession(event, calendar(calendarEvent("AAPL", "2026-07-30", { time: "Before open" })))).toEqual({ session: "Before open", source: "Company announcement" });
    expect(releaseSession(event, calendar(calendarEvent("AAPL", "2026-07-31", { time: "Before open" })))).toBeNull();
    expect(releaseSession({ ...event, date_basis: "filing_date" }, calendar(calendarEvent("AAPL", "2026-07-30")))).toBeNull();
  });
});

describe("EVT window", () => {
  const CALENDAR = /^\/api\/calendar\?/;
  const REPORTED = /^\/api\/calendar\/earnings\/reported\?/;
  const RECENT = /^\/api\/filings\/recent\?/;
  const METRICS = /^\/api\/companies\/AAPL\/metrics\?mode=quarterly/;

  beforeEach(() => {
    resetRoutes();
    vi.useFakeTimers({ toFake: ["Date"] });
  });
  afterEach(() => {
    vi.useRealTimers();
    cleanup();
  });

  it("shows the upcoming state with a countdown from the real clock", () => {
    vi.setSystemTime(at("2026-10-15T14:00:00Z"));
    route(CALENDAR, { data: calendarOut([calendarEvent("AAPL", "2026-10-29")]) });
    route(REPORTED, { data: reportedOut(["AAPL"], [reportedEvent("AAPL", "2026-07-30")]) });
    route(RECENT, { data: recentOut([{ ticker: "AAPL", form: "10-Q", what: "Quarterly report", when: "Aug 1", acceptance_datetime: "2026-08-01T20:30:00+00:00" }]) });
    renderWindow(EVTWindow, { fn: "EVT" });
    expect(screen.getByText("AAPL · Upcoming")).toBeInTheDocument();
    expect(screen.getByText("14d 06h 00m")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Event state: Upcoming" })).toBeInTheDocument();
  });

  it("shows the released state with the release and filed tiles", () => {
    vi.setSystemTime(at("2026-07-31T14:00:00Z"));
    route(CALENDAR, { data: calendarOut([calendarEvent("AAPL", "2026-10-29")]) });
    route(REPORTED, { data: reportedOut(["AAPL"], [reportedEvent("AAPL", "2026-07-30")]) });
    route(RECENT, { data: recentOut([]) });
    route(METRICS, { data: metricsOut() });
    renderWindow(EVTWindow, { fn: "EVT" });
    expect(screen.getByText("AAPL · Released")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open the release in CF" })).toBeInTheDocument();
    expect(screen.getByText(/10-Q: not in the indexed recent-filings feed since this release/)).toBeInTheDocument();
  });

  it("shows the 10-Q filed state", () => {
    vi.setSystemTime(at("2026-08-05T14:00:00Z"));
    route(CALENDAR, { data: calendarOut([]) });
    route(REPORTED, { data: reportedOut(["AAPL"], [reportedEvent("AAPL", "2026-07-30")]) });
    route(RECENT, { data: recentOut([{ ticker: "AAPL", form: "10-Q", what: "Quarterly report", when: "Aug 1", acceptance_datetime: "2026-08-01T20:30:00+00:00" }]) });
    route(METRICS, { data: metricsOut() });
    renderWindow(EVTWindow, { fn: "EVT" });
    expect(screen.getByText("AAPL · 10-Q filed")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open latest 10-Q in CF" })).toBeInTheDocument();
  });

  it("drops the demo feed's rows for other issuers", () => {
    vi.setSystemTime(at("2026-08-05T14:00:00Z"));
    route(CALENDAR, { data: calendarOut([]) });
    route(REPORTED, { data: reportedOut(["AAPL"], [reportedEvent("AAPL", "2026-07-30")]) });
    route(RECENT, { data: recentOut([{ ticker: "MSFT", form: "10-Q", what: "Quarterly report", when: "Aug 1", acceptance_datetime: "2026-08-01T20:30:00+00:00" }]) });
    route(METRICS, { data: metricsOut() });
    renderWindow(EVTWindow, { fn: "EVT" });
    expect(screen.getByText("AAPL · Released")).toBeInTheDocument();
  });

  it("renders consensus, frozen snapshot, implied move and call states as not available", () => {
    vi.setSystemTime(at("2026-10-15T14:00:00Z"));
    route(CALENDAR, { data: calendarOut([calendarEvent("AAPL", "2026-10-29")]) });
    route(REPORTED, { data: reportedOut(["AAPL"], []) });
    route(RECENT, { data: recentOut([]) });
    renderWindow(EVTWindow, { fn: "EVT" });
    expect(screen.getByRole("note")).toHaveTextContent("Consensus bar, frozen snapshot, implied move and live call: not available.");
    expect(screen.getByText("Consensus freeze")).toHaveClass("na");
    expect(screen.getByText("Call")).toHaveClass("na");
  });

  it("shows an empty state when no source has an event", () => {
    vi.setSystemTime(at("2026-10-15T14:00:00Z"));
    route(CALENDAR, { data: calendarOut([]) });
    route(REPORTED, { data: reportedOut(["AAPL"], []) });
    route(RECENT, { data: recentOut([]) });
    renderWindow(EVTWindow, { fn: "EVT" });
    expect(screen.getByText(/No scheduled print and no indexed earnings release for AAPL/)).toBeInTheDocument();
  });

  it("shows loading, then names a failed source and keeps the others", () => {
    vi.setSystemTime(at("2026-10-15T14:00:00Z"));
    loadingEverywhere();
    renderWindow(EVTWindow, { fn: "EVT" });
    expect(screen.getByText("Loading AAPL calendar, releases and filings…")).toBeInTheDocument();
    cleanup();
    resetRoutes();
    route(CALENDAR, { data: calendarOut([calendarEvent("AAPL", "2026-10-29")]) });
    route(REPORTED, { isError: true });
    route(RECENT, { data: recentOut([]) });
    renderWindow(EVTWindow, { fn: "EVT" });
    expect(errorBox()).toHaveTextContent("AAPL earnings releases could not be loaded.");
    expect(screen.getByText("AAPL · Upcoming")).toBeInTheDocument();
  });
});
