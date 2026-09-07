import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EconomicRelease, EconomicReleasesOut } from "../src/features/economic-releases/models";

const query = vi.hoisted(() => vi.fn());
vi.mock("../src/features/economic-releases/useEconomicReleases", () => ({ useEconomicReleases: query }));
import { EconomicReleaseHistory } from "../src/features/economic-releases/EconomicReleaseHistory";
import { readingValue } from "../src/features/economic-releases/models";
import { useEconomicReleaseState } from "../src/features/economic-releases/state";
import { useChatStore } from "../src/state/chat";

const current: EconomicRelease = {
  id: "release-second", family: "gdp", title: "GDP (Second Estimate), 2nd Quarter 2026", published_at: "2026-08-26T12:30:00Z",
  reference_period_label: "Q2 2026", reference_period_start: "2026-04-01", reference_period_end: "2026-06-30", estimate_stage: "second",
  vintage: "release_snapshot", vintage_note: "Values are as printed in this dated release, not the latest revised time series.", is_latest_release: true,
  readings: [{ id: "real_gdp_qoq_annualized", label: "Real GDP", value: 1.5, unit: "percent", change_basis: "annualized_qoq", seasonal_adjustment: "seasonally_adjusted",
    prior_period: { value: 2.1, period_label: "Q1 2026", estimate_stage: null, note: "Prior quarter as stated in this release; it can include revisions." },
    prior_estimate: { value: 1.4, period_label: "Q2 2026", estimate_stage: "advance", note: "Earlier estimate of this quarter, not a prior-quarter reading." },
    source_excerpt: "Real GDP increased at an annual rate of 1.5 percent in the second quarter of 2026.", reason: null }],
  source_url: "https://www.bea.gov/news/2026/gdp-second-estimate-2nd-quarter-2026", retrieved_at: "2026-09-07T12:00:00Z", source_updated_at: "Wed, 26 Aug 2026 12:30:00 GMT", notes: [],
};
const earlier: EconomicRelease = { ...current, id: "release-advance", title: "GDP (Advance Estimate), 2nd Quarter 2026", published_at: "2026-07-30T12:30:00Z", estimate_stage: "advance", is_latest_release: false,
  source_url: "https://www.bea.gov/news/2026/gdp-advance-estimate-2nd-quarter-2026", readings: [{ ...current.readings[0], value: 1.4, prior_estimate: null }] };
const data: EconomicReleasesOut = { family: "gdp", releases: [current, earlier], source: "BEA · dated releases", source_url: "https://www.bea.gov/news/current-releases",
  is_synthetic: false, availability: "healthy", checked_at: "2026-09-07T12:00:00Z", message: "Published snapshots are separate from future scheduled events. No consensus forecasts are supplied.", coverage_note: "Up to 3 release pages per family; not a complete economic history.", more_available: true, notes: [] };
const ready = (value = data) => ({ data: value, isLoading: false, isError: false, error: null, refetch: vi.fn() });

const retail: EconomicRelease = {
  ...current, id: "retail-july", family: "retail_sales", title: "Advance Monthly Retail Trade — July 2026",
  published_at: "2026-08-14T12:30:00Z", reference_period_label: "July 2026", reference_period_basis: "reference_month",
  reference_period_start: null, reference_period_end: null, estimate_stage: "advance",
  source_url: "https://www.census.gov/retail/marts/www/marts_current.pdf",
  readings: [
    { ...current.readings[0], id: "retail-total", label: "Retail and food services sales", unit: "USD", change_basis: "monthly_total", value: 763_602_000_000,
      prior_period: { value: 768_072_000_000, period_label: "June 2026", estimate_stage: "revised", note: "Revised sales level; still preliminary." }, prior_estimate: null,
      reason: "Nominal sales, not adjusted for price changes. Source totals are rounded to millions of dollars.", source_excerpt: "Retail and food services total: 763,602 million dollars." },
    { ...current.readings[0], id: "retail-monthly", label: "Retail sales monthly change", change_basis: "mom", value: -0.6,
      prior_period: { value: 0.2, period_label: "June 2026", estimate_stage: "unrevised", note: "Unrevised change; 90% sampling margin ±0.3 percentage points includes zero." }, prior_estimate: null,
      reason: "90% sampling confidence margin: ±0.4 percentage points.", source_excerpt: "July monthly change was -0.6 percent." },
    { ...current.readings[0], id: "retail-yearly", label: "Retail sales annual change", change_basis: "yoy", value: 5,
      prior_period: { value: 6.8, period_label: "June 2026", estimate_stage: "preliminary", note: "Prior annual change in the same release." }, prior_estimate: null,
      reason: "90% sampling confidence margin: ±0.5 percentage points.", source_excerpt: "July annual change was 5.0 percent." },
  ],
};

