// The thesis_check_changed rule offers the owner's saved thesis checklists
// (GET /api/work/records?kind=thesis_version) instead of a typed id, and keeps
// typed entry as a fallback. The same form serves ALRT and the classic pane.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { RuleCreateForm } from "../src/features/alerts/ServerAlerts";
import { buildRuleDraft, emptyRuleForm, thesisChecklistChoices } from "../src/features/alerts/server";
import type { RecordMeta } from "../src/api/work";

function version(id: string, subject: string, createdAt: string, patch: Partial<RecordMeta> = {}): RecordMeta {
  return { record_id: id, kind: "thesis_version", subject, lineage_id: `thesis-${subject}`, parent_ids: [], schema_version: 1,
    client_created_at: createdAt, created_at: createdAt, sha256: "0".repeat(64), chars: 200, is_head: true, withdrawn: false, ...patch };
}

let records: RecordMeta[] = [];
let listStatus = 200;
let posts: unknown[] = [];

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
function wrap(children: ReactNode) {
  return <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  records = [version("thesis-2", "MSFT", "2026-10-15T14:00:00+00:00"), version("thesis-1", "MSFT", "2026-10-14T09:30:00+00:00"),
    version("thesis-3", "AAPL", "2026-10-13T08:00:00+00:00")];
  listStatus = 200;
  posts = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url.startsWith("/api/work/records")) {
      if (listStatus !== 200) return json(listStatus, { error: { code: "store_unavailable", message: "The research account is not available." } });
      return json(200, { records, next_cursor: null });
    }
    if (url === "/api/alerts/rules" && init?.method === "POST") {
      const body = JSON.parse(init.body as string);
      posts.push(body);
      return json(201, { rule_id: "11111111-1111-4111-8111-111111111111", cik: 789019, status: "active", effective_from: "2026-10-15T15:00:00Z",
        created_at: "2026-10-15T15:00:00Z", updated_at: "2026-10-15T15:00:00Z", version: 1, ...body });
    }
    if (url === "/api/alerts/rules") return json(200, { rules: [], durable: false });
    return json(404, { error: { code: "not_found", message: "missing" } });
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function thesisForm() {
  render(wrap(<RuleCreateForm defaultTicker="" />));
  const form = screen.getByRole("form", { name: "New server alert rule" });
  fireEvent.change(within(form).getByLabelText("Rule"), { target: { value: "thesis_check_changed" } });
  return form;
}

describe("thesis checklist choices", () => {
  it("lists one choice per checklist lineage, newest first, with its version count", () => {
    expect(thesisChecklistChoices(records).map((choice) => [choice.lineageId, choice.subject, choice.versions]))
      .toEqual([["thesis-MSFT", "MSFT", 2], ["thesis-AAPL", "AAPL", 1]]);
  });

  it("leaves withdrawn checklist versions out", () => {
    expect(thesisChecklistChoices([version("thesis-9", "NVDA", "2026-10-15T00:00:00+00:00", { withdrawn: true })])).toEqual([]);
  });
});

describe("the thesis rule's checklist picker", () => {
  it("shows each saved checklist's subject and saved date", async () => {
    const form = thesisForm();
    const picker = within(form).getByLabelText("Saved thesis checklist");
    await waitFor(() => expect(within(picker).getAllByRole("option").map((option) => option.textContent)).toEqual([
      "Choose a saved checklist", "MSFT · saved 2026-10-15 14:00:00 UTC · 2 versions", "AAPL · saved 2026-10-13 08:00:00 UTC"]));
  });

  it("reads only thesis_version records", async () => {
    thesisForm();
    await waitFor(() => expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).startsWith("/api/work/records?kind=thesis_version"))).toBe(true));
  });

  it("saves a rule for the picked checklist's lineage and ticker", async () => {
    const form = thesisForm();
    const picker = within(form).getByLabelText("Saved thesis checklist");
    await within(picker).findByRole("option", { name: /^AAPL/ });
    fireEvent.change(picker, { target: { value: "thesis-AAPL" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save server rule" }));
    await within(form).findByRole("status");
    expect(posts).toEqual([{ ticker: "AAPL", kind: "thesis_check_changed", params: { thesis_lineage_id: "thesis-AAPL" } }]);
  });

  it("keeps typed entry when the checklists cannot be listed", async () => {
    listStatus = 503;
    const form = thesisForm();
    await within(form).findByText(/Saved checklists could not be listed/);
    fireEvent.change(within(form).getByLabelText("Ticker"), { target: { value: "MSFT" } });
    fireEvent.change(within(form).getByLabelText("Or enter the lineage id by hand"), { target: { value: "thesis-MSFT" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save server rule" }));
    await waitFor(() => expect(posts).toEqual([{ ticker: "MSFT", kind: "thesis_check_changed", params: { thesis_lineage_id: "thesis-MSFT" } }]));
  });
});

describe("thesis lineage validation", () => {
  it("accepts the lineage ids the NOTE window saves checklists under", () => {
    expect(buildRuleDraft({ ...emptyRuleForm("MSFT"), kind: "thesis_check_changed", thesisLineageId: "thesis-MSFT" }))
      .toEqual({ draft: { ticker: "MSFT", kind: "thesis_check_changed", params: { thesis_lineage_id: "thesis-MSFT" } } });
  });
});
