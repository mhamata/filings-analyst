// QM watchlist monitor: rows come from the existing watchlist (or the four
// link-group issuers), print dates from the calendar and releases, revenue
// YoY and P/E only where the server supplies them, alerts from the
// browser-local alert rules, and a row click loads that issuer into the
// window's link group.
import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/features/documents/queries", async () => ({ useWorkspaceQuery: (await import("./terminal-windows-b.harness")).resolve }));
vi.mock("../src/api/queries", () => ({ useRuntime: () => ({ data: { mode: "live", is_synthetic: false }, isError: false, isLoading: false }) }));
// No research account here; tests/qm-server-unread.test.tsx covers the account inbox count.
vi.mock("../src/features/alerts/server", async (importOriginal) => ({
  ...await importOriginal<typeof import("../src/features/alerts/server")>(), useServerUnread: () => ({ ready: false, byTicker: new Map() }),
}));

import { useAlertStore } from "../src/features/alerts/store";
import { useAppStore } from "../src/state/store";
import { defaultPrefs } from "../src/terminal/layout";
import { useTerminalStore } from "../src/terminal/store";
import { QMWindow } from "../src/terminal/windows/QM";
import {
  calendarEvent, calendarOut, loadingEverywhere, metricsOut, renderWindow, reportedEvent, reportedOut, resetRoutes, route, valuationOut, watchlistOut, errorBox,
} from "./terminal-windows-b.harness";

const WATCH = ["AAPL", "MSFT", "NVDA"];

function marketQm() {
  useTerminalStore.setState({ ...defaultPrefs(), page: "market", undo: [], history: [], toasts: [], helpOpen: false, flash: null });
  const qm = useTerminalStore.getState().pages.market.wins.find((win) => win.fn === "QM")!;
  useTerminalStore.getState().setLink(qm.uid, "amber");
  return qm.uid;
}

function routes(tickers = WATCH) {
  route(/^\/api\/watchlist\?/, { data: watchlistOut(tickers) });
  route(/^\/api\/calendar\?/, { data: calendarOut([calendarEvent("AAPL", "2099-10-29"), calendarEvent("MSFT", "2099-10-21", { status: "expected", time: "Time unannounced" })]) });
  route(/^\/api\/calendar\/earnings\/reported\?/, { data: reportedOut(tickers, [reportedEvent("NVDA", "2026-08-27", "0001045810-26-000080")]) });
  for (const ticker of tickers) {
    route(new RegExp(`^/api/companies/${ticker}/metrics\\?mode=quarterly`), { data: metricsOut(ticker) });
    route(new RegExp(`^/api/companies/${ticker}/valuation-performance$`), { data: valuationOut(ticker, ticker === "MSFT" ? null : 34.8) });
  }
}

function renderQm(uid: string) {
  return renderWindow(QMWindow, { fn: "QM", uid, link: "amber", global: true, issuer: useTerminalStore.getState().groups.amber });
}

const rowOf = (ticker: string) => screen.getByRole("button", { name: `Load ${ticker} into the Amber group` }).closest("tr")!;

beforeEach(() => {
  resetRoutes();
  localStorage.clear();
  useAlertStore.getState().hydrate();
  useAppStore.setState({ watchlist: [...WATCH] });
});
afterEach(() => cleanup());