beforeEach(() => {
  useEconomicReleaseState.setState({ family: "gdp", selected: {} });
  useChatStore.getState().reset(); query.mockReturnValue(ready());
});
afterEach(cleanup);

const policyDecision: EconomicRelease = {
  ...current, id: "fomc-july", family: "fomc", title: "FOMC policy decision — July 29, 2026",
  published_at: "2026-07-29T18:00:00Z", reference_period_label: "July 29, 2026",
  reference_period_basis: "policy_decision", reference_period_start: null, reference_period_end: null,
  decision_date: "2026-07-29", effective_date: null, estimate_stage: "policy_decision",
  source_url: "https://www.federalreserve.gov/newsevents/pressreleases/monetary20260729a.htm",
  readings: [{ ...current.readings[0], id: "federal_funds_target_range", label: "Federal funds target range",
    value: 3.5, upper_value: 3.75, change_basis: "target_range", seasonal_adjustment: "unspecified", prior_estimate: null,
    prior_period: { value: 3.5, upper_value: 3.75, period_label: "June 17, 2026", estimate_stage: "policy_decision",
      note: "The prior statement independently establishes its adopted target range.", published_at: "2026-06-17T18:00:00Z",
      source_url: "https://www.federalreserve.gov/newsevents/pressreleases/monetary20260617a.htm" },
    source_excerpt: "The Committee decided to maintain the target range for the federal funds rate at 3-1/2 to 3-3/4 percent." }],
};

it("keeps a dated policy target band intact with the separately sourced prior decision", () => {
  query.mockReturnValue(ready({ ...data, family: "fomc", releases: [policyDecision] }));
  useEconomicReleaseState.setState({ family: "fomc" }); render(<EconomicReleaseHistory />);
  const detail = within(screen.getByRole("article", { name: "Selected published release" }));
  expect(detail.getAllByText("3.50–3.75%")).toHaveLength(2);
  expect(detail.getByText("Decision date").nextElementSibling).toHaveTextContent("July 29, 2026");
  expect(detail.getByText("Published").nextElementSibling).toHaveTextContent("Jul 29, 2026, 02:00 PM EDT");
  expect(detail.getByText(/Prior decision · June 17, 2026/)).toBeVisible();
  expect(detail.getByRole("link", { name: "Prior decision source ↗" })).toHaveAttribute("href", policyDecision.readings[0].prior_period!.source_url);
  expect(detail.getByText(/Dated policy decision · later decisions may differ/)).toBeVisible();
  expect(detail.queryByText(/seasonal adjustment|exact period dates unverified|Effective date/)).not.toBeInTheDocument();
  expect(useChatStore.getState().questionsAsked).toBe(0);
});

it("shows an effective date only when the policy source explicitly supplies it", () => {
  query.mockReturnValue(ready({ ...data, family: "fomc", releases: [{ ...policyDecision, effective_date: "2026-07-30" }] }));
  useEconomicReleaseState.setState({ family: "fomc" }); render(<EconomicReleaseHistory />);
  expect(screen.getByText("Effective date stated in the source: 2026-07-30.")).toBeVisible();
});

it.each([null, undefined, Number.NaN, Number.POSITIVE_INFINITY, 3.25])("withholds a policy range with an invalid upper endpoint: %s", (upper) => {
  expect(readingValue(3.5, "percent", "target_range", upper)).toBe("Unavailable");
});

