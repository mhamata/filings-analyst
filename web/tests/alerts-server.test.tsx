// Phase 8 D8.5 web: the server inbox records "shown" only for rows rendered on
// a visible page and only the first time; rule forms send the server's params;
// a stale watchlist edit (409) shows a reload prompt; moving browser rules into
// the research account leaves the browser rules untouched.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AlertEvent, ServerRule } from "../src/api/alerts";
import type { AlertRule } from "../src/features/alerts/models";
import { MoveLocalRules, RuleCreateForm, ServerInbox, ServerWatchlists } from "../src/features/alerts/ServerAlerts";
import { buildRuleDraft, createShownRecorder, emptyRuleForm, planMove, pollInbox, shownRecorder } from "../src/features/alerts/server";
import { useAlertStore } from "../src/features/alerts/store";

const OWNER = { enabled: true, durable: false, linked: true, created_at: "2026-10-15T12:00:00Z", record_count: 0, stored_chars: 0 };
const RULE_ID = "11111111-1111-4111-8111-111111111111";

function event(id: string, patch: Partial<AlertEvent> = {}): AlertEvent {
  return {
    event_id: id, rule_id: RULE_ID, kind: "8k_items", ticker: "AAPL", title: `AAPL 8-K: Item 2.02 Results (${id.slice(0, 4)})`,
    body: "AAPL filed an 8-K with Item 2.02.", accession: "0000320193-26-000101", form: "8-K", items: ["2.02", "9.01"],
    accepted_at: "2026-10-15T20:30:00Z", discovered_at: "2026-10-15T20:31:00Z", created_at: "2026-10-15T20:31:30Z",
    shown_at: null, shown_channel: null, read_at: null,
    source_url: "https://www.sec.gov/Archives/edgar/data/320193/000032019326000101/0000320193-26-000101-index.htm",
    explanation: {
      rule: { rule_id: RULE_ID, kind: "8k_items", ticker: "AAPL", label: "AAPL 8-K items 2.02", params: { items: ["2.02"] } },
      filing: { accession: "0000320193-26-000101", form: "8-K", items: ["2.02", "9.01"], accepted_at: "2026-10-15T20:30:00Z" },
      matched: { items_matched: ["2.02"], items_watched: ["2.02"] },
      checked: "The filing's 8-K items against the rule's items", checked_at: "2026-10-15T20:31:30Z",
    },
    ...patch,
  };
}

function rule(patch: Partial<ServerRule> = {}): ServerRule {
  return { rule_id: RULE_ID, ticker: "AAPL", cik: 320193, kind: "filing", params: { forms: ["8-K", "10-Q", "10-K"], include_amendments: true },
    status: "active", effective_from: "2026-10-15T12:00:00Z", created_at: "2026-10-15T12:00:00Z", updated_at: "2026-10-15T12:00:00Z", version: 1, ...patch };
}

let events: AlertEvent[] = [];
let watchlists: { watchlist_id: string; name: string; tickers: string[]; version: number; created_at: string; updated_at: string }[] = [];
let serverRules: ServerRule[] = [];
let putStatus = 200;
let calls: { url: string; method: string; body: unknown }[] = [];
let visibility: DocumentVisibilityState = "visible";

