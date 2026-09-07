import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EconomicRelease, EconomicReleasesOut } from "../src/features/economic-releases/models";
import type { CalendarOut } from "../src/features/calendar/models";

const query = vi.hoisted(() => vi.fn());
const calendarQuery = vi.hoisted(() => vi.fn());
vi.mock("../src/features/economic-releases/useEconomicReleases", () => ({ useEconomicReleases: query }));
vi.mock("../src/features/calendar/useCalendar", () => ({ useCalendar: calendarQuery }));
vi.mock("../src/features/economic-mentions/EconomicFilingMentions", () => ({ EconomicFilingMentions: () => null }));
import { EconomicReleaseHistory } from "../src/features/economic-releases/EconomicReleaseHistory";
import { PUBLICATION_UNSTATED, readingValue, releasePublication, releaseTime } from "../src/features/economic-releases/models";
import { useEconomicReleaseState } from "../src/features/economic-releases/state";
import { CalendarTab } from "../src/features/calendar/CalendarTab";
import { DEFAULT_CALENDAR_VIEW, useCalendarView } from "../src/features/calendar/viewState";
import { useChatStore } from "../src/state/chat";
import { useAppStore } from "../src/state/store";

// Isolated UI contracts reflect the saved page's printed rows. These tests
// make no source request and invent no August preliminary observation.
const current: EconomicRelease = {
  id: "michigan-august-final-page-contract", family: "michigan_sentiment", title: "Final Results for August 2026",
  published_at: null, published_date: null, publication_precision: "unknown", publication_basis: "official_page_snapshot",
  reference_period_label: "August 2026", reference_period_basis: "reference_month", reference_period_start: null,
  reference_period_end: null, estimate_stage: "final", vintage: "page_snapshot", is_latest_release: true,
  vintage_note: "Current page snapshot; no separate preliminary figure is available from this source.",
  source_url: "https://www.sca.isr.umich.edu/", source_sha256: "56709bb32bf123a076e21766942a6b7c7c9c7ddcb43d1c792a2c491a4c0432c4",
  retrieved_at: "2026-09-07T20:47:00Z", source_updated_at: "Mon, 07 Sep 2026 13:58:02 GMT", notes: [],
  readings: [
    ["consumer_sentiment", "Consumer Sentiment", 51.7, 55.2, 58.2, -6.3, -11.2],
    ["current_conditions", "Current Economic Conditions", 51.9, 54.8, 61.7, -5.3, -15.9],
    ["consumer_expectations", "Consumer Expectations", 51.5, 55.4, 55.9, -7, -7.9],
  ].map(([id, label, value, prior, yearAgo, monthly, yearly]) => ({
    id: String(id), label: String(label), value: Number(value), unit: "index_points", change_basis: "index_level",
    seasonal_adjustment: "unspecified", prior_estimate: null, reason: null,
    prior_period: { value: Number(prior), period_label: "July 2026", estimate_stage: null, note: "Prior-month column in this page snapshot." },
    prior_year: { value: Number(yearAgo), period_label: "August 2025", estimate_stage: null, note: "Year-ago column in this page snapshot." },
    percent_change_from_prior_period: Number(monthly), percent_change_from_prior_year: Number(yearly),
    source_excerpt: `${label} | August 2026 ${value} | July 2026 ${prior} | August 2025 ${yearAgo} | monthly ${monthly}% | annual ${yearly}%`,
  })),
};
const response = (release = current): EconomicReleasesOut => ({ family: release.family, releases: [release],
  source: "University of Michigan · Surveys of Consumers", source_url: release.source_url, is_synthetic: false,
  availability: "healthy", checked_at: current.retrieved_at, message: "Current official homepage values.",
  coverage_note: "One current official page snapshot; publication date and time are not stated.", more_available: false, notes: [] });
const ready = (data = response()) => ({ data, isLoading: false, isError: false, error: null, refetch: vi.fn() });

beforeEach(() => {
  useEconomicReleaseState.setState({ family: "michigan_sentiment", selected: {} });
  useCalendarView.setState(DEFAULT_CALENDAR_VIEW);
  useChatStore.getState().reset(); useAppStore.setState({ watchlist: [], workTab: "calendar" });
  query.mockReturnValue(ready()); calendarQuery.mockReturnValue({ data: undefined, isLoading: false, isError: false });
});
afterEach(cleanup);