describe("QM", () => {
  it("loads the clicked issuer into the window's link group only", () => {
    const uid = marketQm();
    routes();
    renderQm(uid);
    fireEvent.click(screen.getByRole("button", { name: "Load NVDA into the Amber group" }));
    expect(useTerminalStore.getState().groups).toMatchObject({ amber: "NVDA", red: "AAPL" });
  });

  it("loads the issuer when the row itself is clicked", () => {
    const uid = marketQm();
    routes();
    renderQm(uid);
    fireEvent.click(within(rowOf("AAPL")).getAllByRole("cell")[1]);
    expect(useTerminalStore.getState().groups.amber).toBe("AAPL");
  });

  it("highlights the row that is the group's issuer", () => {
    const uid = marketQm();
    routes();
    renderQm(uid);
    expect(rowOf("MSFT")).toHaveClass("sel");
    expect(rowOf("AAPL")).not.toHaveClass("sel");
  });

  it("shows server revenue YoY and P/E, and a dash where the server has none", () => {
    const uid = marketQm();
    routes();
    renderQm(uid);
    expect(within(rowOf("AAPL")).getByText("+5.9%")).toBeInTheDocument();
    expect(within(rowOf("AAPL")).getByText("34.80x")).toBeInTheDocument();
    expect(within(rowOf("MSFT")).getByTitle("A required input is missing.")).toHaveTextContent("—");
  });

  it("prints each figure's source and as-of: quote time, prior close, schedule source, YoY periods and P/E inputs (A12)", () => {
    const uid = marketQm();
    routes();
    renderQm(uid);
    expect(screen.getByText("Quotes: Yahoo Finance delayed · checked Oct 15, 2026, 8:00 AM EDT")).toBeInTheDocument();
    const row = rowOf("AAPL");
    expect(within(row).getByText("observed Oct 15, 2026, 11:00 AM EDT")).toBeInTheDocument();
    expect(within(row).getByText("vs prior close $99.00, same quote")).toBeInTheDocument();
    expect(within(row).getByText("Schedule: Company announcement")).toBeInTheDocument();
    expect(within(row).getByText("Q3 FY2026 vs year-ago quarter")).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: /Open evidence DR in CF/ })).toBeInTheDocument();
    expect(within(row).getByText("quote Oct 14, 2026, 4:00 PM EDT · FA1 2024-09-29 to 2025-09-27")).toBeInTheDocument();
    expect(within(rowOf("NVDA")).getByText("8-K filed 2026-08-27")).toBeInTheDocument();
  });

  it("shows print dates from the calendar and the last indexed release", () => {
    const uid = marketQm();
    routes();
    renderQm(uid);
    expect(within(rowOf("AAPL")).getByText("2099-10-29")).toBeInTheDocument();
    expect(within(rowOf("MSFT")).getByText(/expected/)).toBeInTheDocument();
    expect(within(rowOf("NVDA")).getByText("Reported 2026-08-27")).toBeInTheDocument();
  });

  it("sorts by a column and reverses on a second click", () => {
    const uid = marketQm();
    routes();
    renderQm(uid);
    const order = () => screen.getAllByRole("button", { name: /^Load / }).map((button) => button.textContent);
    fireEvent.click(screen.getByRole("button", { name: "Last" }));
    expect(order()).toEqual(["AAPL", "MSFT", "NVDA"]);
    fireEvent.click(screen.getByRole("button", { name: "Last ▲" }));
    expect(order()).toEqual(["NVDA", "MSFT", "AAPL"]);
  });

  it("shows the issuer's browser-local alert rules", () => {
    const uid = marketQm();
    routes();
    expect(useAlertStore.getState().add(["AAPL"], "filing", "", false)).toBeNull();
    renderQm(uid);
    expect(within(rowOf("AAPL")).getByText("1 on")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Manage alerts in the classic workspace" })).toHaveAttribute("href", "/");
  });

  it("says EPS surprise is not available", () => {
    const uid = marketQm();
    routes();
    renderQm(uid);
    expect(screen.getByText(/EPS surprise is not available/)).toBeInTheDocument();
  });

  it("falls back to the four link-group issuers when the watchlist is empty", () => {
    useAppStore.setState({ watchlist: [] });
    const uid = marketQm();
    routes(["AAPL", "MSFT", "NVDA", "AMZN"]);
    renderQm(uid);
    expect(screen.getByText("Watchlist is empty · showing the four link-group issuers")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /^Load / })).toHaveLength(4);
  });

  it("shows loading and error states for the quotes", () => {
    const uid = marketQm();
    loadingEverywhere();
    renderQm(uid);
    expect(screen.getByText("Loading watchlist quotes…")).toBeInTheDocument();
    cleanup();
    resetRoutes();
    routes();
    route(/^\/api\/watchlist\?/, { isError: true });
    renderQm(uid);
    expect(errorBox()).toHaveTextContent("watchlist quotes could not be loaded.");
    expect(within(rowOf("AAPL")).getByText("unavailable")).toBeInTheDocument();
  });
});
