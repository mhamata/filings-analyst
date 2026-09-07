import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { GridOut } from "../src/features/grid/models";
import { grossMarginBundle, grossMarginFinancials } from "./gross-margin.fixture";
import { metricBatch } from "./metric-comparison.fixture";

const queries = vi.hoisted(() => ({ metrics: vi.fn(), grid: vi.fn(), financials: vi.fn() }));
vi.mock("../src/features/company-metrics/useMetricComparison", () => ({ useMetricComparison: queries.metrics }));
vi.mock("../src/features/company-metrics/queries", () => ({ useValuationPerformance: () => ({}) }));
vi.mock("../src/features/grid/useGrid", () => ({ useGrid: queries.grid }));
vi.mock("../src/features/financials/useFinancials", () => ({ useFinancials: queries.financials }));

import { CompanyMetrics } from "../src/features/company-metrics/CompanyMetrics";
import { validateMetricBatch } from "../src/features/company-metrics/comparison";
import { useCompanyMetricsState } from "../src/features/company-metrics/state";
import { FinancialsTab } from "../src/features/financials/FinancialsTab";
import { DEFAULT_FINANCIAL_VIEW, useFinancialView } from "../src/features/financials/state";
import { GridTab } from "../src/features/grid/GridTab";
import { useGridSelection } from "../src/features/grid/state";
import { EvidencePane } from "../src/features/evidence/EvidencePane";
import { openStandaloneEvidence } from "../src/features/evidence/open";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";
import { useEvidenceStore } from "../src/state/evidence";

const ready = <T,>(data: T) => ({ data, isLoading: false, isError: false, refetch: vi.fn() });
const source = (id: string) => fireEvent.click(within(screen.getByRole("region", { name: "Evidence" }))
  .getAllByRole("button", { name: `Go to source ${id}` })[0]);

