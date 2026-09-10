import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { GridCell, GridOut } from "../src/features/grid/models";

const mocks = vi.hoisted(() => ({ grid: vi.fn() }));
vi.mock("../src/features/grid/useGrid", () => ({ useGrid: mocks.grid }));
import { GridTab } from "../src/features/grid/GridTab";
import { gridCsv } from "../src/features/grid/export";
import { gridValue } from "../src/features/grid/models";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";
import { useEvidenceStore } from "../src/state/evidence";
import { useGridSelection } from "../src/features/grid/state";

const cell: GridCell = {
  key: "revenue", label: "Revenue, latest quarter", status: "available", kind: "filed", value: 0,
  unit: "USD", period_start: "2026-03-29", period_end: "2026-06-27", period_label: "Q3 2026", evidence_id: "F1",
  bundle: { id: "grid-aapl-revenue", title: "AAPL revenue", ticker: "AAPL", is_synthetic: false,
    citations: [{ n: "F1", ticker: "AAPL", company: "Apple Inc.", value: 0, unit: "USD", accession: "0000320193-26-000020", period_end: "2026-06-27", url: "https://www.sec.gov/Archives/aapl.htm" }] },
};
const unavailable: GridCell = { key: "gross_margin", label: "Gross margin", status: "unavailable", kind: "missing", value: null,
  reason: "No tagged gross profit is available for the latest quarter.", period_end: "2026-06-27" };
const data: GridOut = { tickers: ["AAPL"], columns: [{ key: "revenue", label: "Revenue, latest quarter" }, { key: "gross_margin", label: "Gross margin" }],
  rows: [{ ticker: "AAPL", company: "Apple Inc.", cells: [cell, unavailable] }], source: "SEC · FILED FACTS AND INDEXED HEADINGS", is_synthetic: false, availability: "degraded", message: "Companies may report on different fiscal dates." };
const ready = (value: GridOut = data) => ({ data: value, isLoading: false, isError: false, error: null, refetch: vi.fn() });

beforeEach(() => {
  useGridSelection.setState({ selected: null });
  useChatStore.getState().reset(); useEvidenceStore.setState({ bundle: null });
  useAppStore.setState({ ticker: "MSFT", watchlist: ["AAPL"] }); mocks.grid.mockReturnValue(ready());
});
afterEach(cleanup);

