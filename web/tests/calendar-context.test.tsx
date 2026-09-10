import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { CalendarContextDetails, type CalendarMetricEvidence } from "../src/features/calendar/CalendarContextDetails";

const source = { concept: "us-gaap:Revenues", value: 109400000000, period_start: "2026-03-29", period_end: "2026-06-27", filed_date: "2026-08-02",
  form: "10-Q", accession: "0000000001-26-000001", source_url: "https://www.sec.gov/Archives/edgar/data/1/revenue.htm" };
const evidence: CalendarMetricEvidence = { metric: "revenue", period: "Q3 FY2026", period_end: "2026-06-27", unit: "USD", formula: null, derived: false, sources: [source] };
afterEach(cleanup);

it("keeps quarter input details collapsed until requested", () => {
  render(<CalendarContextDetails event={{ growth_streak: null, context_evidence: [evidence] }} />);
  expect(screen.getByRole("link", { name: "Original source ↗", hidden: true })).not.toBeVisible();
  fireEvent.click(screen.getByText("Quarter figures and growth sources"));
  expect(screen.getByRole("link", { name: "Original source ↗" })).toBeVisible();
});

it("retains an independent EPS source rather than reusing the revenue link", () => {
  render(<CalendarContextDetails event={{ growth_streak: null, context_evidence: [evidence, { ...evidence, metric: "eps", unit: "USD/shares", sources: [{ ...source, value: 2.02, concept: "us-gaap:EarningsPerShareDiluted", source_url: "https://www.sec.gov/Archives/edgar/data/1/eps.htm" }] }] }} />);
  fireEvent.click(screen.getByText("Quarter figures and growth sources"));
  const eps = screen.getByRole("region", { name: "Diluted EPS sources" });
  expect(within(eps).getByRole("link")).toHaveAttribute("href", "https://www.sec.gov/Archives/edgar/data/1/eps.htm");
  expect(eps).toHaveTextContent("2.02 USD/share");
});

it("labels a bounded growth streak as at least instead of asserting its full length", () => {
  render(<CalendarContextDetails event={{ growth_streak: 8, growth_streak_basis: "at_least", growth_streak_note: "Earlier comparable history is unavailable." }} />);
  fireEvent.click(screen.getByText("Quarter figures and growth sources"));
  expect(screen.getByText("Revenue growth streak: at least 8 quarters.")).toBeVisible();
});

it("shows both current and prior-year inputs for a revenue growth calculation", () => {
  render(<CalendarContextDetails event={{ growth_streak: null, context_evidence: [{ ...evidence, metric: "revenue_yoy", derived: true, unit: "ratio", formula: "(current - prior) / prior",
    sources: [source, { ...source, period_start: "2025-03-30", period_end: "2025-06-28", value: 94000000000, source_url: "https://www.sec.gov/Archives/edgar/data/1/prior.htm" }] }] }} />);
  fireEvent.click(screen.getByText("Quarter figures and growth sources"));
  expect(screen.getByRole("region", { name: "Revenue growth y/y sources" })).toHaveTextContent("(current - prior) / prior");
  expect(screen.getAllByRole("link")).toHaveLength(2);
});

it("labels quarter intermediates as calculations while preserving their input identities", () => {
  render(<CalendarContextDetails event={{ growth_streak: null, context_evidence: [{ ...evidence, derived: true, sources: [{ ...source, id: "annual", value: 140 }, { ...source, id: "nine-month", value: 77 }],
    derivations: [{ id: "q4", concept: "Revenues", value: 63, unit: "USD", period_start: "2026-10-01", period_end: "2026-12-31", derived: true, derived_from: "annual", op: "subtract", formula: "annual − nine-month", inputs: ["annual", "nine-month"] }], root_inputs: ["q4"] }] }} />);
  fireEvent.click(screen.getByText("Quarter figures and growth sources"));
  fireEvent.click(screen.getByText("Quarter derivations from filed inputs"));
  expect(screen.getByText("Intermediate quarter values are calculations, not directly filed quarter figures.")).toBeVisible();
  expect(screen.getByText(/annual − nine-month/)).toBeVisible();
  expect(screen.getByText("Displayed metric uses: q4")).toBeVisible();
});