it("keeps three indices and prior-month and year-ago levels separate from published percentage changes", () => {
  render(<EconomicReleaseHistory />);
  for (const reading of current.readings) {
    const card = within(screen.getByRole("article", { name: `${reading.label} Index level` }));
    expect(card.getByText(`${reading.value} index points`)).toBeVisible();
    expect(card.getByText("Prior month · July 2026:").parentElement).toHaveTextContent(`${reading.prior_period!.value} index points`);
    expect(card.getByText("Year ago · August 2025:").parentElement).toHaveTextContent(`${reading.prior_year!.value} index points`);
    expect(card.getByText("Published change from prior month:").parentElement).toHaveTextContent(readingValue(reading.percent_change_from_prior_period!, "percent"));
    expect(card.getByText("Published change from year ago:").parentElement).toHaveTextContent(readingValue(reading.percent_change_from_prior_year!, "percent"));
    expect(card.getByText("Index level · seasonal adjustment not stated")).toBeVisible();
  }
  expect(screen.queryByText(/Earlier estimate ·/)).not.toBeInTheDocument();
  expect(useChatStore.getState().questionsAsked).toBe(0);
});

it("shows unknown publication beside retrieval without borrowing a future notice or server update", () => {
  render(<EconomicReleaseHistory />);
  const detail = within(screen.getByRole("article", { name: "Selected published release" }));
  expect(detail.getByText("Published").nextElementSibling).toHaveTextContent(`${PUBLICATION_UNSTATED}Retrieved Sep 7, 2026, 04:47 PM EDT`);
  expect(detail.getByText("Reference month").nextElementSibling).toHaveTextContent("August 2026");
  const history = screen.getByRole("group", { name: "Release publication history" });
  expect(within(history).getByRole("button", { name: /Current official page snapshot.*August 2026.*Final results/ })).toHaveAttribute("aria-pressed", "true");
  expect(history.querySelector("time")).toBeNull();
  expect(screen.queryByText(/Dated release values|latest listed release|1970|Invalid Date|10:00 AM|2026-08-01 to/)).not.toBeInTheDocument();
});

it("preserves the exact homepage fingerprint and text with a mutable-source warning", () => {
  render(<EconomicReleaseHistory />);
  const detail = within(screen.getByRole("article", { name: "Selected published release" }));
  expect(detail.getByRole("link", { name: "Publisher's current homepage ↗" })).toHaveAttribute("href", current.source_url);
  expect(detail.getByText(/The publisher updates this homepage/)).toBeVisible();
  fireEvent.click(detail.getByText("Source retrieval details"));
  expect(detail.getByText(current.source_sha256!)).toBeVisible();
  expect(detail.getByText(/source Last-Modified: Mon, 07 Sep 2026 13:58:02 GMT/)).toBeVisible();
  fireEvent.click(within(screen.getByRole("article", { name: "Consumer Sentiment Index level" })).getByText("Read the supporting release text"));
  expect(detail.getByText(current.readings[0].source_excerpt)).toBeVisible();
});

it("renders a date-only publication on its stated day without adding an Eastern clock", () => {
  query.mockReturnValue(ready(response({ ...current, publication_precision: "date", published_date: "2026-08-28" })));
  render(<EconomicReleaseHistory />);
  expect(screen.getAllByText("Aug 28, 2026 · publication time not stated")).toHaveLength(2);
  expect(screen.getByRole("group", { name: "Release publication history" }).querySelector("time")).toHaveAttribute("datetime", "2026-08-28");
  expect(screen.queryByText(/Aug 27, 2026|Aug 28, 2026,|12:00 AM|08:00 PM/)).not.toBeInTheDocument();
});

it.each(["preliminary", "final"] as const)("labels the source's %s stage without inventing an earlier estimate", (stage) => {
  query.mockReturnValue(ready(response({ ...current, estimate_stage: stage })));
  render(<EconomicReleaseHistory />);
  expect(within(screen.getByRole("article", { name: "Selected published release" })).getByText(stage === "final" ? "Final results" : "Preliminary results")).toBeVisible();
  expect(screen.queryByText(/Earlier estimate ·/)).not.toBeInTheDocument();
});

it("does not manufacture missing comparison levels or percentage changes", () => {
  query.mockReturnValue(ready(response({ ...current, readings: [{ ...current.readings[0], prior_period: null, prior_year: null,
    percent_change_from_prior_period: null, percent_change_from_prior_year: null }] })));
  render(<EconomicReleaseHistory />);
  expect(screen.getByText("51.7 index points")).toBeVisible();
  expect(screen.queryByText(/Prior month ·|Year ago ·|Published change from/)).not.toBeInTheDocument();
});

