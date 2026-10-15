// G · Price chart: bars from /api/market/{t}/bars at the range in st.range,
// filing markers that open CF, the implied-move band as not available, a
// redraw at the window's new size, and loading, error, empty and unavailable.
import { act, cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useDocumentStore } from "../src/features/documents/state";
import { GWindow } from "../src/terminal/windows/G";
import { useTerminalStore } from "../src/terminal/store";
import { ACCESSION, chart, fail, installApi, PENDING, renderWindow, runtime, stats, storeWindow } from "./terminal-windows-a-fixtures";

let observers: (() => void)[] = [];
let boxWidth = 640;
let boxHeight = 300;

beforeEach(() => {
  localStorage.clear();
  observers = [];
  boxWidth = 640;
  boxHeight = 300;
  useDocumentStore.setState({ target: null });
  vi.stubGlobal("ResizeObserver", class { constructor(callback: () => void) { observers.push(callback); } observe() {} disconnect() {} });
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(() => boxWidth);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockImplementation(() => boxHeight);
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const svgWidth = () => document.querySelector(".chart-canvas svg")?.getAttribute("viewBox")?.split(" ")[2];

describe("G window", () => {
  it("draws the range's bars at the window width and redraws when the window is resized", async () => {
    const api = installApi({ "/api/runtime": runtime, "/api/market/AAPL/bars": (url: URL) => chart("AAPL", url.searchParams.get("range") ?? "", url.searchParams.get("interval") ?? "") });
    renderWindow(<GWindow />, { fn: "G", st: { range: "6M" } });
    expect(await screen.findByRole("group", { name: "AAPL price chart. Use left and right arrows to inspect bars." })).toBeInTheDocument();
    expect(api.calls.some((call) => call.startsWith("/api/market/AAPL/bars?range=6M&interval=1d&adjustment=splits"))).toBe(true);
    expect(screen.getByRole("button", { name: "6M" })).toHaveAttribute("aria-pressed", "true");
    expect(svgWidth()).toBe("640");
    boxWidth = 420;
    act(() => { observers.forEach((callback) => callback()); });
    expect(svgWidth()).toBe("420");
    expect(screen.getByText(/Market data provider · USD · split-adjusted/)).toBeInTheDocument();
  });

  it("shows the implied-move band as not available, naming the missing options source", async () => {
    installApi({ "/api/runtime": runtime, "/api/market/AAPL/bars": chart() });
    renderWindow(<GWindow />, { fn: "G" });
    expect(screen.getByText(/Implied-move band/).closest("p")).toHaveTextContent("Implied-move band: not available (options data not in sources).");
    expect(await screen.findByRole("button", { name: "1M" })).toHaveAttribute("aria-pressed", "true");
  });

  it("changes range through the window state", async () => {
    installApi({ "/api/runtime": runtime, "/api/market/AAPL/bars": chart() });
    const { scope } = renderWindow(<GWindow />, { fn: "G" });
    fireEvent.click(screen.getByRole("button", { name: "1Y" }));
    expect(scope.setSt).toHaveBeenCalledWith({ range: "1Y" });
  });

  it("opens an earnings marker's filing in CF", async () => {
    installApi({ "/api/runtime": runtime, "/api/market/AAPL/bars": chart() });
    storeWindow("G", "prep");
    renderWindow(<GWindow />, { fn: "G" });
    fireEvent.click(await screen.findByRole("button", { name: /Open 8-K · 2026-10-03/ }));
    fireEvent.click(screen.getByRole("button", { name: "Read filing in CF" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: ACCESSION, form: "8-K", item: "2.02" });
    expect(useTerminalStore.getState().pages.prep.wins.some((win) => win.fn === "CF")).toBe(true);
  });

  it("shows loading, error, unavailable and empty states", async () => {
    installApi({ "/api/runtime": runtime, "/api/market/AAPL/bars": PENDING });
    renderWindow(<GWindow />, { fn: "G" });
    expect(await screen.findByText("Loading AAPL price bars…")).toBeInTheDocument();
    cleanup();

    installApi({ "/api/runtime": runtime, "/api/market/AAPL/bars": fail(502, "Price provider failed.") });
    renderWindow(<GWindow />, { fn: "G" });
    expect(await screen.findByText("AAPL price history could not load.")).toBeInTheDocument();
    cleanup();

    installApi({ "/api/runtime": runtime, "/api/market/AAPL/bars": { ...chart(), availability: "unavailable", bars: [], message: "No price source is configured." } });
    renderWindow(<GWindow />, { fn: "G" });
    expect(await screen.findByText("Price history is unavailable.")).toBeInTheDocument();
    expect(screen.getByText("No price source is configured.")).toBeInTheDocument();
    cleanup();

    installApi({ "/api/runtime": runtime, "/api/market/AAPL/bars": { ...chart(), bars: [], message: "The provider returned no complete bars." } });
    renderWindow(<GWindow />, { fn: "G" });
    expect(await screen.findByText("No complete price bars for AAPL in this range.")).toBeInTheDocument();
  });

  it("prints both bars' dates and closes beside the change vs the prior bar", async () => {
    installApi({ "/api/runtime": runtime, "/api/market/AAPL/bars": chart() });
    renderWindow(<GWindow />, { fn: "G" });
    const change = (await screen.findByText("Change vs prior bar")).nextElementSibling!;
    expect(change).toHaveTextContent("+1 (0.44248%) · close 226 on Oct 5, 2026 → close 227 on Oct 6, 2026");
  });

  it("draws no browser-computed volume average and shows the server's 20-session average with its window", async () => {
    boxHeight = 420;
    const volume = { average: 51_000_000, current: 50_000_000, relative: 0.98, session_date: "2026-10-06", from_date: "2026-09-08", to_date: "2026-10-05",
      sessions: 20, note: "Quote-session volume divided by the average of the prior 20 supplied daily sessions.", history_retrieved_at: "2026-10-14T20:00:00Z", history_source_url: "https://finance.yahoo.com/quote/AAPL/history/" };
    installApi({ "/api/runtime": runtime, "/api/market/AAPL/bars": chart(), "/api/market/AAPL/stats": { ...stats(), volume_context: volume } });
    renderWindow(<GWindow />, { fn: "G" });
    const line = await screen.findByRole("group", { name: "Server volume context" });
    expect(line).toHaveTextContent("Volume 50,000,000 on 2026-10-06 (may be partial) · Average of the 20 sessions 2026-09-08 to 2026-10-05: 51,000,000 · 0.98× average · server market statistics, history checked Oct 14, 2026");
    expect(document.querySelector(".chart-volume-average")).toBeNull();
    expect(screen.queryByText(/Volume SMA 20/)).not.toBeInTheDocument();
  });

  it("says the average volume is not available when the server supplies no full 20-session window", async () => {
    boxHeight = 420;
    installApi({ "/api/runtime": runtime, "/api/market/AAPL/bars": chart(),
      "/api/market/AAPL/stats": { ...stats(), volume_context: { average: null, current: 5e7, relative: null, session_date: "2026-10-06", from_date: null, to_date: null, sessions: 0,
        note: "Twenty complete prior daily observations and a dated quote are required for the volume comparison." } } });
    renderWindow(<GWindow />, { fn: "G" });
    expect((await screen.findByText(/Average volume/)).closest("p")).toHaveTextContent("Average volume: not available (Twenty complete prior daily observations and a dated quote are required for the volume comparison.).");
  });
});