beforeEach(() => {
  useChatStore.getState().reset();
  useEvidenceStore.setState({ bundle: null });
  useAppStore.setState({ ticker: "AAPL", watchlist: ["META"] });
  useCompanyMetricsState.setState({ view: "metrics", mode: "quarterly" });
  useGridSelection.setState({ selected: null });
  useFinancialView.setState({ ...DEFAULT_FINANCIAL_VIEW });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

function expectDerived(id: string, formula: string) {
  const pane = screen.getByRole("region", { name: "Evidence" });
  expect(pane).toHaveTextContent(`Binding · [${id}]`);
  expect(pane).toHaveTextContent(formula);
  expect(pane).toHaveTextContent("Synthetic demo data");
  expect(pane.querySelector(".fpill")).toHaveTextContent("derived");
  expect(within(pane).queryByRole("table")).not.toBeInTheDocument();
}

describe("nested gross-margin source navigation", () => {
  it.each(["Metrics peer", "Grid"])("opens derived gross profit and both original inputs from %s without changing the active company", (entry) => {
    const bundle = grossMarginBundle(), ask = vi.spyOn(useChatStore.getState(), "ask").mockResolvedValue(undefined);
    if (entry === "Metrics peer") {
      const data = metricBatch([{ ticker: "META", cik: 1326801, value: .8 }]);
      data.rows[0].median!.value = .8;
      Object.assign(data.rows[0].median!.members[0], { evidence_id: "D-gross-margin-quarterly", bundle });
      validateMetricBatch(data, "AAPL", "quarterly", ["META"], true, null);
      queries.metrics.mockReturnValue({ ...ready(data), peers: ["META"], assessed: 1, unassessed: 0, isFetching: false, restart: vi.fn() });
      render(<><CompanyMetrics ticker="AAPL" /><EvidencePane /></>);
      fireEvent.click(screen.getByText("80%"));
      fireEvent.click(screen.getByRole("button", { name: "Open META Gross margin peer source" }));
    } else {
      const data: GridOut = { tickers: ["META"], columns: [{ key: "gross_margin", label: "Gross margin" }], rows: [{ ticker: "META", company: "META synthetic margin fixture",
        cells: [{ key: "gross_margin", label: "Gross margin", status: "available", kind: "derived", value: .8, unit: "ratio", period_start: "2026-04-01", period_end: "2026-06-30", period_label: "Q2 2026",
          evidence_id: "D-gross-margin-quarterly", bundle }] }], source: "SYNTHETIC DEMO GRID", is_synthetic: true, availability: "healthy", message: "Illustrative, not company-reported." };
      queries.grid.mockReturnValue(ready(data));
      render(<><GridTab /><EvidencePane /></>);
      expect(screen.getByRole("button", { name: "Open META Gross margin source" }).parentElement).toHaveTextContent("Derived");
      fireEvent.click(screen.getByRole("button", { name: "Open META Gross margin source" }));
    }
    expectDerived("D-gross-margin-quarterly", "Quarterly gross profit ÷ revenue");
    source("D-gross-profit-quarterly");
    expectDerived("D-gross-profit-quarterly", "Revenue − cost of revenue");
    source("F-cost-2026-06-30");
    let pane = screen.getByRole("region", { name: "Evidence" });
    expect(pane).toHaveTextContent("demo-margin-META-2026-06-30");
    expect(within(pane).getByRole("table")).toHaveTextContent("Cost of revenue2026-06-30$26.0M");
    fireEvent.keyDown(pane, { key: "]" });
    source("F-revenue-2026-06-30");
    pane = screen.getByRole("region", { name: "Evidence" });
    expect(within(pane).getByRole("table")).toHaveTextContent("Revenue2026-06-30$130.0M");
    expect([useAppStore.getState().ticker, useEvidenceStore.getState().bundle?.ticker, useEvidenceStore.getState().bundle?.is_synthetic, useChatStore.getState().questionsAsked]).toEqual(["AAPL", "META", true, 0]);
    expect(ask).not.toHaveBeenCalled();
  });

  it("keeps the raw subtotal missing while Financials TTM opens four individually resolved gross-profit quarters", () => {
    const data = grossMarginFinancials(), ask = vi.spyOn(useChatStore.getState(), "ask").mockResolvedValue(undefined);
    useAppStore.setState({ ticker: "META" });
    queries.financials.mockReturnValue(ready(data));
    render(<><FinancialsTab onOpenEvidence={(id, selected) => openStandaloneEvidence({ id: "financials-META-synthetic", title: "META synthetic TTM financials",
      ticker: selected.ticker, is_synthetic: selected.is_synthetic, citations: selected.citations }, id)} /><EvidencePane /></>);
    fireEvent.change(screen.getByRole("combobox", { name: "Period view" }), { target: { value: "annual_ttm" } });
    expect(screen.getByRole("rowheader", { name: "Gross profit USD millions" }).parentElement).toHaveTextContent("UnavailableNo directly filed gross-profit subtotal.");
    fireEvent.click(screen.getByRole("button", { name: "Open Gross margin, TTM · Q2 2026 formula" }));
    expectDerived("D-gross-margin-ttm", "TTM gross profit ÷ revenue");
    source("D-gross-profit-ttm");
    expectDerived("D-gross-profit-ttm", "Sum of four verified gross-profit quarters");
    const pane = screen.getByRole("region", { name: "Evidence" });
    for (const id of ["D-gross-profit-2025-09-30", "F-gross-profit-2025-12-31", "D-gross-profit-2026-03-31", "D-gross-profit-2026-06-30"]) expect(within(pane).getAllByRole("button", { name: `Go to source ${id}` })).toHaveLength(2);
    source("F-gross-profit-2025-12-31");
    expect(within(pane).getByRole("table")).toHaveTextContent("Gross profit2025-12-31$88.0M");
    expect(pane.querySelector(".fpill")).toHaveTextContent("SYNTHETIC FIXTURE");
    fireEvent.click(screen.getByRole("button", { name: "Open Gross margin, TTM · Q2 2026 formula" }));
    source("D-gross-profit-ttm");
    source("D-gross-profit-2025-09-30");
    expectDerived("D-gross-profit-2025-09-30", "Revenue − cost of revenue");
    source("F-cost-2025-09-30");
    expect(pane).toHaveTextContent("demo-margin-META-2025-09-30");
    expect(within(pane).getByRole("table")).toHaveTextContent("Cost of revenue2025-09-30$20.0M");
    expect(useEvidenceStore.getState().bundle?.citations.filter((citation) => citation.metric === "Derived gross profit")).toEqual(Array(3).fill(expect.objectContaining({ derived: true, form: "derived", accession: null })));
    expect([useChatStore.getState().questionsAsked, ask.mock.calls.length]).toEqual([0, 0]);
  });
});