describe("Verified Grid", () => {
  it("shows genuine zero with its fiscal date while missing gross margin has an explanation", () => {
    render(<GridTab />);
    expect(screen.getByRole("button", { name: "Open AAPL Revenue, latest quarter source" })).toHaveTextContent("$0");
    expect(screen.getByText("No tagged gross profit is available for the latest quarter.")).toBeVisible();
    expect(screen.getByText("Q3 2026 · Period ended 2026-06-27")).toBeVisible();
  });
  it("opens the cells original company evidence without using a question", () => {
    render(<GridTab />); fireEvent.click(screen.getByRole("button", { name: "Open AAPL Revenue, latest quarter source" }));
    expect(useEvidenceStore.getState().bundle).toEqual(cell.bundle);
    expect(useChatStore.getState().questionsAsked).toBe(0);
  });
  it("keeps an empty watchlist empty and disables export", () => {
    useAppStore.setState({ watchlist: [] }); mocks.grid.mockReturnValue(ready({ ...data, tickers: [], rows: [] })); render(<GridTab />);
    expect(mocks.grid).toHaveBeenLastCalledWith([]);
    expect(screen.getByRole("button", { name: "Export grid CSV" })).toBeDisabled();
  });
  it("starts with five watched companies and offers the full watchlist for comparison", () => {
    useAppStore.setState({ watchlist: ["AAPL", "MSFT", "NVDA", "TSLA", "HOOD", "AMZN"] }); render(<GridTab />);
    expect(mocks.grid).toHaveBeenLastCalledWith(["AAPL", "MSFT", "NVDA", "TSLA", "HOOD"]);
    expect(screen.getByText(/Comparing 5 of 6 watchlist companies/)).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Choose companies" }));
    expect(screen.getByRole("checkbox", { name: "Include AMZN" })).toBeVisible();
  });
  it("loads a company beyond the first five only after applying the comparison", () => {
    const watchlist = ["AAPL", "MSFT", "NVDA", "TSLA", "HOOD", "AMZN"];
    useAppStore.setState({ watchlist }); render(<GridTab />);
    fireEvent.click(screen.getByRole("button", { name: "Choose companies" }));
    expect(screen.getByRole("checkbox", { name: "Include AMZN" })).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: "Include AAPL" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Include AMZN" }));
    expect(mocks.grid).toHaveBeenLastCalledWith(watchlist.slice(0, 5));
    fireEvent.click(screen.getByRole("button", { name: "Apply comparison" }));
    expect(mocks.grid).toHaveBeenLastCalledWith(watchlist.slice(1));
    expect(useAppStore.getState().watchlist).toEqual(watchlist);
    expect(screen.getByRole("button", { name: "Choose companies" })).toHaveFocus();
  });
  it("cancelling a draft keeps the current comparison and source cells", () => {
    render(<GridTab />);
    fireEvent.click(screen.getByRole("button", { name: "Choose companies" }));
    fireEvent.click(screen.getByRole("button", { name: "Clear selection" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(mocks.grid).toHaveBeenLastCalledWith(["AAPL"]);
    expect(screen.getByRole("button", { name: "Open AAPL Revenue, latest quarter source" })).toBeVisible();
  });
  it("keeps chosen companies when returning from another workspace", () => {
    useAppStore.setState({ watchlist: ["AAPL", "MSFT"] });
    const view = render(<GridTab />);
    fireEvent.click(screen.getByRole("button", { name: "Choose companies" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Include AAPL" }));
    fireEvent.click(screen.getByRole("button", { name: "Apply comparison" }));
    view.unmount(); render(<GridTab />);
    expect(mocks.grid).toHaveBeenLastCalledWith(["MSFT"]);
  });
  it("an intentionally empty comparison never silently selects companies or enables export", () => {
    render(<GridTab />);
    fireEvent.click(screen.getByRole("button", { name: "Choose companies" }));
    fireEvent.click(screen.getByRole("button", { name: "Clear selection" }));
    fireEvent.click(screen.getByRole("button", { name: "Apply comparison" }));
    expect(mocks.grid).toHaveBeenLastCalledWith([]);
    expect(screen.getByText(/No companies selected/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Export grid CSV" })).toBeDisabled();
  });
  it("does not expose old source cells or export while a new selection is loading", () => {
    useAppStore.setState({ watchlist: ["AAPL", "MSFT"] }); render(<GridTab />);
    fireEvent.click(screen.getByRole("button", { name: "Choose companies" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Include AAPL" }));
    fireEvent.click(screen.getByRole("button", { name: "Apply comparison" }));
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Export grid CSV" })).toBeDisabled();
  });
  it("removing a watched company while choosing frees its place and excludes it from the request", () => {
    useAppStore.setState({ watchlist: ["AAPL", "MSFT", "NVDA", "TSLA", "HOOD", "AMZN"] }); render(<GridTab />);
    fireEvent.click(screen.getByRole("button", { name: "Choose companies" }));
    act(() => useAppStore.getState().unwatch("AAPL"));
    expect(screen.getByRole("checkbox", { name: "Include AMZN" })).toBeEnabled();
    fireEvent.click(screen.getByRole("checkbox", { name: "Include AMZN" }));
    fireEvent.click(screen.getByRole("button", { name: "Apply comparison" }));
    expect(mocks.grid).toHaveBeenLastCalledWith(["MSFT", "NVDA", "TSLA", "HOOD", "AMZN"]);
  });
  it("does not show a cached grid for a different watchlist", () => {
    useAppStore.setState({ watchlist: ["MSFT"] }); render(<GridTab />);
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
  it("suppresses stale source cells on a failed refresh", () => {
    mocks.grid.mockReturnValue({ ...ready(), isError: true, error: new Error("Filing data unavailable") }); render(<GridTab />);
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Filing data unavailable");
  });
  it("displays different fiscal dates without pretending the periods align", () => {
    const second = { ...data.rows[0], ticker: "MSFT", company: "Microsoft", cells: [{ ...cell, period_end: "2026-06-30" }, unavailable] };
    useAppStore.setState({ watchlist: ["AAPL", "MSFT"] }); mocks.grid.mockReturnValue(ready({ ...data, tickers: ["AAPL", "MSFT"], rows: [data.rows[0], second] })); render(<GridTab />);
    expect([screen.getByText("Q3 2026 · Period ended 2026-06-27"), screen.getByText("Q3 2026 · Period ended 2026-06-30")]).toHaveLength(2);
  });
});

describe("source-preserving grid CSV", () => {
  it("retains exact zero, missing reasons, dates and source accession", () => {
    const csv = gridCsv(data);
    expect([csv.includes(',0,"","USD"'), csv.includes("2026-06-27"), csv.includes("0000320193-26-000020"), csv.includes(unavailable.reason!)]).toEqual([true, true, true, true]);
  });
  it("escapes formula-like text while retaining typed negative financial numbers", () => {
    const dangerous = { ...data, rows: [{ ...data.rows[0], company: "=HYPERLINK(\"https://example.com\")", cells: [{ ...cell, value: -123, text: "\t=1+1" }] }] };
    const csv = gridCsv(dangerous);
    expect([csv.includes('"\'=HYPERLINK'), csv.includes(',-123,"\'\t=1+1"')]).toEqual([true, true]);
  });
  it("includes formulas and complete dependent source snapshots", () => {
    const derived = { ...cell, key: "gross_margin" as const, kind: "derived" as const, evidence_id: "D1", bundle: {
      ...cell.bundle!, citations: [{ n: "D1", ticker: "AAPL", formula: "F1 / F2", inputs: ["F1", "F2"] }, ...cell.bundle!.citations, { n: "F2", ticker: "AAPL", value: 15, accession: "older-source" }],
    } };
    const csv = gridCsv({ ...data, rows: [{ ...data.rows[0], cells: [derived] }] });
    expect([csv.includes("F1 / F2"), csv.includes("older-source"), csv.includes("source_bundle")]).toEqual([true, true, true]);
  });
  it("displays ratios as percentages without changing their raw exported value", () => {
    const margin = { ...cell, unit: "ratio", value: 0.423456789 };
    expect([gridValue(margin), gridCsv({ ...data, rows: [{ ...data.rows[0], cells: [margin] }] }).includes(",0.423456789,")]).toEqual(["42.345679%", true]);
  });
});
