// S3.3 windows: each one renders its data, an explicit empty state, a visible
// loading state, an accessible error and its "not available" reasons, and
// never shows another issuer's data. Queries are stubbed by API path.
import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/features/documents/queries", async () => ({ useWorkspaceQuery: (await import("./terminal-windows-b.harness")).resolve }));
vi.mock("../src/api/queries", () => ({ useRuntime: () => ({ data: { mode: "live", is_synthetic: false }, isError: false, isLoading: false }) }));

import { useDocumentStore } from "../src/features/documents/state";
import { useAppStore } from "../src/state/store";
import { defaultPrefs } from "../src/terminal/layout";
import { useTerminalStore } from "../src/terminal/store";
import { EEWindow } from "../src/terminal/windows/EE";
import { ERNWindow } from "../src/terminal/windows/ERN";
import { GUIDWindow } from "../src/terminal/windows/GUID";
import { KPIWindow } from "../src/terminal/windows/KPI";
import { OWNWindow } from "../src/terminal/windows/OWN";
import { PROFWindow } from "../src/terminal/windows/PROF";
import { TRWindow } from "../src/terminal/windows/TR";
import { VALWindow } from "../src/terminal/windows/VAL";
import {
  RELEASE_8K, TEN_K, barsOut, businessDocument, calendarEvent, calendarOut, disclosures, insidersOut, loadingEverywhere, metricsOut, ownershipOut,
  renderWindow, reportedEvent, reportedOut, resetRoutes, riskChanges, route, searchHit, searchOut, statsOut, valuationOut, errorBox,
} from "./terminal-windows-b.harness";

const DOC = /^\/api\/documents\/AAPL\/latest\?/;
const DISCLOSURES = /^\/api\/companies\/AAPL\/disclosures$/;
const CHANGES = /^\/api\/companies\/AAPL\/changes$/;
const METRICS_Q = /^\/api\/companies\/AAPL\/metrics\?mode=quarterly/;
const METRICS_TTM = /^\/api\/companies\/AAPL\/metrics\?mode=ttm/;
const VALUATION = /^\/api\/companies\/AAPL\/valuation-performance$/;
const OWNERSHIP = /^\/api\/companies\/AAPL\/ownership$/;
const INSIDERS = /^\/api\/companies\/AAPL\/activity\/insiders$/;
const STATS = /^\/api\/market\/AAPL\/stats$/;
const REPORTED = /^\/api\/calendar\/earnings\/reported\?/;
const CALENDAR = /^\/api\/calendar\?/;
const SEARCH = /^\/api\/search\?/;
const BARS = /^\/api\/market\/AAPL\/bars\?/;

beforeEach(() => {
  resetRoutes();
  localStorage.clear();
  useTerminalStore.setState({ ...defaultPrefs(), undo: [], history: [], toasts: [], helpOpen: false, flash: null });
  useDocumentStore.setState({ target: null });
  useAppStore.setState({ watchlist: ["AAPL", "MSFT", "NVDA"] });
});
afterEach(() => cleanup());

function openedCF() {
  const state = useTerminalStore.getState();
  return state.pages[state.page].wins.find((win) => win.fn === "CF");
}