const json = (status: number, body?: unknown) => new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function wrap(children: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  events = [event("aaaaaaaa-0000-4000-8000-000000000001"), event("bbbbbbbb-0000-4000-8000-000000000002")];
  watchlists = [{ watchlist_id: "22222222-2222-4222-8222-222222222222", name: "Megacaps", tickers: ["AAPL", "MSFT"], version: 3, created_at: "2026-10-15T12:00:00Z", updated_at: "2026-10-15T12:00:00Z" }];
  serverRules = [];
  putStatus = 200;
  calls = [];
  visibility = "visible";
  shownRecorder.reset();
  localStorage.clear();
  useAlertStore.getState().hydrate();
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => visibility });
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(init.body as string) : undefined;
    calls.push({ url, method, body });
    if (url === "/api/work/owner") return json(200, OWNER);
    if (url.startsWith("/api/alerts/inbox")) {
      // Newest first; unseen pages follow a numeric cursor like the server's.
      const query = new URL(url, "http://local").searchParams;
      const limit = Number(query.get("limit"));
      const start = Number(query.get("cursor") ?? 0);
      const pool = query.get("status") === "unseen" ? events.filter((entry) => !entry.shown_at) : events;
      const page = pool.slice(start, start + limit);
      return json(200, { events: page, next_cursor: start + limit < pool.length ? String(start + limit) : null, durable: false });
    }
    const shown = url.match(/^\/api\/alerts\/events\/([^/]+)\/shown$/);
    if (shown) {
      const index = events.findIndex((entry) => entry.event_id === shown[1]);
      const found = events[index];
      events[index] = { ...found, shown_at: found.shown_at ?? "2026-10-15T20:32:00Z", shown_channel: found.shown_channel ?? "web" };
      return json(200, events[index]);
    }
    const read = url.match(/^\/api\/alerts\/events\/([^/]+)\/read$/);
    if (read) return json(200, { ...events.find((entry) => entry.event_id === read[1])!, read_at: "2026-10-15T20:33:00Z" });
    if (url === "/api/alerts/rules" && method === "GET") return json(200, { rules: serverRules, durable: false });
    if (url === "/api/alerts/rules" && method === "POST") {
      const created = rule({ ...body, rule_id: crypto.randomUUID() });
      serverRules = [created, ...serverRules];
      return json(201, created);
    }
    if (url === "/api/alerts/watchlists") return json(200, { watchlists, durable: false });
    if (url.startsWith("/api/alerts/watchlists/") && method === "PUT") {
      if (putStatus === 409) return json(409, { error: { code: "version_conflict", message: "The watchlist changed." } });
      return json(200, { ...watchlists[0], ...body, version: (body.version ?? 0) + 1 });
    }
    return json(404, { error: { code: "not_found", message: "missing" } });
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const shownPosts = () => calls.filter((call) => call.method === "POST" && call.url.endsWith("/shown"));

describe("shown recording", () => {
  it("posts shown with the web channel for each unseen event rendered on a visible page", async () => {
    render(wrap(<ServerInbox />));
    await screen.findByRole("region", { name: "Alert inbox" });
    await waitFor(() => expect(shownPosts()).toHaveLength(2));
    expect(shownPosts().every((call) => (call.body as { channel: string }).channel === "web")).toBe(true);
  });

  it("records each event once, however often its row renders again", async () => {
    const view = render(wrap(<ServerInbox />));
    await waitFor(() => expect(shownPosts()).toHaveLength(2));
    view.rerender(wrap(<ServerInbox />));
    await screen.findByRole("region", { name: "Alert inbox" });
    await act(async () => { document.dispatchEvent(new Event("visibilitychange")); });
    expect(shownPosts()).toHaveLength(2);
  });

  it("does not record anything while the tab is hidden", async () => {
    visibility = "hidden";
    render(wrap(<ServerInbox />));
    await screen.findAllByRole("article");
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 20)); });
    expect(shownPosts()).toHaveLength(0);
  });

  it("records rows rendered while hidden once the tab becomes visible", async () => {
    visibility = "hidden";
    render(wrap(<ServerInbox />));
    await screen.findAllByRole("article");
    visibility = "visible";
    await act(async () => { document.dispatchEvent(new Event("visibilitychange")); });
    await waitFor(() => expect(shownPosts()).toHaveLength(2));
  });

  it("does not post for events the server already marked shown", async () => {
    events = [event("cccccccc-0000-4000-8000-000000000003", { shown_at: "2026-10-15T20:31:40Z", shown_channel: "os" })];
    render(wrap(<ServerInbox />));
    await screen.findAllByRole("article");
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 20)); });
    expect(shownPosts()).toHaveLength(0);
  });

  it("lets a failed post be retried on a later render", async () => {
    const post = vi.fn().mockRejectedValueOnce(new Error("offline")).mockResolvedValue(event("x"));
    const recorder = createShownRecorder(post, () => "visible");
    const rows = [event("dddddddd-0000-4000-8000-000000000004")];
    recorder.offer(rows);
    await act(async () => { await Promise.resolve(); });
    expect(recorder.offer(rows)).toEqual(["dddddddd-0000-4000-8000-000000000004"]);
    expect(post).toHaveBeenCalledTimes(2);
  });
});

