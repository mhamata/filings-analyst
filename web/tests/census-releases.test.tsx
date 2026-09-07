import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EconomicRelease, EconomicReleasesOut } from "../src/features/economic-releases/models";

const query = vi.hoisted(() => vi.fn());
vi.mock("../src/features/economic-releases/useEconomicReleases", () => ({ useEconomicReleases: query }));
import { EconomicReleaseHistory } from "../src/features/economic-releases/EconomicReleaseHistory";
import { readingValue } from "../src/features/economic-releases/models";
import { useEconomicReleaseState } from "../src/features/economic-releases/state";
import { useChatStore } from "../src/state/chat";

const housing: EconomicRelease = {
  id: "housing-july-contract", family: "housing_starts", title: "New Residential Construction — July 2026",
  published_at: "2026-08-18T12:30:00Z", reference_period_label: "July 2026", reference_period_basis: "reference_month",
  reference_period_start: null, reference_period_end: null, estimate_stage: "monthly_release",
  vintage: "release_snapshot", vintage_note: "Dated release snapshot; subsequent revisions may differ.", is_latest_release: true,
  source_url: "https://www.census.gov/construction/nrc/pdf/newresconst.pdf",
  retrieved_at: "2026-09-07T12:00:00Z", source_updated_at: "Tue, 25 Aug 2026 12:00:00 GMT", notes: [],
  readings: [{ id: "housing_starts_saar", label: "Privately owned housing starts", value: 1_239_000,
    unit: "housing_units", change_basis: "annualized_monthly_level", seasonal_adjustment: "seasonally_adjusted",
    prior_period: { value: 1_415_000, period_label: "June 2026", estimate_stage: "revised", note: "Revised prior rate in this release." },
    prior_estimate: null, source_excerpt: "Housing starts in July were at a seasonally adjusted annual rate of 1,239,000.", reason: null },
  { id: "housing_starts_mom", label: "Housing starts monthly change", value: -12.4,
    unit: "percent", change_basis: "mom", seasonal_adjustment: "seasonally_adjusted", prior_period: null,
    prior_estimate: null, source_excerpt: "12.4 percent (±9.5 percent) below June.", reason: "90% sampling margin: ±9.5 percentage points." }],
};
const response = (release = housing): EconomicReleasesOut => ({ family: release.family, releases: [release],
  source: "Census · official release", source_url: release.source_url, is_synthetic: false, availability: "healthy",
  checked_at: "2026-09-07T12:00:00Z", message: "Printed source readings.", coverage_note: "One dated PDF snapshot.", more_available: false, notes: [] });
const ready = (data = response()) => ({ data, isLoading: false, isError: false, error: null, refetch: vi.fn() });

beforeEach(() => {
  useEconomicReleaseState.setState({ family: "housing_starts", selected: {} });
  useChatStore.getState().reset(); query.mockReturnValue(ready());
});
afterEach(cleanup);

it("keeps housing's annualized rate separate from the month's change and publication clock", () => {
  render(<EconomicReleaseHistory />);
  const detail = within(screen.getByRole("article", { name: "Selected published release" }));
  expect(detail.getByText("1,239,000 housing units/year")).toBeVisible();
  expect(detail.getByText("1,415,000 housing units/year")).toBeVisible();
  expect(detail.getByText("Annualized housing rate · seasonally adjusted")).toBeVisible();
  expect(detail.getByText(/not the number of homes started during that month/)).toBeVisible();
  expect(detail.getByText("-12.4%")).toBeVisible();
  expect(detail.getByText(/90% sampling margin: ±9.5 percentage points/)).toBeVisible();
  expect(detail.getByText("Reference month").nextElementSibling).toHaveTextContent("July 2026");
  expect(detail.getByText("Published").nextElementSibling).toHaveTextContent("Aug 18, 2026, 08:30 AM EDT");
  expect(detail.getByRole("link", { name: "Publisher's current PDF ↗" })).toHaveAttribute("href", housing.source_url);
  expect(detail.getByText(/Census replaces this PDF/)).toBeVisible();
  expect(detail.queryByText(/exact period dates unverified|before revision ·|Earlier estimate ·/)).not.toBeInTheDocument();
  expect(useChatStore.getState().questionsAsked).toBe(0);
});

it.each([-1, 1.5, Number.NaN, Number.POSITIVE_INFINITY, Number.MAX_SAFE_INTEGER + 1])("withholds an invalid housing rate %s", (value) => {
  expect(readingValue(value, "housing_units", "annualized_monthly_level")).toBe("Unavailable");
});

it("does not turn housing units into a monthly count or percentage", () => {
  expect(readingValue(0, "housing_units", "annualized_monthly_level")).toBe("0 housing units/year");
  expect(readingValue(1_239_000, "housing_units", "monthly_level")).toBe("Unavailable");
  expect(readingValue(1_239_000, "percent", "annualized_monthly_level")).toBe("Unavailable");
});

it("labels durable orders as monthly dollar totals and distinguishes transportation exclusions", () => {
  const durable: EconomicRelease = { ...housing, id: "durable-july-contract", family: "durable_goods",
    title: "Advance Durable Goods — July 2026", estimate_stage: "advance", published_at: "2026-08-26T12:30:00Z",
    source_url: "https://www.census.gov/manufacturing/m3/adv/pdf/durgd.pdf",
    readings: [{ ...housing.readings[0], id: "durable_new_orders_total", label: "Durable goods · new orders",
      value: 339_250_000_000, unit: "USD", change_basis: "monthly_total", source_excerpt: "New orders: 339,250 million dollars.",
      prior_period: { value: 335_653_000_000, period_label: "June 2026", estimate_stage: "revised", note: "Revised durable-goods orders, not all manufacturing." } },
    { ...housing.readings[0], id: "durable_ex_transport_new_orders_total", label: "Durable goods excluding transportation · new orders",
      value: 223_066_000_000, unit: "USD", change_basis: "monthly_total", prior_period: null,
      source_excerpt: "Excluding transportation: 223,066 million dollars.", reason: "Seasonally adjusted, not adjusted for inflation; new orders exclude semiconductor manufacturing." }] };
  query.mockReturnValue(ready(response(durable))); useEconomicReleaseState.setState({ family: "durable_goods" });
  render(<EconomicReleaseHistory />);
  expect(screen.getByText("$339.25B USD")).toBeVisible();
  expect(screen.getByText("$335.653B USD")).toBeVisible();
  expect(screen.getByText("$223.066B USD")).toBeVisible();
  expect(screen.getAllByText("Monthly total · not annualized · seasonally adjusted")).toHaveLength(2);
  expect(screen.getByText(/new orders exclude semiconductor manufacturing/)).toBeVisible();
  expect(screen.queryByText(/Monthly sales total|housing units\/year|before revision ·/)).not.toBeInTheDocument();
});

it("keeps the selected family free of another family's stale response while sources load", () => {
  render(<EconomicReleaseHistory />);
  fireEvent.click(screen.getByRole("button", { name: "Durable goods" }));
  expect(query).toHaveBeenLastCalledWith("durable_goods");
  expect(screen.queryByRole("article", { name: "Selected published release" })).not.toBeInTheDocument();
  expect(screen.getByText("Waiting for this release family's sources.")).toBeVisible();
});
