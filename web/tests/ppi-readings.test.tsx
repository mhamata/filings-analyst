import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EconomicReading, EconomicRelease, EconomicReleasesOut } from "../src/features/economic-releases/models";
import type { CalendarOut } from "../src/features/calendar/models";

const query = vi.hoisted(() => vi.fn());
const calendarQuery = vi.hoisted(() => vi.fn());
vi.mock("../src/features/economic-releases/useEconomicReleases", () => ({ useEconomicReleases: query }));
vi.mock("../src/features/calendar/useCalendar", () => ({ useCalendar: calendarQuery }));
vi.mock("../src/features/economic-mentions/EconomicFilingMentions", () => ({ EconomicFilingMentions: () => null }));
import { EconomicReleaseHistory } from "../src/features/economic-releases/EconomicReleaseHistory";
import { useEconomicReleaseState } from "../src/features/economic-releases/state";
import { CalendarTab } from "../src/features/calendar/CalendarTab";
import { DEFAULT_CALENDAR_VIEW, useCalendarView } from "../src/features/calendar/viewState";
import { useChatStore } from "../src/state/chat";
import { useAppStore } from "../src/state/store";

// Fictional, explicitly synthetic values exercise the four-series contract.
// No fixture is presented as a downloaded BLS release or a paid answer.
const reading = (id: string, label: string, value: number | null, change_basis: "mom" | "yoy", prior: number | null): EconomicReading => ({
  id, label, value, unit: "percent", change_basis,
  seasonal_adjustment: change_basis === "mom" ? "seasonally_adjusted" : "not_seasonally_adjusted",
  prior_period: prior === null ? null : { value: prior, period_label: "June 2026", estimate_stage: null,
    note: "June's revised monthly change as printed in this synthetic July release snapshot." },
  prior_estimate: null, reason: null, source_excerpt: `Synthetic source: ${label} · ${change_basis} · ${value} percent.`,
});
const current: EconomicRelease = {
  id: "synthetic-ppi-july-snapshot", family: "ppi", title: "Synthetic Producer Price Index — July 2026",
  published_at: "2026-08-13T12:30:00Z", publication_precision: "timestamp", publication_basis: "official_release",
  reference_period_label: "July 2026", reference_period_basis: "reference_month", reference_period_start: null,
  reference_period_end: null, estimate_stage: "monthly_release", vintage: "release_snapshot", is_latest_release: true,
  vintage_note: "Synthetic monthly release snapshot. Recent figures are preliminary and subject to revision.",
  source_url: "https://www.bls.gov/news.release/pdf/ppi.pdf", source_sha256: "a".repeat(64),
  retrieved_at: "2026-09-07T18:00:00Z", source_updated_at: null,
  notes: ["Synthetic source qualification: indexes for the most recent four months are preliminary."],
  readings: [
    reading("ppi_final_demand_mom", "Final demand", 1.2, "mom", -0.1),
    reading("ppi_final_demand_yoy", "Final demand", 3.3, "yoy", null),
    reading("ppi_ex_food_energy_trade_mom", "Final demand less foods, energy, and trade services", 0, "mom", 0.2),
    reading("ppi_ex_food_energy_trade_yoy", "Final demand less foods, energy, and trade services", 2.8, "yoy", null),
  ],
};
const response = (release = current): EconomicReleasesOut => ({ family: release.family, releases: [release],
  source: "Synthetic BLS PPI contract", source_url: release.source_url, is_synthetic: true, availability: "healthy",
  checked_at: current.retrieved_at, message: "Synthetic source-shaped UI fixture.",
  coverage_note: "One source snapshot; no historical releases or annual priors are supplied.", more_available: false, notes: [] });
const ready = (data = response()) => ({ data, isLoading: false, isError: false, error: null, refetch: vi.fn() });

beforeEach(() => {
  useEconomicReleaseState.setState({ family: "ppi", selected: {} });
  useCalendarView.setState(DEFAULT_CALENDAR_VIEW);
  useChatStore.getState().reset(); useAppStore.setState({ watchlist: [], workTab: "calendar" });
  query.mockReturnValue(ready()); calendarQuery.mockReturnValue({ data: undefined, isLoading: false, isError: false });
});
afterEach(cleanup);

it("keeps four exact PPI series and their monthly SA and annual NSA bases distinct", () => {
  render(<EconomicReleaseHistory />);
  const monthly = within(screen.getByRole("article", { name: "Final demand Month over month · not annualized" }));
  const annual = within(screen.getByRole("article", { name: "Final demand Year over year" }));
  const exclusion = "Final demand less foods, energy, and trade services";
  expect(monthly.getByText("1.2%")).toBeVisible();
  expect(monthly.getByText("Month over month · not annualized · seasonally adjusted")).toBeVisible();
  expect(annual.getByText("3.3%")).toBeVisible();
  expect(annual.getByText("Year over year · not seasonally adjusted")).toBeVisible();
  expect(within(screen.getByRole("article", { name: `${exclusion} Month over month · not annualized` })).getByText("0.0%")).toBeVisible();
  expect(within(screen.getByRole("article", { name: `${exclusion} Year over year` })).getByText("2.8%")).toBeVisible();
  expect(screen.queryByRole("heading", { name: /core PPI|less food and energy$/i })).not.toBeInTheDocument();
});