const burst = (count: number) => Array.from({ length: count }, (_, index) =>
  event(`${String(index).padStart(8, "0")}-0000-4000-8000-${String(index).padStart(12, "0")}`, { title: `Burst alert ${index}` }));

describe("bursts between polls", () => {
  it("renders all 120 unseen events of a burst and posts shown for each exactly once", async () => {
    events = burst(120);
    render(wrap(<ServerInbox />));
    const inbox = await screen.findByRole("region", { name: "Alert inbox" });
    await waitFor(() => expect(within(inbox).getAllByRole("article")).toHaveLength(120));
    await waitFor(() => expect(shownPosts()).toHaveLength(120));
    expect(new Set(shownPosts().map((call) => call.url)).size).toBe(120);
    expect(calls.filter((call) => call.url.includes("status=unseen")).length).toBe(1);
    expect(screen.queryByText(/more new alerts? not loaded/)).not.toBeInTheDocument();
  });

  it("reads the unseen cursor to the end before the newest page, and merges unseen first", async () => {
    events = [event("aaaaaaaa-0000-4000-8000-0000000000aa", { shown_at: "2026-10-15T20:00:00Z", title: "Already shown" }), ...burst(450)];
    const result = await pollInbox(undefined, undefined, 1_000);
    expect(result.events).toHaveLength(451);
    expect(result.events.at(-1)?.title).toBe("Already shown");
    expect(calls.filter((call) => call.url.includes("status=unseen")).map((call) => new URL(call.url, "http://local").searchParams.get("cursor")))
      .toEqual([null, "200", "400"]);
    expect(result.unseen_not_loaded).toBe(0);
  });

  it("stops at the cap and says how many new alerts were not loaded", async () => {
    events = burst(250);
    render(wrap(<ServerInbox unseenCap={100} />));
    const inbox = await screen.findByRole("region", { name: "Alert inbox" });
    expect(await within(inbox).findByText(/100\+ more new alerts not loaded/)).toHaveTextContent("reads up to 100 new alerts; the rest load on the next refresh");
    // 100 unseen under the cap; the newest page of all events is already among them.
    expect(within(inbox).getAllByRole("article")).toHaveLength(100);
  });
});

describe("inbox rows", () => {
  it("show the rule, ticker, form, items, SEC accepted, discovered and created times, the explanation and the filing link", async () => {
    render(wrap(<ServerInbox />));
    const row = (await screen.findAllByRole("article"))[0];
    const text = row.textContent ?? "";
    for (const expected of ["AAPL 8-K items 2.02", "AAPL", "8-K", "2.02 Results of Operations and Financial Condition", "2026-10-15 20:30:00 UTC",
      "2026-10-15 20:31:00 UTC", "2026-10-15 20:31:30 UTC", "The filing's 8-K items against the rule's items"]) expect(text).toContain(expected);
    expect(within(row).getByRole("link", { name: /Open the 8-K on SEC.gov/ })).toHaveAttribute("href", events[0].source_url);
  });

  it("marks one event read through the server", async () => {
    render(wrap(<ServerInbox />));
    const row = (await screen.findAllByRole("article"))[0];
    fireEvent.click(within(row).getByRole("button", { name: /^Mark read:/ }));
    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.url.endsWith("/read"))).toBe(true));
    await waitFor(() => expect(within(row).queryByRole("button", { name: /^Mark read:/ })).not.toBeInTheDocument());
    expect(row.textContent).toContain("2026-10-15 20:33:00 UTC");
  });
});

