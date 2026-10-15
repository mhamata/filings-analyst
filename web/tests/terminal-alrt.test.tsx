// ALRT · Alerts window (phase 8 D8.5): registered as a global, single
// function; shows the server inbox and rules when a research account is
// linked; says the browser rules keep running without one.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/api/queries", () => ({ useRuntime: () => ({ data: { mode: "demo", is_synthetic: true }, isError: false, isLoading: false }) }));

import { shownRecorder } from "../src/features/alerts/server";
import { useAlertStore } from "../src/features/alerts/store";
import { FUNCTIONS, resolveFunction } from "../src/terminal/catalog";
import { WINDOW_COMPONENTS } from "../src/terminal/registry";
import type { WindowState } from "../src/terminal/layout";
import { ALRTWindow } from "../src/terminal/windows/ALRT";
import { WindowScope } from "../src/terminal/WindowScope";

let linked = true;
let calls: { url: string; method: string }[] = [];
const EVENT = {
  event_id: "aaaaaaaa-0000-4000-8000-000000000001", rule_id: "11111111-1111-4111-8111-111111111111", kind: "filing", ticker: "MSFT",
  title: "MSFT 10-Q", body: "MSFT filed a 10-Q.", accession: "0000950170-26-000001", form: "10-Q", items: [],
  accepted_at: "2026-10-15T20:30:00Z", discovered_at: "2026-10-15T20:31:00Z", created_at: "2026-10-15T20:31:30Z",
  shown_at: null, shown_channel: null, read_at: "2026-10-15T20:40:00Z", source_url: null,
  explanation: { rule: { label: "MSFT new 10-Q or 10-K" }, matched: { form: "10-Q", forms_watched: ["10-Q", "10-K"] }, checked: "The filing's form", checked_at: "2026-10-15T20:31:30Z" },
};

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

beforeEach(() => {
  linked = true;
  calls = [];
  shownRecorder.reset();
  localStorage.clear();
  useAlertStore.getState().hydrate();
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method ?? "GET" });
    if (url === "/api/work/owner") return json(200, { enabled: true, durable: false, linked, record_count: 0, stored_chars: 0 });
    if (url.startsWith("/api/alerts/inbox")) return json(200, { events: [EVENT], next_cursor: null, durable: false });
    if (url.endsWith("/shown")) return json(200, { ...EVENT, shown_at: "2026-10-15T20:41:00Z", shown_channel: "web" });
    if (url === "/api/alerts/rules") return json(200, { rules: [], durable: false });
    if (url === "/api/alerts/watchlists") return json(200, { watchlists: [], durable: false });
    return json(404, { error: { code: "not_found", message: "missing" } });
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function renderAlrt() {
  function Host() {
    const [st, setState] = useState<WindowState>({});
    return (
      <WindowScope value={{ uid: "w-alrt", fn: "ALRT", issuer: "AAPL", global: true, link: "red", pin: null, st, setSt: (patch) => setState((previous) => ({ ...previous, ...patch })) }}>
        <div className="term"><ALRTWindow /></div>
      </WindowScope>
    );
  }
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Host /></QueryClientProvider>);
}

describe("ALRT", () => {
  it("is a registered global, single function with its aliases", () => {
    expect(resolveFunction("ALRT")).toBe("ALRT");
    expect(resolveFunction("ALERTS")).toBe("ALRT");
    expect(FUNCTIONS.ALRT).toMatchObject({ global: true, single: true, title: "Alerts" });
    expect(WINDOW_COMPONENTS.ALRT).toBe(ALRTWindow);
  });

  it("shows the server inbox, rules and watchlists for a linked research account", async () => {
    renderAlrt();
    const inbox = await screen.findByRole("region", { name: "Alert inbox" });
    expect(await within(inbox).findByRole("article", { name: "MSFT 10-Q" })).toHaveTextContent("MSFT new 10-Q or 10-K");
    expect(screen.getByRole("region", { name: "Server alert rules" })).toBeInTheDocument();
    expect(screen.getByRole("form", { name: "New server alert rule" })).toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "Server watchlists" })).toBeInTheDocument();
    await waitFor(() => expect(calls.filter((call) => call.url.endsWith("/shown"))).toHaveLength(1));
  });

  it("filters to unread alerts on request", async () => {
    renderAlrt();
    const inbox = await screen.findByRole("region", { name: "Alert inbox" });
    await within(inbox).findByRole("article", { name: "MSFT 10-Q" });
    fireEvent.click(screen.getByRole("checkbox", { name: "Unread alerts only" }));
    await waitFor(() => expect(within(inbox).queryByRole("article")).not.toBeInTheDocument());
  });

  it("keeps browser rules in charge without a research account", async () => {
    linked = false;
    useAlertStore.getState().add(["AAPL"], "filing", "", true);
    renderAlrt();
    expect(await screen.findByText(/not linked to a research account/)).toBeInTheDocument();
    expect(screen.getByText(/1 browser rule keep running in the classic workspace/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Alert inbox" })).not.toBeInTheDocument();
    expect(calls.some((call) => call.url.startsWith("/api/alerts/"))).toBe(false);
  });
});
