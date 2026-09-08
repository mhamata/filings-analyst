import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
const spies = vi.hoisted(() => ({ overview: vi.fn(), series: vi.fn() }));
vi.mock("../src/api/queries", () => ({
  useCompany: () => ({ data: { ticker: "AAPL", name: "Apple Inc.", ingested: false, is_synthetic: false, error: null, can_ingest: false } }),
  useRuntime: () => ({ data: { is_synthetic: false } }),
  useOverview: spies.overview, useMetricSeries: spies.series,
  useFilings: () => ({ data: { filings: [], source: "SEC", message: "" } }),
}));
vi.mock("../src/features/console/MarketOverview", () => ({ MarketOverview: () => null }));
vi.mock("../src/features/console/TrendChart", () => ({ TrendChart: () => null }));
vi.mock("../src/features/console/useConsoleView", () => ({ useConsoleView: () => {} }));
import { Console } from "../src/features/console/Console";
import { useAppStore } from "../src/state/store";
describe("separate financial and narrative coverage", () => {
  it("shows available financial facts even when filing text is not indexed", () => {
    useAppStore.setState({ ticker: "AAPL" });
    spies.overview.mockReturnValue({ data: { ticker: "AAPL", source: "SEC XBRL", is_synthetic: false, period: "Q3 2026", revenue_b: 109.417, revenue_yoy: null, net_income_b: null, net_income_yoy: null, eps: null, eps_yoy: null, gross_margin: null, gross_margin_pp: null } });
    spies.series.mockReturnValue({ data: undefined });
    render(<Console />);
    expect(spies.overview).toHaveBeenCalledWith("AAPL", true);
    expect(screen.getByText("$109.417B")).toBeInTheDocument();
    expect(screen.getByText(/has no indexed filing passages yet/)).toBeInTheDocument();
    expect(screen.queryByText(/not in the facts store/)).toBeNull();
  });
});
