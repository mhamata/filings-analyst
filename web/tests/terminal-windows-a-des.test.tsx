// DES · Company snapshot on real endpoint shapes: identity and coverage, the
// delayed quote with its observation time, 52-week range, next print, server
// market cap and TTM multiples with dated inputs, NTM "not available", filed
// headline tiles, a directory symbol outside the corpus (A3), and the hot row.
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useDocumentStore } from "../src/features/documents/state";
import { DESWindow } from "../src/terminal/windows/DES";
import { useTerminalStore } from "../src/terminal/store";
import { effectiveIssuer } from "../src/terminal/layout";
import { ACCESSION, company, desRoutes, fail, installApi, overview, PENDING, renderWindow, runtime, storeWindow } from "./terminal-windows-a-fixtures";

beforeEach(() => { localStorage.clear(); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("DES window", () => {
  it("shows identity, the delayed quote with its time, the 52-week range and the next print", async () => {
    installApi(desRoutes("AAPL"));
    renderWindow(<DESWindow />, { issuer: "AAPL" });
    expect(await screen.findByText("Apple Inc.")).toBeInTheDocument();
    expect(screen.getByText(/Filing text indexed · 42 filings · 2021-10-29 to 2026-08-01/)).toBeInTheDocument();
    expect(await screen.findByText("231.50", { exact: false })).toBeInTheDocument();
    expect(screen.getByText("delayed quote")).toBeInTheDocument();
    expect(screen.getByText(/observed Oct 14, 2026/)).toBeInTheDocument();
    expect(await screen.findByRole("group", { name: /52-week range 164.08 to 260.1 USD/ })).toBeInTheDocument();
    const print = await screen.findByText(/Next print · FY2026 Q4/);
    expect(print.closest(".wa-card")).toHaveTextContent("Confirmed");
    expect(print.closest(".wa-card")).toHaveTextContent("Schedule: Company investor relations");
  });

  it("shows the server's market cap and TTM multiples with dated inputs, and NTM as not available", async () => {
    installApi(desRoutes("AAPL"));
    renderWindow(<DESWindow />, { issuer: "AAPL" });
    expect(await screen.findByText("35.18×", { exact: false })).toBeInTheDocument();
    expect(screen.getByText("$3,450B", { exact: false })).toBeInTheDocument();
    expect(screen.getByText(/unavailable · A required input is missing\./)).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "inputs" })[0]);
    expect(screen.getByText(/Filed annual diluted EPS: 6.58 USD · 2024-09-29 to 2025-09-27 · filed · evidence F7/)).toBeInTheDocument();
    expect(screen.getAllByText(/not available \(consensus estimates pending provider access\)/)).toHaveLength(2);
    expect(screen.getByText(/EV-bridge definition pending approval/)).toBeInTheDocument();
  });

  it("draws filed headline tiles with server-series sparklines and their filing badge", async () => {
    installApi(desRoutes("AAPL"));
    renderWindow(<DESWindow />, { issuer: "AAPL" });
    expect(await screen.findByText("Revenue · FY2026 Q3")).toBeInTheDocument();
    expect(screen.getByText("$94.04B")).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByRole("img", { name: /series from SEC XBRL, Q1 to Q3/ })).toHaveLength(4));
    expect(screen.getByText("10-Q · 2026-08-01")).toBeInTheDocument();
  });

  it("shows loading states while the sources answer", () => {
    installApi({ "/api/runtime": runtime, "/api/companies/AAPL": PENDING, "/api/market/AAPL/quote": PENDING, "/api/market/AAPL/stats": PENDING, "/api/calendar": PENDING });
    renderWindow(<DESWindow />, { issuer: "AAPL" });
    return waitFor(() => {
      expect(screen.getByText("Loading AAPL identity…")).toBeInTheDocument();
      expect(screen.getByText("Loading delayed quote…")).toBeInTheDocument();
      expect(screen.getByText("Loading calendar dates…")).toBeInTheDocument();
    });
  });

  it("shows errors with a retry and keeps other sources honest", async () => {
    installApi({ "/api/runtime": runtime, "/api/companies/AAPL": fail(503, "The company index is down."), "/api/market/AAPL/quote": fail(502, "Quote provider failed."),
      "/api/market/AAPL/stats": fail(502, "Stats provider failed."), "/api/calendar": fail(500, "Calendar failed.") });
    renderWindow(<DESWindow />, { issuer: "AAPL" });
    const alert = await screen.findByText("AAPL identity could not load.");
    expect(alert.closest("[role=status]")).toHaveTextContent("The company index is down.");
    expect(await screen.findByText(/Delayed quote/)).toBeInTheDocument();
    expect(screen.getByText(/unavailable \(Quote provider failed\.\)/)).toBeInTheDocument();
    expect(await screen.findByText("Calendar dates could not load.")).toBeInTheDocument();
    expect(screen.getByText(/52-week range/)).toHaveTextContent("52-week range");
    expect(screen.getAllByRole("button", { name: "Retry" }).length).toBeGreaterThan(0);
  });

  it("shows empty states when no print is scheduled and no metrics are filed", async () => {
    installApi({ ...desRoutes("AAPL"), "/api/calendar": { earnings: [], economic: [], source: "Official schedules", availability: "healthy", is_synthetic: false, message: "", as_of: "2026-10-15", timezone: "America/New_York" },
      "/api/companies/AAPL/overview": overview("AAPL", { revenue_b: null, net_income_b: null, eps: null, gross_margin: null, metric_unavailable_reasons: { revenue: "No filed revenue fact." } }) });
    renderWindow(<DESWindow />, { issuer: "AAPL" });
    expect(await screen.findByText("No scheduled or recent print for AAPL in the calendar sources.")).toBeInTheDocument();
    expect(await screen.findByText("No filed headline metrics for AAPL.")).toBeInTheDocument();
  });

  it("shows a directory symbol outside the corpus with its coverage state and ingest note (A3)", async () => {
    installApi({ ...desRoutes("XEL"), "/api/companies/XEL": company("XEL", { ingested: false, indexed: false, coverage: null, can_ingest: false, ingest_unavailable_reason: "Filing-text indexing is operator-only on this deployment." }),
      "/api/companies/XEL/overview": overview("XEL", { revenue_b: null, net_income_b: null, eps: null, gross_margin: null }) });
    renderWindow(<DESWindow />, { issuer: "XEL" });
    expect(await screen.findByText("XEL is not in the indexed corpus.")).toBeInTheDocument();
    const note = screen.getByRole("note");
    expect(note).toHaveTextContent("Filing passages, citations and the reader need ingestion first.");
    expect(note).toHaveTextContent("Filing-text indexing is operator-only on this deployment.");
    expect(screen.getByText("Filing text not indexed in the corpus")).toBeInTheDocument();
    expect(await screen.findByText("No filed headline metrics for XEL.")).toBeInTheDocument();
    expect(screen.queryByText("Apple Inc.")).not.toBeInTheDocument();
  });

  it("opens linked windows from the hot row in the same link group", async () => {
    installApi(desRoutes("AAPL"));
    const scope = storeWindow("DES", "company");
    renderWindow(<DESWindow />, scope);
    const hot = await screen.findByRole("group", { name: "Open linked windows" });
    expect(within(hot).getAllByRole("button").map((button) => button.textContent)).toEqual(
      ["PROFBusiness", "VALValuation", "KPIMetrics", "OWNHolders", "GChart", "FAFinancials", "ERNEarnings", "CFFilings"]);
    fireEvent.click(within(hot).getByRole("button", { name: "Open CF Filings for AAPL" }));
    const state = useTerminalStore.getState();
    const cf = state.pages.company.wins.find((win) => win.fn === "CF");
    expect(cf).toMatchObject({ link: scope.link, pin: null });
    expect(effectiveIssuer(cf!, state.groups)).toBe("AAPL");
    expect(state.pages.company.focus).toBe(cf!.uid);
  });

  it("prints every TTM multiple's input sources and dates, and the market cap's source, without hover (A12)", async () => {
    installApi(desRoutes("AAPL"));
    renderWindow(<DESWindow />, { issuer: "AAPL" });
    const pe = (await screen.findByText("35.18×", { exact: false })).closest("dd")!;
    expect(within(pe).getByText("quote Oct 14, 2026, 4:00 PM EDT · F7 2024-09-29 to 2025-09-27")).not.toHaveAttribute("title");
    expect(screen.getByText("Market data provider · quote Oct 14, 2026, 4:00 PM EDT")).toBeInTheDocument();
  });

  it("gives each headline tile its filing, accession and compared periods, reachable by keyboard (A12)", async () => {
    const current = { value: 94.04e9, unit: "USD", period_start: "2026-03-29", period_end: "2026-06-27", source: null };
    const prior = { value: 85.78e9, unit: "USD", period_start: "2025-03-30", period_end: "2025-06-28", source: null };
    useDocumentStore.setState({ target: null });
    installApi({ ...desRoutes("AAPL"), "/api/companies/AAPL/overview": overview("AAPL", {
      metric_comparisons: { revenue: { current, prior, change_kind: "increase", change_ratio: 0.096, reason: null } },
      metric_provenance: { revenue: { source: "SEC XBRL", form: "10-Q", filed_date: "2026-08-01", accession: ACCESSION, period_end: "2026-06-27" } } }) });
    storeWindow("DES", "company");
    renderWindow(<DESWindow />, { issuer: "AAPL" });
    const source = await screen.findByRole("button", { name: `Open Revenue source in CF: 10-Q, accession ${ACCESSION}, filed 2026-08-01, 2026-03-29 to 2026-06-27` });
    expect(source).toHaveTextContent("10-Q · 2026-08-01");
    expect(source.closest(".wa-tile")).toHaveTextContent("2026-03-29 to 2026-06-27 · y/y vs 2025-03-30 to 2025-06-28");
    fireEvent.click(source);
    expect(useDocumentStore.getState().target).toMatchObject({ ticker: "AAPL", accession: ACCESSION });
  });
});
