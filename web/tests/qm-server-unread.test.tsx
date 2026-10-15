// QM's Alerts column adds the research account inbox's unread count per
// ticker, labelled apart from the browser-local rules, and reads it from the
// inbox's own query so an open inbox and QM share one poll.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/features/documents/queries", async () => ({ useWorkspaceQuery: (await import("./terminal-windows-b.harness")).resolve }));
vi.mock("../src/api/queries", () => ({ useRuntime: () => ({ data: { mode: "live", is_synthetic: false }, isError: false, isLoading: false }) }));

import type { AlertEvent } from "../src/api/alerts";
import { ServerInbox } from "../src/features/alerts/ServerAlerts";
import { useAlertStore } from "../src/features/alerts/store";
import { useAppStore } from "../src/state/store";
import { defaultPrefs } from "../src/terminal/layout";
import { useTerminalStore } from "../src/terminal/store";
import type { WindowState } from "../src/terminal/layout";
import { WindowScope } from "../src/terminal/WindowScope";
import { QMWindow } from "../src/terminal/windows/QM";
import { resetRoutes, route, watchlistOut } from "./terminal-windows-b.harness";

const WATCH = ["AAPL", "MSFT", "NVDA"];
let owner = { enabled: true, durable: false, linked: true, created_at: "2026-10-15T12:00:00Z", record_count: 0, stored_chars: 0 };
let events: AlertEvent[] = [];
let inboxRequests: string[] = [];

function event(id: string, ticker: string, read: boolean): AlertEvent {
  return { event_id: id, rule_id: "11111111-1111-4111-8111-111111111111", kind: "filing", ticker, title: `${ticker} 10-Q`, body: `${ticker} filed a 10-Q.`,
    accession: "0000320193-26-000101", form: "10-Q", items: [], accepted_at: "2026-10-15T20:30:00Z", discovered_at: "2026-10-15T20:31:00Z",
    created_at: "2026-10-15T20:31:30Z", shown_at: "2026-10-15T20:32:00Z", shown_channel: "web", read_at: read ? "2026-10-15T20:33:00Z" : null,
    source_url: "https://www.sec.gov/Archives/edgar/data/320193/000032019326000101/0000320193-26-000101-index.htm", explanation: {} };
}

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });

beforeEach(() => {
  resetRoutes();
  localStorage.clear();
  useAlertStore.getState().hydrate();
  useAppStore.setState({ watchlist: [...WATCH] });
  useTerminalStore.setState({ ...defaultPrefs(), page: "market", undo: [], history: [], toasts: [], helpOpen: false, flash: null });
  route(/^\/api\/watchlist\?/, { data: watchlistOut(WATCH) });
  owner = { ...owner, enabled: true, linked: true };
  events = [event("aaaaaaaa-0000-4000-8000-000000000001", "AAPL", false), event("aaaaaaaa-0000-4000-8000-000000000002", "AAPL", false),
    event("aaaaaaaa-0000-4000-8000-000000000003", "MSFT", true)];
  inboxRequests = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/work/owner") return json(owner);
    if (url.startsWith("/api/alerts/inbox")) {
      inboxRequests.push(url);
      const unseen = new URL(url, "http://local").searchParams.get("status") === "unseen";
      return json({ events: unseen ? events.filter((entry) => !entry.shown_at) : events, next_cursor: null, durable: false });
    }
    if (init?.method === "POST") return json(events[0]);
    return new Response("{}", { status: 404 });
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function show(withInbox = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const uid = useTerminalStore.getState().pages.market.wins.find((win) => win.fn === "QM")!.uid;
  function Host() {
    const [st, setState] = useState<WindowState>({});
    return <WindowScope value={{ uid, fn: "QM", issuer: "AAPL", global: true, link: "amber", pin: null, st, setSt: (patch) => setState((previous) => ({ ...previous, ...patch })) }}>
      <div className="term"><QMWindow /></div>{withInbox && <ServerInbox />}</WindowScope>;
  }
  return render(<QueryClientProvider client={client}><Host /></QueryClientProvider>);
}

const rowOf = (ticker: string) => screen.getByRole("button", { name: `Load ${ticker} into the Amber group` }).closest("tr")!;

describe("QM's research account alert count", () => {
  it("shows the account inbox's unread events for the ticker", async () => {
    show();
    expect(await within(rowOf("AAPL")).findByText(/Account:/)).toHaveTextContent("Account: 2 unread");
  });

  it("leaves a ticker whose account events are all read without an account count", async () => {
    show();
    await within(rowOf("AAPL")).findByText(/Account:/);
    expect(within(rowOf("MSFT")).queryByText(/Account:/)).toBeNull();
  });

  it("labels browser rules and the account inbox apart in one cell", async () => {
    expect(useAlertStore.getState().add(["AAPL"], "filing", "", false)).toBeNull();
    show();
    await within(rowOf("AAPL")).findByText(/Account:/);
    expect(within(rowOf("AAPL")).getAllByRole("cell").at(-1)).toHaveTextContent(/^1 on · Account: 2 unread$/);
  });

  it("does not read the inbox when no owner is linked", async () => {
    owner = { ...owner, linked: false };
    show();
    await waitFor(() => expect(vi.mocked(fetch).mock.calls.some(([url]) => url === "/api/work/owner")).toBe(true));
    expect(inboxRequests).toEqual([]);
  });

  it("shares one inbox poll with an open inbox", async () => {
    show(true);
    await within(rowOf("AAPL")).findByText(/Account:/);
    await screen.findByRole("region", { name: "Alert inbox" });
    // One poll is one unseen read plus one read of the newest events.
    expect(inboxRequests).toHaveLength(2);
  });
});
