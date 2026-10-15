// N · News & filings feed for the window's issuer: registered filings that
// open in CF, company news with its source tier, 8-K events, analyst actions
// not offered, and loading, error, empty and unavailable states.
import { cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useDocumentStore } from "../src/features/documents/state";
import { ANALYST_NOTE, NWindow } from "../src/terminal/windows/N";
import { useTerminalStore } from "../src/terminal/store";
import { ACCESSION, activityOut, fail, feedOut, installApi, OBSERVED, PENDING, renderWindow, runtime, storeWindow } from "./terminal-windows-a-fixtures";

beforeEach(() => { localStorage.clear(); useDocumentStore.setState({ target: null }); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const news = [{ id: "n1", ticker: "AAPL", title: "Apple schedules its fourth-quarter call", publisher: "Apple Newsroom", published_at: OBSERVED, url: "https://www.apple.com/newsroom/q4",
  source_tier: "official", category: "company", classification_note: "Issuer newsroom", related_tickers: [] }];
const events = [{ id: "e1", accession: ACCESSION, filing_date: "2026-10-01", form: "8-K", title: "Current report", items: [{ code: "2.02", label: "Results of operations" }], source_url: null, can_read: true }];

describe("N window", () => {
  it("lists the issuer's registered filings and opens an indexed one in CF", async () => {
    const api = installApi({ "/api/runtime": runtime, "/api/watchlist/feed": feedOut("AAPL") });
    storeWindow("N", "live");
    renderWindow(<NWindow />, { fn: "N" });
    expect(await screen.findByText("Quarterly report")).toBeInTheDocument();
    expect(api.calls).toContain("/api/watchlist/feed?tickers=AAPL");
    expect(screen.getByText("Indexed 2 hours after acceptance")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open AAPL 10-Q filed 2026-08-01 in CF" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: ACCESSION, form: "10-Q" });
    expect(useTerminalStore.getState().pages.live.wins.some((win) => win.fn === "CF")).toBe(true);
  });

  it("marks a filing that is not indexed instead of offering to read it", async () => {
    installApi({ "/api/runtime": runtime, "/api/watchlist/feed": feedOut("AAPL", false) });
    renderWindow(<NWindow />, { fn: "N" });
    expect(await screen.findByText("not indexed")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /in CF/ })).not.toBeInTheDocument();
  });

  it("shows company news with its source tier and 8-K events", async () => {
    installApi({ "/api/runtime": runtime, "/api/companies/AAPL/activity/news": activityOut("AAPL", "news", news), "/api/companies/AAPL/activity/events": activityOut("AAPL", "events", events) });
    renderWindow(<NWindow />, { fn: "N", st: { k: "news" } });
    expect(await screen.findByText("Apple schedules its fourth-quarter call")).toBeInTheDocument();
    expect(screen.getByText("Official")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Source ↗" })).toHaveAttribute("href", "https://www.apple.com/newsroom/q4");
    cleanup();
    renderWindow(<NWindow />, { fn: "N", st: { k: "events" } });
    expect(await screen.findByText("Current report · 2.02 Results of operations")).toBeInTheDocument();
    expect(screen.getByText(/8 filings read/)).toBeInTheDocument();
  });

  it("does not offer analyst actions and says why", () => {
    installApi({ "/api/runtime": runtime, "/api/watchlist/feed": PENDING });
    renderWindow(<NWindow />, { fn: "N" });
    expect(screen.getByText(/Analyst actions are not offered/)).toHaveTextContent(ANALYST_NOTE);
    expect(screen.queryByRole("button", { name: /Analyst/ })).not.toBeInTheDocument();
  });

  it("shows loading, error, empty and unavailable states", async () => {
    installApi({ "/api/runtime": runtime, "/api/watchlist/feed": PENDING });
    renderWindow(<NWindow />, { fn: "N" });
    expect(await screen.findByText("Loading AAPL filings…")).toBeInTheDocument();
    cleanup();

    installApi({ "/api/runtime": runtime, "/api/companies/AAPL/activity/news": fail(502, "News source failed.") });
    renderWindow(<NWindow />, { fn: "N", st: { k: "news" } });
    expect(await screen.findByText("AAPL company news could not load.")).toBeInTheDocument();
    cleanup();

    installApi({ "/api/runtime": runtime, "/api/companies/AAPL/activity/news": activityOut("AAPL", "news", []) });
    renderWindow(<NWindow />, { fn: "N", st: { k: "news" } });
    expect(await screen.findByText("No company news for AAPL from the connected sources.")).toBeInTheDocument();
    cleanup();

    installApi({ "/api/runtime": runtime, "/api/watchlist/feed": { ...feedOut("AAPL"), availability: "unavailable", filings: [], message: "SEC EDGAR is temporarily unavailable." } });
    renderWindow(<NWindow />, { fn: "N" });
    expect(await screen.findByText("The filing feed is unavailable.")).toBeInTheDocument();
    expect(screen.getByText("SEC EDGAR is temporarily unavailable.")).toBeInTheDocument();
  });
});