describe("rule forms", () => {
  it("builds an 8-K items rule from the picked items", () => {
    expect(buildRuleDraft({ ...emptyRuleForm("aapl"), kind: "8k_items", items: ["5.02", "2.02"] }))
      .toEqual({ draft: { ticker: "AAPL", kind: "8k_items", params: { items: ["2.02", "5.02"] } } });
  });

  it("builds a filing rule with the chosen forms and the amendment choice", () => {
    expect(buildRuleDraft({ ...emptyRuleForm("MSFT"), kind: "filing", forms: ["8-K"], includeAmendments: false }))
      .toEqual({ draft: { ticker: "MSFT", kind: "filing", params: { forms: ["8-K"], include_amendments: false } } });
  });

  it("sends no params for guidance disclosure and the default concept set for revisions", () => {
    expect(buildRuleDraft({ ...emptyRuleForm("NVDA"), kind: "guidance_disclosure" })).toEqual({ draft: { ticker: "NVDA", kind: "guidance_disclosure", params: {} } });
    expect(buildRuleDraft({ ...emptyRuleForm("NVDA"), kind: "figure_revised" })).toEqual({ draft: { ticker: "NVDA", kind: "figure_revised", params: {} } });
  });

  it("names concepts for a revision rule and refuses more than 40", () => {
    expect(buildRuleDraft({ ...emptyRuleForm("GE"), kind: "figure_revised", concepts: "Revenues, NetIncomeLoss Revenues" }))
      .toEqual({ draft: { ticker: "GE", kind: "figure_revised", params: { concepts: ["Revenues", "NetIncomeLoss"] } } });
    const many = Array.from({ length: 41 }, (_, index) => `Concept${index}`).join(",");
    expect(buildRuleDraft({ ...emptyRuleForm("GE"), kind: "figure_revised", concepts: many })).toHaveProperty("error");
  });

  it("requires a thesis lineage id for a thesis rule", () => {
    expect(buildRuleDraft({ ...emptyRuleForm("AAPL"), kind: "thesis_check_changed", thesisLineageId: "not-a-uuid" })).toHaveProperty("error");
    expect(buildRuleDraft({ ...emptyRuleForm("AAPL"), kind: "thesis_check_changed", thesisLineageId: RULE_ID }))
      .toEqual({ draft: { ticker: "AAPL", kind: "thesis_check_changed", params: { thesis_lineage_id: RULE_ID } } });
  });

  it("refuses an empty item set and a malformed ticker", () => {
    expect(buildRuleDraft({ ...emptyRuleForm("AAPL"), kind: "8k_items", items: [] })).toEqual({ error: "Choose at least one 8-K item." });
    expect(buildRuleDraft({ ...emptyRuleForm("A B"), kind: "8k_items" })).toEqual({ error: "Enter one ticker, for example AAPL." });
  });

  it("posts the picked 8-K items from the form with the CSRF header", async () => {
    render(wrap(<RuleCreateForm defaultTicker="AAPL" />));
    const form = screen.getByRole("form", { name: "New server alert rule" });
    fireEvent.change(within(form).getByLabelText("Rule"), { target: { value: "8k_items" } });
    fireEvent.click(within(form).getByRole("checkbox", { name: /5\.02 Departure or Appointment/ }));
    fireEvent.click(within(form).getByRole("button", { name: "Save server rule" }));
    expect(await within(form).findByRole("status")).toHaveTextContent("Rule saved for AAPL");
    const post = calls.find((call) => call.method === "POST" && call.url === "/api/alerts/rules")!;
    expect(post.body).toEqual({ ticker: "AAPL", kind: "8k_items", params: { items: ["2.02", "5.02"] } });
    const init = vi.mocked(fetch).mock.calls.find(([url, options]) => url === "/api/alerts/rules" && options?.method === "POST")![1]!;
    expect((init.headers as Record<string, string>)["X-Requested-With"]).toBe("filings-analyst");
  });

  it("shows the problem instead of posting an invalid form", async () => {
    render(wrap(<RuleCreateForm defaultTicker="AAPL" />));
    const form = screen.getByRole("form", { name: "New server alert rule" });
    fireEvent.click(within(form).getByRole("checkbox", { name: /2\.02 Results of Operations/ }));
    fireEvent.click(within(form).getByRole("button", { name: "Save server rule" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent("Choose at least one 8-K item.");
    expect(calls.some((call) => call.method === "POST")).toBe(false);
  });
});

describe("watchlist version conflicts", () => {
  it("shows a reload prompt on 409 and reloads the latest version into the editor", async () => {
    putStatus = 409;
    render(wrap(<ServerWatchlists />));
    fireEvent.click(await screen.findByRole("button", { name: "Edit watchlist Megacaps" }));
    const editor = screen.getByRole("form", { name: "Edit watchlist Megacaps" });
    fireEvent.change(within(editor).getByLabelText(/^Tickers/), { target: { value: "AAPL, MSFT, NVDA" } });
    watchlists = [{ ...watchlists[0], tickers: ["AAPL", "MSFT", "AMZN"], version: 4 }];
    fireEvent.click(within(editor).getByRole("button", { name: "Save watchlist" }));
    const prompt = await within(editor).findByRole("alert");
    expect(prompt).toHaveTextContent("changed elsewhere");
    expect(within(editor).getByRole("button", { name: "Save watchlist" })).toBeDisabled();
    fireEvent.click(within(prompt).getByRole("button", { name: "Reload watchlist" }));
    await waitFor(() => expect(within(editor).getByLabelText(/^Tickers/)).toHaveValue("AAPL, MSFT, AMZN"));
    expect(within(editor).getByRole("status")).toHaveTextContent("Reloaded version 4. Your unsaved edit was: Megacaps · AAPL, MSFT, NVDA");
    const put = calls.filter((call) => call.method === "PUT");
    expect(put).toHaveLength(1);
    expect(put[0].body).toEqual({ name: "Megacaps", tickers: ["AAPL", "MSFT", "NVDA"], version: 3 });
  });
});

function localRule(patch: Partial<AlertRule>): AlertRule {
  return { id: `live:${patch.ticker}:${patch.kind}:`, generation: "g", ticker: "AAPL", kind: "filing", keyword: "", synthetic: false, enabled: true,
    createdAt: "2026-10-15T00:00:00Z", checkedAt: null, baseline: false, seen: [], notices: [], note: "", error: null, ...patch };
}

describe("moving browser rules into the research account", () => {
  it("plans a server filing rule only for active filing rules of the current data mode", () => {
    const plan = planMove([
      localRule({ ticker: "AAPL", kind: "filing" }),
      localRule({ ticker: "MSFT", kind: "keyword", keyword: "export" }),
      localRule({ ticker: "NVDA", kind: "filing", enabled: false }),
      localRule({ ticker: "AMZN", kind: "filing", synthetic: true }),
      localRule({ ticker: "GE", kind: "filing" }),
    ], [rule({ ticker: "GE" })], false);
    expect(plan.create.map((entry) => entry.draft)).toEqual([{ ticker: "AAPL", kind: "filing", params: { forms: ["8-K", "10-Q", "10-K"], include_amendments: true } }]);
    expect(plan.existing.map((entry) => entry.ticker)).toEqual(["GE"]);
    expect(plan.unsupported.map((entry) => entry.local.ticker)).toEqual(["MSFT", "NVDA"]);
  });

  it("creates the server rules and leaves the browser rules untouched", async () => {
    useAlertStore.getState().add(["AAPL"], "filing", "", false);
    useAlertStore.getState().add(["MSFT"], "keyword", "export controls", false);
    const before = JSON.stringify(useAlertStore.getState().rules);
    render(wrap(<MoveLocalRules synthetic={false} />));
    fireEvent.click(await screen.findByRole("button", { name: "Move my rules to my research account" }));
    const report = await screen.findByRole("status");
    await waitFor(() => expect(report).toHaveTextContent("1 rule created in your research account (AAPL)."));
    expect(report).toHaveTextContent("MSFT: Newly observed keyword matches has no server rule");
    expect(report).toHaveTextContent("Your browser rules are unchanged.");
    expect(calls.filter((call) => call.method === "POST" && call.url === "/api/alerts/rules")).toHaveLength(1);
    expect(JSON.stringify(useAlertStore.getState().rules)).toBe(before);
  });
});