it("preserves zero bounds and does not convert a range into a change or a dollar total", () => {
  expect(readingValue(0, "percent", "target_range", 0.25)).toBe("0.00–0.25%");
  expect(readingValue(3.5, "percent", "mom", 3.75)).toBe("Unavailable");
  expect(readingValue(3.5, "USD", "target_range", 3.75)).toBe("Unavailable");
});

it("shows nominal monthly retail totals separately from adjusted changes and sampling uncertainty", () => {
  query.mockReturnValue(ready({ ...data, family: "retail_sales", releases: [retail] }));
  useEconomicReleaseState.setState({ family: "retail_sales" });
  render(<EconomicReleaseHistory />);
  expect(screen.getByRole("button", { name: "Retail sales" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByText("$763.602B USD")).toBeVisible();
  expect(screen.getByText("$768.072B USD")).toBeVisible();
  expect(screen.getByText("Monthly sales total · not annualized · seasonally adjusted")).toBeVisible();
  expect(screen.getByText(/Nominal sales, not adjusted for price changes/)).toBeVisible();
  expect(screen.getByText(/Unrevised change; 90% sampling margin ±0.3 percentage points includes zero/)).toBeVisible();
  expect(screen.getByText("-0.6%")).toBeVisible();
  expect(screen.getByText("5.0%")).toBeVisible();
  expect(screen.queryByText(/before revision ·/)).not.toBeInTheDocument();
});

it("keeps the retail release embargo distinct from its reference month and mutable PDF", () => {
  query.mockReturnValue(ready({ ...data, family: "retail_sales", releases: [retail] }));
  useEconomicReleaseState.setState({ family: "retail_sales" });
  render(<EconomicReleaseHistory />);
  const detail = within(screen.getByRole("article", { name: "Selected published release" }));
  expect(detail.getByText("Published").nextElementSibling).toHaveTextContent("Aug 14, 2026, 08:30 AM EDT");
  expect(detail.getByText("Reference month").nextElementSibling).toHaveTextContent("July 2026");
  expect(detail.getByRole("link", { name: "Publisher's current PDF ↗" })).toHaveAttribute("href", retail.source_url);
  expect(detail.getByText(/Census replaces this PDF/)).toBeVisible();
});

it("formats full retail dollars once and keeps million-dollar precision across compact currency units", () => {
  expect([readingValue(763_602_000_000, "USD", "monthly_total"), readingValue(1_003_456_000_000, "USD", "monthly_total"), readingValue(null, "USD")])
    .toEqual(["$763.602B USD", "$1.003456T USD", "Unavailable"]);
});

it("separates the publication date from the quarter measured", () => {
  render(<EconomicReleaseHistory />);
  const detail = within(screen.getByRole("article", { name: "Selected published release" }));
  expect(detail.getByText("Published").nextElementSibling).toHaveTextContent("Aug 26, 2026, 08:30 AM EDT");
  expect(detail.getByText("Period measured").nextElementSibling).toHaveTextContent("Q2 2026 · 2026-04-01 to 2026-06-30");
});

it("labels annualized GDP change instead of presenting it as a monthly percentage", () => {
  render(<EconomicReleaseHistory />);
  expect(screen.getByText("Quarter over quarter · annualized · seasonally adjusted")).toBeVisible();
  expect(screen.getByText("1.5%")).toBeVisible();
});

it("does not conflate the prior quarter with an earlier estimate of the current quarter", () => {
  render(<EconomicReleaseHistory />);
  expect(screen.getByText("Prior period · Q1 2026:").parentElement).toHaveTextContent("2.1%");
  expect(screen.getByText("Earlier estimate · Q2 2026 · Advance estimate:").parentElement).toHaveTextContent("1.4%");
});

it("selects an archived release without creating a model question", () => {
  render(<EconomicReleaseHistory />);
  const history = within(screen.getByRole("group", { name: "Release publication history" }));
  fireEvent.click(history.getByRole("button", { name: /Jul 30, 2026/ }));
  expect(screen.getByRole("heading", { level: 3 })).toHaveTextContent("GDP (Advance Estimate)");
  expect(useChatStore.getState().questionsAsked).toBe(0);
});

it("opens the exact selected release source and its supporting text", () => {
  render(<EconomicReleaseHistory />);
  const detail = within(screen.getByRole("article", { name: "Selected published release" }));
  fireEvent.click(detail.getByText("Read the supporting release text"));
  expect(detail.getByText(/Real GDP increased at an annual rate/)).toBeVisible();
  expect(detail.getByRole("link", { name: "Original source ↗" })).toHaveAttribute("href", current.source_url);
});

it("retains the selection when returning to release history", () => {
  const first = render(<EconomicReleaseHistory />);
  fireEvent.click(within(screen.getByRole("group", { name: "Release publication history" })).getByRole("button", { name: /Jul 30, 2026/ }));
  first.unmount(); render(<EconomicReleaseHistory />);
  expect(screen.getByRole("heading", { level: 3 })).toHaveTextContent("GDP (Advance Estimate)");
});

it("suppresses old-family readings while switching to Income and PCE", () => {
  render(<EconomicReleaseHistory />);
  fireEvent.click(screen.getByRole("button", { name: "Income & PCE" }));
  expect(query).toHaveBeenLastCalledWith("personal_income");
  expect(screen.queryByRole("article", { name: "Selected published release" })).not.toBeInTheDocument();
});

it("labels monthly and year-over-year PCE readings separately without annualizing", () => {
  useEconomicReleaseState.setState({ family: "personal_income" });
  const pce: EconomicRelease = { ...current, family: "personal_income", estimate_stage: "monthly_release", readings: [
    { ...current.readings[0], id: "pce_mom", label: "PCE price index", value: .2, change_basis: "mom", seasonal_adjustment: "unspecified", prior_period: null, prior_estimate: null },
    { ...current.readings[0], id: "pce_yoy", label: "PCE price index", value: 3.7, change_basis: "yoy", seasonal_adjustment: "unspecified", prior_period: null, prior_estimate: null }] };
  query.mockReturnValue(ready({ ...data, family: "personal_income", releases: [pce] }));
  render(<EconomicReleaseHistory />);
  expect(screen.getByRole("article", { name: "PCE price index Month over month · not annualized" })).toHaveTextContent("0.2%");
  expect(screen.getByRole("article", { name: "PCE price index Year over year" })).toHaveTextContent("3.7%");
});

it("explains partial history while retaining a verified release", () => {
  query.mockReturnValue(ready({ ...data, availability: "degraded", notes: ["Archive unavailable. Historical coverage is partial."] }));
  render(<EconomicReleaseHistory />);
  expect(screen.getByText("Archive unavailable. Historical coverage is partial.")).toBeVisible();
  expect(screen.getByRole("article", { name: "Selected published release" })).toBeVisible();
});

it("hides stale source values after a refresh failure and allows retry", () => {
  const refetch = vi.fn(); query.mockReturnValue({ ...ready(), isError: true, error: new Error("Source unavailable"), refetch });
  render(<EconomicReleaseHistory />);
  fireEvent.click(screen.getByRole("button", { name: "Retry release sources" }));
  expect([screen.queryByText("1.5%"), refetch.mock.calls.length]).toEqual([null, 1]);
});

it("shows the unavailable reason instead of inventing a missing actual value", () => {
  query.mockReturnValue(ready({ ...data, releases: [{ ...current, readings: [{ ...current.readings[0], value: null, reason: "No unambiguous reading in the source." }] }] }));
  render(<EconomicReleaseHistory />);
  expect(screen.getByText("Unavailable")).toBeVisible();
  expect(screen.getByText("No unambiguous reading in the source.")).toBeVisible();
});

it("keeps retrieval time and revision caveats accessible", () => {
  render(<EconomicReleaseHistory />);
  fireEvent.click(screen.getByText("Source retrieval details"));
  fireEvent.click(screen.getByText("Versions and revision policy"));
  expect(screen.getByText(/Retrieved Sep 7, 2026, 08:00 AM EDT/)).toHaveTextContent("Last-Modified");
  expect(screen.getByText(/not the latest revised time series/)).toBeVisible();
});

it("does not attach unsupported source links", () => {
  query.mockReturnValue(ready({ ...data, source_url: null, releases: [{ ...current, source_url: "javascript:alert(1)" }] }));
  render(<EconomicReleaseHistory />);
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});

it("states the three-release history limit", () => {
  render(<EconomicReleaseHistory />);
  expect(screen.getByText(/Earlier releases exist beyond this three-page view/)).toBeVisible();
});

it("keeps genuine zero and percentage point units unchanged", () => {
  expect([readingValue(0), readingValue(.2), readingValue(-.1), readingValue(null)]).toEqual(["0.0%", "0.2%", "-0.1%", "Unavailable"]);
});

it("labels a CPI feed clock and missing period year without inventing release dates", () => {
  useEconomicReleaseState.setState({ family: "cpi" });
  const cpi: EconomicRelease = { ...current, family: "cpi", title: "CPI feed summary", publication_basis: "feed_entry",
    published_at: "2026-08-12T07:51:16-04:00", reference_period_label: "July (year not stated)", reference_period_start: null, reference_period_end: null,
    vintage: "feed_snapshot", estimate_stage: "monthly_release", source_url: "https://www.bls.gov/feed/cpi.rss",
    release_url: "https://www.bls.gov/news.release/archives/cpi_08122026.htm",
    readings: [{ ...current.readings[0], label: "CPI all items", change_basis: "yoy", seasonal_adjustment: "not_seasonally_adjusted", prior_period: null, prior_estimate: null }] };
  query.mockReturnValue(ready({ ...data, family: "cpi", releases: [cpi], more_available: false }));
  render(<EconomicReleaseHistory />);
  const detail = within(screen.getByRole("article", { name: "Selected published release" }));
  expect(detail.getByText("Feed entry published").parentElement).toHaveTextContent("07:51 AM EDT");
  expect(detail.getByText(/exact period dates unverified/)).toHaveTextContent("July (year not stated)");
  expect(detail.getByText("Year over year · not seasonally adjusted")).toBeVisible();
  expect(detail.getByRole("link", { name: "Publisher feed ↗" })).toHaveAttribute("href", cpi.source_url);
  expect(detail.getByRole("link", { name: "Linked full release ↗" })).toHaveAttribute("href", cpi.release_url);
  expect(detail.queryByText(/2026-07-01|08:30|Prior period/)).not.toBeInTheDocument();
});

it("clears prior-family figures while CPI sources are loading", () => {
  render(<EconomicReleaseHistory />);
  fireEvent.click(screen.getByRole("button", { name: "CPI" }));
  expect(query).toHaveBeenLastCalledWith("cpi");
  expect(screen.queryByRole("article", { name: "Selected published release" })).not.toBeInTheDocument();
});

it("shows readings before the collapsed detailed coverage and revision text", () => {
  render(<EconomicReleaseHistory />);
  const value = screen.getByText("1.5%");
  const coverage = screen.getByText(data.coverage_note);
  expect(value).toBeVisible();
  expect(coverage).not.toBeVisible();
  expect(screen.getByText(current.vintage_note)).not.toBeVisible();
  expect(value.compareDocumentPosition(coverage)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
});

function claimsRelease(): EconomicRelease {
  return { ...current, id: "claims-september", family: "jobless_claims", title: "Unemployment Insurance Weekly Claims",
    published_at: "2026-09-03T12:30:00Z", estimate_stage: "weekly_release", reference_period_basis: "week_ending",
    reference_period_label: "Week ending August 29, 2026", reference_period_start: null, reference_period_end: "2026-08-29",
    source_url: "https://www.dol.gov/ui/data.pdf", readings: [{ ...current.readings[0],
      id: "initial_claims", label: "Initial jobless claims", unit: "claims", value: 206000, change_basis: "weekly_level",
      prior_period: { value: 204000, period_label: "Week ending August 22, 2026", estimate_stage: null, note: "Revised up by 1,000 in this release." },
      prior_period_unrevised: { value: 203000, period_label: "Week ending August 22, 2026", estimate_stage: null, note: "Previously reported value, before this release's revision." },
      change_from_prior_period: 2000, prior_estimate: null,
      source_excerpt: "Initial claims were 206,000, an increase of 2,000 from the previous week's revised level of 204,000." }] };
}

function showClaims(release = claimsRelease()) {
  useEconomicReleaseState.setState({ family: "jobless_claims" });
  query.mockReturnValue(ready({ ...data, family: "jobless_claims", releases: [release], more_available: false }));
  render(<EconomicReleaseHistory />);
  return within(screen.getByRole("article", { name: "Selected published release" }));
}

it("shows claims as counts and keeps the revised comparison separate from its former value", () => {
  const detail = showClaims();
  const reading = detail.getByRole("article", { name: "Initial jobless claims Weekly count" });
  expect(reading).toHaveTextContent("206,000");
  expect(reading).toHaveTextContent("Change from prior week: +2,000 claims");
  expect(detail.getByText("Prior period · Week ending August 22, 2026:").parentElement).toHaveTextContent("204,000");
  expect(detail.getByText("Prior week before revision · Week ending August 22, 2026:").parentElement).toHaveTextContent("203,000");
  expect(reading).not.toHaveTextContent("%");
  expect(detail.queryByText(/Earlier estimate/)).not.toBeInTheDocument();
});

it("preserves the printed week ending without inventing an interval start", () => {
  const detail = showClaims();
  expect(detail.getByText("Period measured").nextElementSibling).toHaveTextContent(/^Week ending August 29, 2026$/);
  expect(detail.getByText("Published").nextElementSibling).toHaveTextContent("Sep 3, 2026, 08:30 AM EDT");
  expect(detail.getByRole("link", { name: "Publisher's current PDF ↗" })).toHaveAttribute("href", "https://www.dol.gov/ui/data.pdf");
  expect(detail.getByText(/DOL replaces this PDF for each release/)).toBeVisible();
});

it("keeps fractional moving-average claims and negative weekly changes", () => {
  const release = claimsRelease();
  release.readings[0] = { ...release.readings[0], label: "Initial claims moving average", value: 207250.25,
    change_basis: "four_week_average", change_from_prior_period: -500.25, prior_period_unrevised: null };
  const detail = showClaims(release);
  expect(detail.getByRole("article", { name: "Initial claims moving average Four-week moving average" })).toHaveTextContent("207,250.25");
  expect(detail.getByText("Change from prior week:").parentElement).toHaveTextContent("-500.25 claims");
});

it("keeps a genuine zero change and does not manufacture a revision", () => {
  const release = claimsRelease();
  release.readings[0] = { ...release.readings[0], change_from_prior_period: 0, prior_period_unrevised: null };
  const detail = showClaims(release);
  expect(detail.getByText("Change from prior week:").parentElement).toHaveTextContent("0 claims");
  expect(detail.queryByText(/Prior week before revision/)).not.toBeInTheDocument();
});

it("withholds prior-family values when switching to jobless claims", () => {
  render(<EconomicReleaseHistory />);
  fireEvent.click(screen.getByRole("button", { name: "Jobless claims" }));
  expect(query).toHaveBeenLastCalledWith("jobless_claims");
  expect(screen.queryByRole("article", { name: "Selected published release" })).not.toBeInTheDocument();
  expect(useChatStore.getState().questionsAsked).toBe(0);
});

function employmentRelease(): EconomicRelease {
  return { ...current, id: "employment-feed", family: "employment", title: "Employment Situation feed summary",
    publication_basis: "feed_entry", published_at: "2026-09-04T11:51:08.695000Z",
    reference_period_label: "August (year not stated)", reference_period_basis: "reference_month", reference_period_start: null, reference_period_end: null,
    estimate_stage: "monthly_release", vintage: "feed_snapshot", source_updated_at: null,
    vintage_note: "Latest feed summary; full-release revisions may differ.",
    source_url: "https://www.bls.gov/feed/empsit.rss", release_url: "https://www.bls.gov/news.release/archives/empsit_09042026.htm",
    readings: [
      { ...current.readings[0], id: "nonfarm_payroll_change", label: "Total nonfarm payroll employment · monthly change",
        value: 162000, unit: "jobs", change_basis: "mom", seasonal_adjustment: "unspecified", prior_period: null, prior_estimate: null,
        source_excerpt: "Total nonfarm payroll employment increased by 162,000 in August." },
      { ...current.readings[0], id: "unemployment_rate", label: "Unemployment rate", value: 4.1, unit: "percent",
        change_basis: "monthly_level", seasonal_adjustment: "unspecified", prior_period: null, prior_estimate: null,
        source_excerpt: "The unemployment rate was 4.1 percent in August." },
    ] };
}

function showEmployment(release = employmentRelease()) {
  useEconomicReleaseState.setState({ family: "employment" });
  query.mockReturnValue(ready({ ...data, family: "employment", releases: [release], more_available: false,
    source: "BLS · Employment Situation", source_url: release.source_url }));
  render(<EconomicReleaseHistory />);
  return within(screen.getByRole("article", { name: "Selected published release" }));
}

it("formats monthly payroll changes as signed jobs and unemployment as a percentage level", () => {
  const detail = showEmployment();
  const payroll = detail.getByRole("article", { name: "Total nonfarm payroll employment · monthly change Month over month · not annualized" });
  const unemployment = detail.getByRole("article", { name: "Unemployment rate Monthly rate" });
  expect(payroll).toHaveTextContent("+162,000 jobs");
  expect(payroll).not.toHaveTextContent("%");
  expect(unemployment).toHaveTextContent("4.1%");
  expect(unemployment).not.toHaveTextContent("Month over month");
  expect(detail.getAllByText(/seasonal adjustment not stated/)).toHaveLength(2);
});

it("retains decreases and genuine zero payroll changes without inventing unavailable counts", () => {
  expect([readingValue(-22000, "jobs", "mom"), readingValue(0, "jobs", "mom"),
    readingValue(null, "jobs", "mom"), readingValue(Number.NaN, "jobs", "mom")]).toEqual([
    "-22,000 jobs", "0 jobs", "Unavailable", "Unavailable",
  ]);
});

it("keeps employment feed publication separate from an unverified reference year and release time", () => {
  const release = employmentRelease();
  const detail = showEmployment(release);
  expect(detail.getByText("Feed entry published").parentElement).toHaveTextContent("07:51 AM EDT");
  expect(detail.getByText("Reference month").nextElementSibling).toHaveTextContent(/^August \(year not stated\)$/);
  expect(detail.getByText(/The feed timestamp is not the release announcement time/)).toBeVisible();
  expect(screen.getByText("Latest publisher feed summary")).toBeVisible();
  expect(detail.getByRole("link", { name: "Publisher feed ↗" })).toHaveAttribute("href", release.source_url);
  expect(detail.getByRole("link", { name: "Linked full release ↗" })).toHaveAttribute("href", release.release_url);
  expect(detail.queryByText(/08:30|2026-08-01|Prior period|Earlier estimate/)).not.toBeInTheDocument();
});

it("opens employment without leaving prior-family readings on screen or creating a question", () => {
  render(<EconomicReleaseHistory />);
  fireEvent.click(screen.getByRole("button", { name: "Employment" }));
  expect(query).toHaveBeenLastCalledWith("employment");
  expect(useEconomicReleaseState.getState().family).toBe("employment");
  expect(screen.queryByRole("article", { name: "Selected published release" })).not.toBeInTheDocument();
  expect(useChatStore.getState().questionsAsked).toBe(0);
});

it("keeps the employment family selected after leaving and reopening the readings pane", () => {
  const first = render(<EconomicReleaseHistory />);
  fireEvent.click(screen.getByRole("button", { name: "Employment" }));
  first.unmount();
  render(<EconomicReleaseHistory />);
  expect(screen.getByRole("button", { name: "Employment" })).toHaveAttribute("aria-pressed", "true");
});

it("withholds an unsafe employment archive link while preserving the supporting feed text", () => {
  const release = employmentRelease(); release.release_url = "javascript:alert(1)";
  const detail = showEmployment(release);
  expect(detail.queryByRole("link", { name: "Linked full release ↗" })).not.toBeInTheDocument();
  fireEvent.click(detail.getAllByText("Read the supporting release text")[0]);
  expect(detail.getByText(release.readings[0].source_excerpt)).toBeVisible();
});

it("shows a full employment PDF as its dated release and reference month with a mutable source link", () => {
  const release = employmentRelease();
  Object.assign(release, { title: "The Employment Situation — August 2026", publication_basis: "official_release",
    published_at: "2026-09-04T12:30:00Z", vintage: "release_snapshot", reference_period_label: "August 2026",
    source_url: "https://www.bls.gov/news.release/pdf/empsit.pdf", release_url: null });
  release.readings = release.readings.map((reading) => ({ ...reading, seasonal_adjustment: "seasonally_adjusted" }));
  release.readings[0] = { ...release.readings[0], prior_period: { value: 120000, period_label: "July 2026", estimate_stage: null, note: "Revised in this release." },
    prior_period_unrevised: { value: 110000, period_label: "July 2026", estimate_stage: null, note: "Previously reported before this revision." } };
  const detail = showEmployment(release);
  expect(detail.getByText("Published").parentElement).toHaveTextContent("08:30 AM EDT");
  expect(detail.getByText("Reference month").nextElementSibling).toHaveTextContent(/^August 2026$/);
  expect(detail.getByRole("link", { name: "Publisher's current PDF ↗" })).toHaveAttribute("href", release.source_url);
  expect(detail.getByText(/BLS replaces this PDF for each release/)).toBeVisible();
  expect(detail.getByText("Prior period · July 2026:").parentElement).toHaveTextContent("+120,000 jobs");
  expect(detail.getByText("Prior period before revision · July 2026:").parentElement).toHaveTextContent("+110,000 jobs");
  expect(detail.queryByText(/Feed entry published|Prior week|2026-08-01|2026-08-31/)).not.toBeInTheDocument();
});

it("shows full CPI publication and reference month with monthly and annual prior values", () => {
  const release: EconomicRelease = { ...current, id: "cpi-pdf", family: "cpi", title: "Consumer Price Index — July 2026",
    publication_basis: "official_release", published_at: "2026-08-12T12:30:00Z", vintage: "release_snapshot",
    reference_period_label: "July 2026", reference_period_basis: "reference_month", reference_period_start: null, reference_period_end: null,
    estimate_stage: "monthly_release", source_url: "https://www.bls.gov/news.release/pdf/cpi.pdf", release_url: null,
    readings: [
      { ...current.readings[0], id: "cpi_all_items_mom", label: "CPI-U · all items", value: 0.1, unit: "percent", change_basis: "mom",
        seasonal_adjustment: "seasonally_adjusted", prior_estimate: null,
        prior_period: { value: -0.4, period_label: "June 2026", estimate_stage: null, note: "Prior seasonally adjusted monthly change printed in this release." } },
      { ...current.readings[0], id: "cpi_all_items_yoy", label: "CPI-U · all items", value: 3.4, unit: "percent", change_basis: "yoy",
        seasonal_adjustment: "not_seasonally_adjusted", prior_estimate: null,
        prior_period: { value: 3.5, period_label: "12 months ending June 2026", estimate_stage: null, note: "Prior unadjusted annual change printed in this release." } },
    ] };
  useEconomicReleaseState.setState({ family: "cpi" });
  query.mockReturnValue(ready({ ...data, family: "cpi", releases: [release], more_available: false, source: "BLS · CPI PDF", source_url: release.source_url }));
  render(<EconomicReleaseHistory />);
  const detail = within(screen.getByRole("article", { name: "Selected published release" }));
  expect(detail.getByText("Published").parentElement).toHaveTextContent("08:30 AM EDT");
  expect(detail.getByText("Reference month").nextElementSibling).toHaveTextContent(/^July 2026$/);
  expect(detail.getByRole("link", { name: "Publisher's current PDF ↗" })).toHaveAttribute("href", release.source_url);
  expect(detail.getByText(/BLS replaces this PDF for each release/)).toBeVisible();
  expect(detail.getByText("Prior period · June 2026:").parentElement).toHaveTextContent("-0.4%");
  expect(detail.getByText("Prior period · 12 months ending June 2026:").parentElement).toHaveTextContent("3.5%");
  expect(detail.queryByText(/Feed entry published|Earlier estimate|2026-07-01|2026-07-31/)).not.toBeInTheDocument();
  expect(useChatStore.getState().questionsAsked).toBe(0);
});