it("preserves dated-release timestamps when new optional precision fields are omitted", () => {
  const dated: EconomicRelease = { ...current, family: "gdp", title: "GDP — Second estimate", estimate_stage: "second",
    publication_basis: "official_release", vintage: "release_snapshot", publication_precision: undefined, published_date: undefined,
    published_at: "2026-08-26T12:30:00Z", reference_period_basis: "calendar_interval", reference_period_label: "Q2 2026",
    reference_period_start: "2026-04-01", reference_period_end: "2026-06-30", readings: [], source_sha256: undefined,
    source_url: "https://www.bea.gov/news/2026/gdp-second-estimate" };
  useEconomicReleaseState.setState({ family: "gdp" }); query.mockReturnValue(ready(response(dated)));
  render(<EconomicReleaseHistory />);
  expect(screen.getAllByText("Aug 26, 2026, 08:30 AM EDT")).toHaveLength(2);
  expect(screen.getByText("Dated release values · later revisions may differ")).toBeVisible();
});

it.each([
  { publication_precision: "timestamp", published_at: null },
  { publication_precision: "timestamp", published_at: "" },
  { publication_precision: "timestamp", published_at: "not-a-date" },
  { publication_precision: "timestamp", published_at: "2026-02-30T12:30:00Z" },
  { publication_precision: "timestamp", published_at: "2026-04-31T12:30:00Z" },
  { publication_precision: "timestamp", published_at: "2026-08-28T24:00:00Z" },
  { publication_precision: "timestamp", published_at: "2026-08-28" },
  { publication_precision: "timestamp", published_at: "2026-08-28T12:30:00Z", published_date: "2026-08-28" },
  { publication_precision: "date", published_at: null, published_date: "2026-02-30" },
  { publication_precision: "date", published_at: "2026-08-28T12:30:00Z", published_date: "2026-08-28" },
  { publication_precision: "unknown", published_at: "2026-08-28T12:30:00Z" },
] satisfies Array<Partial<EconomicRelease>>)("withholds malformed or contradictory publication identity %#", (fields) => {
  expect(releasePublication({ ...current, ...fields })).toEqual({ text: PUBLICATION_UNSTATED });
});

it.each([null, undefined, "bad-time", "2026-08-28", "2026-02-30T12:30:00Z", "2026-08-28T24:00:00Z"])("never formats an absent or invalid timestamp %s as a real date", (value) => {
  expect(releaseTime(value)).toBe("Time not stated");
});

it("preserves a zero index level and rejects a mismatched percent basis", () => {
  expect([readingValue(0, "index_points", "index_level"), readingValue(51.7, "percent", "index_level"), readingValue(51.7, "index_points", "monthly_level")])
    .toEqual(["0.0 index points", "Unavailable", "Unavailable"]);
});

it.each([Number.NaN, Infinity, -1])("withholds an invalid index level %s", (value) => {
  expect(readingValue(value, "index_points", "index_level")).toBe("Unavailable");
});

it("selects Michigan independently and suppresses the previous family's stale readings", () => {
  useEconomicReleaseState.setState({ family: "gdp" }); render(<EconomicReleaseHistory />);
  expect(screen.queryByRole("article", { name: "Selected published release" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Michigan sentiment" }));
  expect(query).toHaveBeenLastCalledWith("michigan_sentiment");
  expect(screen.getByText("51.7 index points")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "CPI" }));
  expect(screen.queryByText("51.7 index points")).not.toBeInTheDocument();
});

it("opens current readings from Michigan's schedule without issuing a question", () => {
  const schedule: CalendarOut = { earnings: [], economic: [{ id: "michigan-next", date: "2026-09-11", time: "10:00",
    title: "Consumer sentiment · September preliminary", agency: "University of Michigan", importance: "medium",
    description: "Next data release: September 11 for preliminary September data at 10am ET.", previous: null,
    topic: "consumer", exposed_tickers: [], source_url: current.source_url }], source: "Official schedules",
    availability: "healthy", is_synthetic: false, message: "Explicit next-release notice.", as_of: "2026-09-07", timezone: "America/New_York" };
  calendarQuery.mockReturnValue({ data: schedule, isLoading: false, isError: false });
  useCalendarView.setState({ kind: "economic", economicView: "schedule", selectedWeek: "2026-09-07" });
  useEconomicReleaseState.setState({ family: "gdp" }); render(<CalendarTab />);
  fireEvent.click(screen.getByRole("button", { name: "Inspect earlier published readings" }));
  expect(useEconomicReleaseState.getState().family).toBe("michigan_sentiment");
  expect(screen.getByText("51.7 index points")).toBeVisible();
  expect(screen.getAllByText(PUBLICATION_UNSTATED)).toHaveLength(2);
  expect(useChatStore.getState().questionsAsked).toBe(0);
});