describe("PROF", () => {
  function profData() {
    route(DOC, { data: businessDocument });
    route(DISCLOSURES, { data: disclosures });
    route(CHANGES, { data: riskChanges });
  }

  it("shows the 10-K Item 1 description as printed with its filing date", () => {
    profData();
    renderWindow(PROFWindow, { fn: "PROF" });
    expect(screen.getByText(/designs, manufactures and markets smartphones/)).toBeInTheDocument();
    expect(screen.getByText("10-K filed 2025-10-31 · period 2025-09-27")).toBeInTheDocument();
  });

  it("requests the latest 10-K Item 1 for its own issuer only", async () => {
    profData();
    renderWindow(PROFWindow, { fn: "PROF" });
    const { requested } = await import("./terminal-windows-b.harness");
    expect(requested.some((path) => DOC.test(path) && path.includes("form=10-K") && path.includes("item=1"))).toBe(true);
    expect(requested.every((path) => !path.includes("MSFT"))).toBe(true);
  });

  it("labels risk-factor changes with their exact 10-K Item 1A scope", () => {
    profData();
    renderWindow(PROFWindow, { fn: "PROF" });
    expect(screen.getByText(/10-K Item 1A heading changes/)).toBeInTheDocument();
    expect(screen.getByText("10-K 2025-10-31 vs 10-K 2024-11-01")).toBeInTheDocument();
    expect(screen.queryByText("Global economic conditions")).not.toBeInTheDocument();
  });

  it("says the 10-Q risk-factor diff is not available yet", () => {
    profData();
    renderWindow(PROFWindow, { fn: "PROF" });
    expect(screen.getByText(/10-Q risk-factor changes: not available/)).toBeInTheDocument();
  });

  it("opens a changed heading in CF at its passage", () => {
    profData();
    renderWindow(PROFWindow, { fn: "PROF" });
    fireEvent.click(screen.getByRole("button", { name: "Tariffs and trade restrictions could reduce demand" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: TEN_K.accession, documentId: 21, chunkId: 801, item: "1A" });
    expect(openedCF()?.link).toBe("red");
  });

  it("shows segment tables exactly as printed", () => {
    profData();
    renderWindow(PROFWindow, { fn: "PROF" });
    expect(within(screen.getByRole("table", { name: "Net sales by reportable segment" })).getByText("$ 178,353")).toBeInTheDocument();
  });

  it("shows explicit empty states when no table or comparison exists", () => {
    route(DOC, { data: { ...businessDocument, blocks: [] } });
    route(DISCLOSURES, { data: { ...disclosures, tables: [] } });
    route(CHANGES, { data: { ...riskChanges, comparison_available: false, rows: [], counts: null, message: "Only one indexed 10-K." } });
    renderWindow(PROFWindow, { fn: "PROF" });
    expect(screen.getByText(/Item 1 of this 10-K has no indexed paragraphs/)).toBeInTheDocument();
    expect(screen.getByText(/No segment table is extracted for AAPL/)).toBeInTheDocument();
    expect(screen.getByText("No comparison: Only one indexed 10-K.")).toBeInTheDocument();
  });

  it("shows loading states while its sources load", () => {
    loadingEverywhere();
    renderWindow(PROFWindow, { fn: "PROF" });
    expect(screen.getByText("Loading AAPL 10-K Item 1…")).toHaveAttribute("role", "status");
  });

  it("shows an accessible error with retry when a source fails", () => {
    profData();
    route(DOC, { isError: true });
    renderWindow(PROFWindow, { fn: "PROF" });
    expect(errorBox()).toHaveTextContent("AAPL 10-K Item 1 could not be loaded. The API is unavailable.");
    expect(within(errorBox()).getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("refuses a response that names another issuer", () => {
    profData();
    route(DOC, { data: { ...businessDocument, filing: { ...TEN_K, ticker: "MSFT" } } });
    renderWindow(PROFWindow, { fn: "PROF" });
    expect(errorBox()).toHaveTextContent("names another company than AAPL");
    expect(screen.queryByText(/markets smartphones/)).not.toBeInTheDocument();
  });
});

// Fixtures are plain JSON shapes; tests reshape them freely.
type Json = any;
const peerMember = (ticker: string, value: number, id: string) => ({ ticker, cik: 1, snapshot_at: "2026-10-15T12:00:00Z", value, period_end: "2026-06-30", evidence_id: id,
  bundle: { id: `bundle-${ticker}`, title: `${ticker} sources`, ticker, is_synthetic: false,
    citations: [{ n: id, form: "10-K", filed_date: "2026-07-30", accession: "0000950170-26-000001", ticker, chunk_id: 1 }] } });

describe("VAL", () => {
  function valData() {
    route(VALUATION, { data: valuationOut() });
    route(METRICS_TTM, { data: metricsOut("AAPL", "ttm", { peers: true }) });
  }

  it("shows each multiple as the server's value with its formula", () => {
    valData();
    renderWindow(VALWindow, { fn: "VAL" });
    const table = screen.getByRole("table", { name: "Valuation multiples" });
    expect(within(table).getByText("34.80x")).toBeInTheDocument();
    expect(screen.getByText("Observed share price ÷ directly filed matching annual diluted EPS")).toBeInTheDocument();
  });

  it("lists the selected multiple's inputs with their dates", () => {
    valData();
    renderWindow(VALWindow, { fn: "VAL" });
    const inputs = screen.getByRole("table", { name: "P/E inputs" });
    expect(within(inputs).getByText("2024-09-29 to 2025-09-27")).toBeInTheDocument();
    expect(within(inputs).getByText(/observed Oct 14, 2026/)).toBeInTheDocument();
  });

  it("switches the inputs when another multiple is chosen", () => {
    valData();
    renderWindow(VALWindow, { fn: "VAL" });
    fireEvent.click(screen.getByRole("button", { name: "FCF yield" }));
    expect(screen.getByRole("table", { name: "FCF yield inputs" })).toBeInTheDocument();
  });

  it("shows the EV bridge input by input without summing it", () => {
    valData();
    renderWindow(VALWindow, { fn: "VAL" });
    const bridge = screen.getByRole("table", { name: "Enterprise value bridge" });
    expect(within(bridge).getByText("+ Period-end total debt")).toBeInTheDocument();
    expect(within(bridge).getByText("− Period-end cash and securities")).toBeInTheDocument();
    expect(within(bridge).getByText(/Not published as a separate figure/)).toBeInTheDocument();
  });

  it("flags quote and balance-sheet dates more than 60 days apart from server dates", () => {
    valData();
    renderWindow(VALWindow, { fn: "VAL" });
    expect(screen.getByText("Quote and balance sheet 109 days apart")).toHaveClass("flag");
  });

  it("says NTM multiples and multiple history are not available", () => {
    valData();
    renderWindow(VALWindow, { fn: "VAL" });
    expect(screen.getByText(/NTM multiples and 5-year multiple history: not available/)).toBeInTheDocument();
  });

  it("shows filed-metric peer medians where the server has them", () => {
    valData();
    renderWindow(VALWindow, { fn: "VAL" });
    const peers = screen.getByRole("table", { name: "Peer medians" });
    expect(within(peers).getByText("21.0%")).toBeInTheDocument();
  });

  it("shows a multiple's unavailability reason instead of a value", () => {
    route(VALUATION, { data: valuationOut("AAPL", null) });
    route(METRICS_TTM, { data: metricsOut("AAPL", "ttm") });
    renderWindow(VALWindow, { fn: "VAL" });
    expect(screen.getByText(/Unavailable: A required input is missing/)).toBeInTheDocument();
  });

  it("shows an empty state when no figures are returned", () => {
    route(VALUATION, { data: { ...valuationOut(), valuations: [] } });
    route(METRICS_TTM, { data: metricsOut("AAPL", "ttm") });
    renderWindow(VALWindow, { fn: "VAL" });
    expect(screen.getByText(/No valuation figures were returned for AAPL/)).toBeInTheDocument();
  });

  it("prints the input sources and dates under every multiple, selected or not (A12)", () => {
    valData();
    renderWindow(VALWindow, { fn: "VAL" });
    const table = screen.getByRole("table", { name: "Valuation multiples" });
    const evRow = within(table).getByRole("button", { name: "EV / EBITDA" }).closest("tr")!;
    expect(within(evRow).getByText("quote Oct 14, 2026, 4:00 PM EDT · FD1 as of 2026-06-27 · FC1 as of 2026-06-27 · DEB 2025-06-29 to 2026-06-27")).toBeInTheDocument();
  });

  it("shows each peer median's convention, peer period and members with their evidence (A12)", () => {
    const metrics: Json = metricsOut("AAPL", "ttm", { peers: true });
    metrics.peer_reference_period_end = "2026-06-27";
    metrics.rows.find((row: Json) => row.key === "fcf_margin").median.members = [peerMember("MSFT", 0.25, "M1"), peerMember("NVDA", 0.17, "N1")];
    route(VALUATION, { data: valuationOut() });
    route(METRICS_TTM, { data: metrics });
    renderWindow(VALWindow, { fn: "VAL" });
    const peers = screen.getByRole("table", { name: "Peer medians" });
    expect(within(peers).getAllByText("watchlist median · peer periods to 2026-06-27").length).toBeGreaterThan(0);
    fireEvent.click(within(peers).getByRole("button", { name: "2 peers in the FCF margin median: show each peer's value, period and evidence" }));
    expect(within(peers).getByText("MSFT").closest("li")).toHaveTextContent("MSFT 25.0% · period end 2026-06-30");
    expect(within(peers).getByRole("button", { name: /Open evidence M1 in CF \(10-K · filed 2026-07-30\)/ })).toBeInTheDocument();
  });

  it("labels the EV bridge inputs by what they are, not their order, and drops the signs for an unknown set", () => {
    const reordered: Json = valuationOut();
    const ev = reordered.valuations.find((figure: Json) => figure.key === "ev_ebitda");
    ev.inputs = [ev.inputs[3], ev.inputs[2], ev.inputs[1], ev.inputs[0]];
    route(VALUATION, { data: reordered });
    route(METRICS_TTM, { data: metricsOut("AAPL", "ttm") });
    renderWindow(VALWindow, { fn: "VAL" });
    const bridge = screen.getByRole("table", { name: "Enterprise value bridge" });
    expect(within(bridge).getAllByRole("row").map((row) => row.firstElementChild?.textContent)).toEqual(
      ["Input", " Provider market capitalization", "+ Period-end total debt", "− Period-end cash and securities", "= Enterprise value", "÷ TTM EBITDA", "= EV / EBITDA"]);
    cleanup();
    resetRoutes();
    ev.inputs = [...ev.inputs, { label: "Minority interest", value: 1e9, unit: "USD", source_kind: "filed", evidence_id: "FM1", period_end: "2026-06-27" }];
    route(VALUATION, { data: reordered });
    route(METRICS_TTM, { data: metricsOut("AAPL", "ttm") });
    renderWindow(VALWindow, { fn: "VAL" });
    expect(screen.getByText("Enterprise value bridge · inputs as the server lists them")).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Enterprise value bridge" })).not.toBeInTheDocument();
  });

  it("shows loading and error states", () => {
    loadingEverywhere();
    renderWindow(VALWindow, { fn: "VAL" });
    expect(screen.getByText("Loading AAPL valuation…")).toBeInTheDocument();
    cleanup();
    resetRoutes();
    route(VALUATION, { isError: true });
    route(METRICS_TTM, { data: metricsOut("AAPL", "ttm") });
    renderWindow(VALWindow, { fn: "VAL" });
    expect(errorBox()).toHaveTextContent("AAPL valuation could not be loaded.");
  });
});

describe("KPI", () => {
  it("shows eight filed quarters with period dates and evidence", () => {
    route(METRICS_Q, { data: metricsOut() });
    route(DISCLOSURES, { data: disclosures });
    renderWindow(KPIWindow, { fn: "KPI" });
    const table = screen.getByRole("table", { name: "Quarterly metrics" });
    expect(within(table).getByText("Q3 FY2026")).toBeInTheDocument();
    expect(within(table).getByText("2026-06-27")).toBeInTheDocument();
    expect(within(table).getByText("$99.6B")).toBeInTheDocument();
  });

  it("shows the newest quarter first behind a sticky metric column (A12 check 2)", () => {
    route(METRICS_Q, { data: metricsOut() });
    route(DISCLOSURES, { data: disclosures });
    renderWindow(KPIWindow, { fn: "KPI" });
    const table = screen.getByRole("table", { name: "Quarterly metrics" });
    const headers = within(table).getAllByRole("columnheader").map((cell) => cell.textContent);
    expect(headers.slice(0, 4)).toEqual(["Metric", "Q3 FY20262026-06-27", "YoYlatest vs year-ago", "Q2 FY20262026-03-28"]);
    expect(headers.at(-1)).toBe("Q4 FY20242024-09-28");
    expect(table).toHaveClass("wb-sticky");
  });

  it("matches each value to its quarter by period, not by position in the row", () => {
    const metrics: Json = metricsOut();
    metrics.rows[0].history = metrics.rows[0].history.slice(1);
    route(METRICS_Q, { data: metrics });
    route(DISCLOSURES, { data: disclosures });
    renderWindow(KPIWindow, { fn: "KPI" });
    const table = screen.getByRole("table", { name: "Quarterly metrics" });
    const revenue = within(table).getByRole("button", { name: "Revenue" }).closest("tr")!;
    const cells = within(revenue).getAllByRole("cell");
    expect(cells[1]).toHaveTextContent("$99.6B");
    expect(cells.at(-1)).toHaveTextContent("—");
    expect(within(table).getByRole("button", { name: "Revenue, Q3 FY2026: $99.6B. 2026-03-29 to 2026-06-27, filed, evidence FR7" })).toBeInTheDocument();
  });

  it("shows each YoY with its compared quarters and evidence, and a focused value's evidence (A12)", () => {
    route(METRICS_Q, { data: metricsOut() });
    route(DISCLOSURES, { data: disclosures });
    renderWindow(KPIWindow, { fn: "KPI" });
    const table = screen.getByRole("table", { name: "Quarterly metrics" });
    const revenue = within(table).getByRole("button", { name: "Revenue" }).closest("tr")!;
    const yoy = within(revenue).getAllByRole("cell")[2];
    expect(yoy).toHaveTextContent("+5.9%");
    expect(within(yoy).getByText("Q3 FY2026 vs year-ago quarter")).toBeInTheDocument();
    const change = within(yoy).getByRole("button", { name: "Revenue, YoY: +5.9%. Q3 FY2026 vs year-ago quarter, growth, evidence DR" });
    fireEvent.focus(change);
    expect(screen.getByText("Q3 FY2026 vs year-ago quarter, growth, evidence DR").closest("p")).toContainElement(screen.getByRole("button", { name: /Open evidence DR in CF/ }));
    fireEvent.focus(within(table).getByRole("button", { name: /^Diluted EPS, Q3 FY2026: \$1\.62\./ }));
    expect(screen.getByText("2026-03-29 to 2026-06-27, filed, evidence FE7").closest("p")).toHaveTextContent("Diluted EPS");
  });

  it("charts the selected metric", () => {
    route(METRICS_Q, { data: metricsOut() });
    route(DISCLOSURES, { data: disclosures });
    renderWindow(KPIWindow, { fn: "KPI" });
    fireEvent.click(screen.getByRole("button", { name: "Diluted EPS" }));
    expect(screen.getByRole("img", { name: "Diluted EPS by quarter" })).toBeInTheDocument();
  });

  it("shows company KPI tables and narrative metrics as printed", () => {
    route(METRICS_Q, { data: metricsOut() });
    route(DISCLOSURES, { data: disclosures });
    renderWindow(KPIWindow, { fn: "KPI" });
    expect(screen.getByRole("table", { name: "Paid subscriptions" })).toBeInTheDocument();
    expect(screen.getByText("2.35 billion")).toBeInTheDocument();
  });

  it("shows no consensus column and says why", () => {
    route(METRICS_Q, { data: metricsOut() });
    route(DISCLOSURES, { data: disclosures });
    renderWindow(KPIWindow, { fn: "KPI" });
    expect(screen.queryByRole("columnheader", { name: /consensus/i })).not.toBeInTheDocument();
    expect(screen.getByText(/Consensus for KPIs: not available/)).toBeInTheDocument();
  });

  it("shows empty, loading and error states", () => {
    route(METRICS_Q, { data: { ...metricsOut(), rows: [] } });
    route(DISCLOSURES, { data: { ...disclosures, tables: [], narrative_metrics: [] } });
    renderWindow(KPIWindow, { fn: "KPI" });
    expect(screen.getByText(/No filed quarterly metrics for AAPL/)).toBeInTheDocument();
    expect(screen.getByText(/No company-specific operating-metric table/)).toBeInTheDocument();
    cleanup();
    resetRoutes();
    loadingEverywhere();
    renderWindow(KPIWindow, { fn: "KPI" });
    expect(screen.getByText("Loading AAPL quarterly metrics…")).toBeInTheDocument();
    cleanup();
    resetRoutes();
    route(METRICS_Q, { isError: true });
    route(DISCLOSURES, { data: disclosures });
    renderWindow(KPIWindow, { fn: "KPI" });
    expect(errorBox()).toHaveTextContent("AAPL quarterly metrics could not be loaded.");
  });
});

describe("OWN", () => {
  function ownData() {
    route(OWNERSHIP, { data: ownershipOut });
    route(INSIDERS, { data: insidersOut() });
    route(STATS, { data: statsOut });
  }

  it("shows holders as printed and opens the proxy in CF", () => {
    ownData();
    renderWindow(OWNWindow, { fn: "OWN" });
    const holders = screen.getByRole("table", { name: "Disclosed holders" });
    expect(within(holders).getByText("1,415,932,804")).toBeInTheDocument();
    fireEvent.click(within(holders).getByRole("button", { name: "DEF 14A 2026-01-10" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: "0001308179-26-000010" });
  });

  it("shows Form 4 insider rows and short interest only as the delayed stats row", () => {
    ownData();
    renderWindow(OWNWindow, { fn: "OWN" });
    expect(within(screen.getByRole("table", { name: "Form 4 transactions" })).getByText("Open market sale")).toBeInTheDocument();
    expect(screen.getByText("Short interest / float · as of 2026-09-30")).toBeInTheDocument();
    expect(screen.queryByText("Beta (5Y monthly)")).not.toBeInTheDocument();
  });

  it("names the short-interest provider and the figure's own date, or says it is not stated (A12)", () => {
    route(OWNERSHIP, { data: ownershipOut });
    route(INSIDERS, { data: insidersOut() });
    route(STATS, { data: { ...statsOut, rows: [...statsOut.rows, { label: "Shares short", value: "1,000,000" }] } });
    renderWindow(OWNWindow, { fn: "OWN" });
    const short = screen.getByRole("group", { name: "Short interest" });
    expect(within(short).getByRole("link", { name: "finance.yahoo.com ↗" })).toHaveAttribute("href", "https://finance.yahoo.com/quote/AAPL");
    expect(within(short).getByText("0.71%").closest("dd")).toHaveTextContent("0.71%finance.yahoo.com");
    expect(within(short).getByText("Shares short").closest("dt")).toHaveTextContent("Shares short · figure date not stated by the provider");
  });

  it("says 13F holders are not available", () => {
    ownData();
    renderWindow(OWNWindow, { fn: "OWN" });
    expect(screen.getByText(/13F institutional holders: not available/)).toBeInTheDocument();
  });

  it("shows empty states for no holders, no insiders and no short-interest row", () => {
    route(OWNERSHIP, { data: { ...ownershipOut, holders: [], metrics: [] } });
    route(INSIDERS, { data: insidersOut("AAPL", false) });
    route(STATS, { data: { ...statsOut, rows: [] } });
    renderWindow(OWNWindow, { fn: "OWN" });
    expect(screen.getByText(/No holder table is extracted/)).toBeInTheDocument();
    expect(screen.getByText(/No Form 4 transactions in the inspected filings for AAPL/)).toBeInTheDocument();
    expect(screen.getByText(/have no short-interest row/)).toBeInTheDocument();
  });

  it("shows loading and error states", () => {
    loadingEverywhere();
    renderWindow(OWNWindow, { fn: "OWN" });
    expect(screen.getByText("Loading AAPL ownership disclosures…")).toBeInTheDocument();
    cleanup();
    resetRoutes();
    route(OWNERSHIP, { data: ownershipOut });
    route(INSIDERS, { isError: true });
    route(STATS, { data: statsOut });
    renderWindow(OWNWindow, { fn: "OWN" });
    expect(errorBox()).toHaveTextContent("AAPL Form 4 transactions could not be loaded.");
  });
});

describe("ERN", () => {
  function ernData(extra: { release?: Record<string, unknown>; calendar?: ReturnType<typeof calendarEvent>[] } = {}) {
    route(REPORTED, { data: reportedOut(["AAPL"], [reportedEvent("AAPL", "2026-07-30", RELEASE_8K.accession, extra.release ?? {})]) });
    route(CALENDAR, { data: calendarOut(extra.calendar ?? [calendarEvent("AAPL", "2099-10-29")]) });
    route(METRICS_Q, { data: metricsOut() });
    route(BARS, { data: barsOut("AAPL", [["2026-07-29", 210], ["2026-07-30", 200], ["2026-07-31", 210]]) });
  }

  it("lists indexed releases with the fiscal period as printed and opens them in CF", () => {
    ernData();
    renderWindow(ERNWindow, { fn: "ERN" });
    const table = screen.getByRole("table", { name: "Earnings releases" });
    expect(within(table).getByText("third quarter fiscal 2026")).toBeInTheDocument();
    fireEvent.click(within(table).getByRole("button", { name: "8-K filed 2026-07-30" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: RELEASE_8K.accession, documentId: 501, chunkId: 9001 });
  });

  it("shows eight quarters of filed actuals with estimates and surprise not available", () => {
    ernData();
    renderWindow(ERNWindow, { fn: "ERN" });
    const actuals = screen.getByRole("table", { name: "Quarterly actuals" });
    expect(within(actuals).getAllByRole("row")).toHaveLength(9);
    expect(within(actuals).getByRole("button", { name: "Diluted EPS, Q3 FY2026: $1.62. Evidence FE7 · 10-Q · filed 2026-08-01. Opens the source in CF" })).toBeInTheDocument();
    expect(screen.getByText(/Estimates and surprise: not available/)).toBeInTheDocument();
  });

  it("does not compute a next-day move when no source states the release time", async () => {
    ernData();
    renderWindow(ERNWindow, { fn: "ERN" });
    expect(screen.getByText("n/a · release time not stated")).toBeInTheDocument();
    const { requested } = await import("./terminal-windows-b.harness");
    expect(requested.some((path) => BARS.test(path))).toBe(false);
  });

  it("shows the next-day move with both bar dates and closes when the session is stated", () => {
    ernData({ calendar: [calendarEvent("AAPL", "2026-07-30", { time: "After close" }), calendarEvent("AAPL", "2099-10-29")] });
    renderWindow(ERNWindow, { fn: "ERN" });
    expect(screen.getByText("+5.0%")).toBeInTheDocument();
    expect(screen.getByText("2026-07-30 $200.00 → 2026-07-31 $210.00")).toBeInTheDocument();
  });

  it("lists filed actuals newest first, matched by period, with the quarter count", () => {
    ernData();
    const metrics: Json = metricsOut();
    metrics.rows[0].history = metrics.rows[0].history.slice(1);
    route(METRICS_Q, { data: metrics });
    renderWindow(ERNWindow, { fn: "ERN" });
    const actuals = screen.getByRole("table", { name: "Quarterly actuals" });
    expect(within(actuals).getByText("Last 8 filed quarters, newest first")).toBeInTheDocument();
    const rows = within(actuals).getAllByRole("row");
    expect(rows[1]).toHaveTextContent("Q3 FY2026");
    expect(rows.at(-1)).toHaveTextContent("Q4 FY2024");
    expect(within(rows.at(-1)!).getAllByRole("cell")[1]).toHaveTextContent("—");
    expect(within(rows.at(-1)!).getAllByRole("cell")[2]).toHaveTextContent("$0.97");
  });

  it("shows the next scheduled print from the calendar", () => {
    ernData();
    renderWindow(ERNWindow, { fn: "ERN" });
    expect(screen.getByText(/Next print Oct 29, 2099 · After close/)).toBeInTheDocument();
  });

  it("shows empty, loading and error states", () => {
    route(REPORTED, { data: reportedOut(["AAPL"], []) });
    route(CALENDAR, { data: calendarOut([]) });
    route(METRICS_Q, { data: { ...metricsOut(), rows: [] } });
    renderWindow(ERNWindow, { fn: "ERN" });
    expect(screen.getByText(/No indexed earnings release for AAPL/)).toBeInTheDocument();
    expect(screen.getByText(/No filed quarterly revenue or EPS for AAPL/)).toBeInTheDocument();
    cleanup();
    resetRoutes();
    loadingEverywhere();
    renderWindow(ERNWindow, { fn: "ERN" });
    expect(screen.getByText("Loading AAPL earnings releases…")).toBeInTheDocument();
    cleanup();
    resetRoutes();
    route(REPORTED, { isError: true });
    route(CALENDAR, { data: calendarOut([]) });
    route(METRICS_Q, { data: metricsOut() });
    renderWindow(ERNWindow, { fn: "ERN" });
    expect(errorBox()).toHaveTextContent("AAPL earnings releases could not be loaded.");
  });
});

describe("GUID", () => {
  it("lists only 8-K Ex 99 passages, labelled as search results, opening CF", () => {
    route(SEARCH, { data: searchOut([searchHit("ex99", 41, "The company expects revenue guidance of growth"), searchHit("primary", 42, "Cover page guidance mention")]) });
    renderWindow(GUIDWindow, { fn: "GUID" });
    expect(screen.getByText(/Search results · “guidance” in AAPL 8-K earnings-release exhibits/)).toBeInTheDocument();
    expect(screen.getByText("The company expects revenue guidance of growth")).toBeInTheDocument();
    expect(screen.queryByText("Cover page guidance mention")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open passage in CF" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: "0000320193-26-000041", documentId: 641, item: "PR-1", chunkId: 41 });
    expect(openedCF()).toBeDefined();
  });

  it("requests the search limited to the issuer and 8-K filings", async () => {
    route(SEARCH, { data: searchOut([]) });
    renderWindow(GUIDWindow, { fn: "GUID" });
    const { requested } = await import("./terminal-windows-b.harness");
    const path = requested.find((entry) => SEARCH.test(entry))!;
    expect(new URLSearchParams(path.split("?")[1])).toEqual(new URLSearchParams({ q: "guidance", tickers: "AAPL", form: "8-K", offset: "0", limit: "50" }));
  });

  it("says structured guidance tracking is not available", () => {
    route(SEARCH, { data: searchOut([]) });
    renderWindow(GUIDWindow, { fn: "GUID" });
    expect(screen.getByText(/Structured guidance tracking: not available/)).toBeInTheDocument();
    expect(screen.getByText(/No 8-K earnings-release passage mentioning guidance was found for AAPL/)).toBeInTheDocument();
  });

  it("shows loading and error states", () => {
    loadingEverywhere();
    renderWindow(GUIDWindow, { fn: "GUID" });
    expect(screen.getByText("Loading AAPL guidance passages…")).toBeInTheDocument();
    cleanup();
    resetRoutes();
    route(SEARCH, { isError: true });
    renderWindow(GUIDWindow, { fn: "GUID" });
    expect(errorBox()).toHaveTextContent("AAPL guidance passages could not be loaded.");
  });

  it("drops search hits that name another issuer", () => {
    route(SEARCH, { data: searchOut([searchHit("ex99", 41, "Other company guidance", { ticker: "MSFT" })]) });
    renderWindow(GUIDWindow, { fn: "GUID" });
    expect(screen.queryByText("Other company guidance")).not.toBeInTheDocument();
    expect(errorBox()).toHaveTextContent("names another company than AAPL");
  });
});

describe("EE and TR (no-source windows)", () => {
  it("EE names the missing estimates provider and offers the filed alternatives", () => {
    renderWindow(EEWindow, { fn: "EE" });
    expect(screen.getByRole("note")).toHaveTextContent("Consensus estimates and revisions: not available.");
    expect(screen.getByRole("note")).toHaveTextContent("gate G3");
    fireEvent.click(screen.getByRole("button", { name: "Open GUID" }));
    const state = useTerminalStore.getState();
    expect(state.pages[state.page].wins.some((win) => win.fn === "GUID")).toBe(true);
  });

  it("TR says transcripts are outside the corpus and opens the latest release instead", () => {
    route(REPORTED, { data: reportedOut(["AAPL"], [reportedEvent("AAPL", "2026-07-30")]) });
    renderWindow(TRWindow, { fn: "TR" });
    expect(screen.getByRole("note")).toHaveTextContent("Call transcripts are outside the corpus by decision (DECISIONS §1)");
    fireEvent.click(screen.getByRole("button", { name: "Open the earnings release in CF" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: RELEASE_8K.accession, documentId: 501, chunkId: 9001 });
    expect(openedCF()).toBeDefined();
  });

  it("TR offers MD&A in CF and an empty state when no release is indexed", () => {
    route(REPORTED, { data: reportedOut(["AAPL"], []) });
    renderWindow(TRWindow, { fn: "TR" });
    expect(screen.getByText(/No indexed earnings release \(8-K Item 2.02 exhibit\) for AAPL/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open latest 10-Q MD&A in CF" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", form: "10-Q", item: "PI-2" });
  });

  it("TR shows loading and error states for the release lookup", () => {
    loadingEverywhere();
    renderWindow(TRWindow, { fn: "TR" });
    expect(screen.getByText("Loading AAPL earnings releases…")).toBeInTheDocument();
    cleanup();
    resetRoutes();
    route(REPORTED, { isError: true });
    renderWindow(TRWindow, { fn: "TR" });
    expect(errorBox()).toHaveTextContent("AAPL earnings releases could not be loaded.");
  });
});

describe("CF opening from a pinned window", () => {
  it("opens CF pinned to the window's issuer", () => {
    route(REPORTED, { data: reportedOut(["NVDA"], [reportedEvent("NVDA", "2026-08-27")]) });
    renderWindow(TRWindow, { fn: "TR", issuer: "NVDA", pin: "NVDA" });
    fireEvent.click(screen.getByRole("button", { name: "Open the earnings release in CF" }));
    expect(openedCF()?.pin).toBe("NVDA");
    expect(useDocumentStore.getState().target?.ticker).toBe("NVDA");
  });
});