it("retains only the printed monthly priors and does not invent annual priors or an earlier estimate", () => {
  render(<EconomicReleaseHistory />);
  expect(screen.getAllByText("Prior period · June 2026:")).toHaveLength(2);
  expect(screen.getByText("-0.1%")).toBeVisible();
  expect(screen.getByText("0.2%")).toBeVisible();
  for (const label of ["Final demand", "Final demand less foods, energy, and trade services"]) {
    expect(within(screen.getByRole("article", { name: `${label} Year over year` })).queryByText(/Prior period/)).not.toBeInTheDocument();
  }
  expect(screen.queryByText(/Earlier estimate ·|before revision ·|Year ago ·/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByText("Versions and revision policy"));
  expect(screen.getByText(current.notes[0])).toBeVisible();
  expect(screen.getByText(current.vintage_note)).toBeVisible();
});

it("preserves release time, reference month and mutable current PDF provenance", () => {
  render(<EconomicReleaseHistory />);
  const detail = within(screen.getByRole("article", { name: "Selected published release" }));
  expect(detail.getByText("Published").nextElementSibling).toHaveTextContent("Aug 13, 2026, 08:30 AM EDT");
  expect(detail.getByText("Reference month").nextElementSibling).toHaveTextContent("July 2026");
  expect(detail.getByRole("link", { name: "Publisher's current PDF ↗" })).toHaveAttribute("href", current.source_url);
  expect(detail.getByText(/BLS replaces this PDF for each release/)).toBeVisible();
  expect(detail.getByText("Monthly release")).toBeVisible();
  expect(detail.queryByText(/2026-07-01 to|Feed entry|Publisher feed snapshot/)).not.toBeInTheDocument();
  fireEvent.click(detail.getByText("Source retrieval details"));
  expect(detail.getByText(current.source_sha256!)).toBeVisible();
  expect(detail.getByText("Retrieved Sep 7, 2026, 02:00 PM EDT")).toBeVisible();
  const card = within(screen.getByRole("article", { name: "Final demand Month over month · not annualized" }));
  fireEvent.click(card.getByText("Read the supporting release text"));
  expect(card.getByText(current.readings[0].source_excerpt)).toBeVisible();
});

it("keeps an unavailable PPI reading distinct from the genuine zero in another series", () => {
  query.mockReturnValue(ready(response({ ...current, readings: [{ ...current.readings[0], value: null, reason: "Printed change unavailable." }, current.readings[2]] })));
  render(<EconomicReleaseHistory />);
  expect(screen.getByText("Unavailable")).toBeVisible();
  expect(screen.getByText("Printed change unavailable.")).toBeVisible();
  expect(screen.getByText("0.0%")).toBeVisible();
});

it("selects PPI independently while hiding another family's stale response", () => {
  useEconomicReleaseState.setState({ family: "cpi" }); render(<EconomicReleaseHistory />);
  expect(screen.queryByRole("article", { name: "Selected published release" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "PPI" }));
  expect(query).toHaveBeenLastCalledWith("ppi");
  expect(screen.getByText("1.2%")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "CPI" }));
  expect(screen.queryByText("1.2%")).not.toBeInTheDocument();
  expect(useChatStore.getState().questionsAsked).toBe(0);
});

it("keeps the PPI picker reachable while the schedule source is unavailable", () => {
  calendarQuery.mockReturnValue({ data: undefined, isLoading: false, isError: true, error: new Error("Schedule unavailable") });
  useCalendarView.setState({ kind: "economic", economicView: "schedule" });
  render(<CalendarTab />);
  fireEvent.click(screen.getByRole("button", { name: "Published readings" }));
  expect(screen.getByRole("button", { name: "PPI" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByText("1.2%")).toBeVisible();
});

const schedule = (agency = "BLS", synthetic = false): CalendarOut => ({ earnings: [], economic: [{
  id: "ppi-schedule-contract", date: "2026-09-11", time: "08:30", title: "Producer Price Index · August 2026",
  agency, importance: "medium", description: "Synthetic schedule contract; no source request is made.", previous: null,
  topic: "inflation", exposed_tickers: [], source_url: "https://www.bls.gov/schedule/news_release/ppi.htm",
}], source: "Synthetic calendar contract", availability: "healthy", is_synthetic: synthetic,
  message: "Isolated schedule classification fixture.", as_of: "2026-09-07", timezone: "America/New_York" });

it("opens PPI from its BLS schedule without treating the future event as the current release or asking a question", () => {
  calendarQuery.mockReturnValue({ data: schedule(), isLoading: false, isError: false });
  useCalendarView.setState({ kind: "economic", economicView: "schedule", selectedWeek: "2026-09-07" });
  useEconomicReleaseState.setState({ family: "gdp" }); render(<CalendarTab />);
  fireEvent.click(screen.getByRole("button", { name: "Inspect earlier published readings" }));
  expect(useEconomicReleaseState.getState().family).toBe("ppi");
  expect(screen.getByText("Reference month").nextElementSibling).toHaveTextContent("July 2026");
  expect(screen.getByText("Published").nextElementSibling).toHaveTextContent("Aug 13, 2026, 08:30 AM EDT");
  expect(useChatStore.getState().questionsAsked).toBe(0);
});

it.each([["Other publisher", false], ["BLS", true]] as const)("does not imply a verified PPI link for publisher %s and synthetic %s", (agency, synthetic) => {
  calendarQuery.mockReturnValue({ data: schedule(agency, synthetic), isLoading: false, isError: false });
  useCalendarView.setState({ kind: "economic", economicView: "schedule", selectedWeek: "2026-09-07" });
  render(<CalendarTab />);
  expect(screen.queryByRole("button", { name: "Inspect earlier published readings" })).not.toBeInTheDocument();
});
