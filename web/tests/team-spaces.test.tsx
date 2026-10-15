// Phase 9 D9.10 web: the team spaces client maps the error envelope (with
// latest_seq) and sends invite codes only in POST bodies; sharing needs the
// D9.3 confirmation and sends the exact SHA-256; a stale decision re-reads the
// trail and names what changed; controls follow the server's capabilities; a
// 404 after revocation removes the space; account deletion lists affected
// spaces; space alerts carry the space name; TEAM is a registered window.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AlertEvent } from "../src/api/alerts";
import {
  decideItem, joinSpace, spaceFailure, SpaceApiError, spaceErrorText, isSpaceGone,
  type Space, type SpaceEvent, type SpaceItemWithBody, type SpaceMember, type SpaceSummary,
} from "../src/api/spaces";
import { AccountPanel } from "../src/features/account/AccountPanel";
import { useOwnerStore } from "../src/features/account/ownerStore";
import { ServerInbox } from "../src/features/alerts/ServerAlerts";
import { shownRecorder } from "../src/features/alerts/server";
import { deletionImpact } from "../src/features/spaces/DeletionWarnings";
import { seenSeq, shareableRecords } from "../src/features/spaces/hooks";
import { ItemView } from "../src/features/spaces/ItemView";
import { canDeleteSpace, SHARE_CONFIRMATION, SpaceView } from "../src/features/spaces/SpaceView";
import { TeamSpaces } from "../src/features/spaces/TeamSpaces";
import { FUNCTIONS, resolveFunction } from "../src/terminal/catalog";
import { WINDOW_COMPONENTS } from "../src/terminal/registry";

const SPACE_ID = "5a5a5a5a-0000-4000-8000-000000000001";
const ITEM_ID = "17e17e17-0000-4000-8000-000000000001";
const SHA = "ab".repeat(32);
const ANA = "a1a1a1a1-0000-4000-8000-000000000001";
const BEN = "b2b2b2b2-0000-4000-8000-000000000002";
const OWNER = { enabled: true, durable: false, linked: true, created_at: "2026-10-15T12:00:00Z", record_count: 2, stored_chars: 100 };

const member = (member_id: string, display_name: string, role: SpaceMember["role"], patch: Partial<SpaceMember> = {}): SpaceMember => ({
  member_id, short_id: member_id.slice(0, 6), display_name, deleted: false, name_verified: false, role, status: "active",
  joined_at: "2026-10-15T12:00:00Z", ended_at: null, ...patch,
});
const ref = (m: SpaceMember) => ({ member_id: m.member_id, short_id: m.short_id, display_name: m.display_name, deleted: false, name_verified: false });

function space(me: SpaceMember, capabilities: Space["capabilities"], members: SpaceMember[] = [member(ANA, "Ana", "admin"), member(BEN, "Ben", "reviewer")]): Space {
  return { space_id: SPACE_ID, name: "Coverage team", created_at: "2026-10-15T12:00:00Z", me, capabilities, has_admin: true, names_verified: false, members };
}

function item(patch: Partial<SpaceItemWithBody> = {}): SpaceItemWithBody {
  return {
    item_id: ITEM_ID, kind: "investigation_version", subject: "MSFT", lineage_id: "inv-1", source_record_id: "ver-1", schema_version: 3,
    client_created_at: "2026-10-15T11:00:00Z", source_created_at: "2026-10-15T11:00:00Z", created_at: "2026-10-15T12:05:00Z",
    sha256: SHA, chars: 120, shared_by: ref(member(ANA, "Ana", "admin")), supersedes_item_id: null, superseded_by: null, retracted: false,
    review: { status: "in_review", approved_version_is_older: false },
    body: JSON.stringify({ id: "ver-1", investigationId: "inv-1", ticker: "MSFT", generation: 1, createdAt: "2026-10-15T11:00:00Z",
      content: { title: "Azure margin", question: "Does Azure growth hold?", workingView: "Yes, with margin pressure.", assumptions: "", openQuestions: "", reviewTriggers: "", attachments: [] } }),
    ...patch,
  };
}

function event(seq: number, kind: SpaceEvent["kind"], actor: SpaceMember, text: string | null = null): SpaceEvent {
  return { event_id: `e-${seq}`, seq, at: "2026-10-15T12:10:00Z", kind, actor: ref(actor), item_id: ITEM_ID, item_sha256: SHA, text, data: {} };
}

const json = (status: number, body?: unknown) => new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const gone = () => json(404, { detail: { error: { code: "space_not_found", message: "Space not found." } } });

let calls: { url: string; method: string; body: unknown; headers: Record<string, string> }[] = [];
let routes: (url: string, method: string, body: unknown) => Response | undefined;

beforeEach(() => {
  calls = [];
  routes = () => undefined;
  shownRecorder.reset();
  useOwnerStore.setState({ status: null, unavailable: false });
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(init.body as string) : undefined;
    calls.push({ url, method, body, headers: (init?.headers ?? {}) as Record<string, string> });
    const answer = routes(url, method, body);
    if (answer) return answer;
    if (url === "/api/work/owner") return json(200, OWNER);
    return json(404, { error: { code: "not_found", message: "missing" } });
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function wrap(children: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

describe("team spaces client", () => {
  it("maps the nested error envelope to an ApiError with its code and latest_seq", async () => {
    const error = await spaceFailure(json(409, { detail: { error: { code: "stale_review", message: "Newer entries exist.", latest_seq: 9 } } }));
    expect(error).toBeInstanceOf(SpaceApiError);
    expect([error.status, error.code, error.latestSeq]).toEqual([409, "stale_review", 9]);
  });

  it("maps a top-level envelope and keeps the status text for a non-JSON failure", async () => {
    expect((await spaceFailure(json(403, { error: { code: "role_forbidden", message: "No." } }))).code).toBe("role_forbidden");
    expect((await spaceFailure(new Response("oops", { status: 500, statusText: "Server Error" }))).message).toBe("Server Error");
  });

  it("reads a revoked member's 404 as a space that is gone, in plain words", async () => {
    const error = await spaceFailure(gone());
    expect(isSpaceGone(error)).toBe(true);
    expect(spaceErrorText(error)).toBe("You no longer have access to this space, or it was deleted.");
  });

  it("sends the invite code only in the POST body, with the CSRF header", async () => {
    const code = "fai1_" + "a".repeat(52);
    routes = (url) => (url === "/api/work/spaces/join" ? json(200, space(member(BEN, "Ben", "reviewer"), ["read", "export", "contribute", "review"])) : undefined);
    await joinSpace(code, "Ben");
    const call = calls.find((entry) => entry.url === "/api/work/spaces/join")!;
    expect(call.body).toEqual({ code, display_name: "Ben" });
    expect(call.headers["X-Requested-With"]).toBe("filings-analyst");
    expect(calls.some((entry) => entry.url.includes(code))).toBe(false);
  });

  it("sends a decision with the item SHA-256 and the seen seq", async () => {
    routes = (url) => (url.endsWith("/decisions") ? json(201, event(5, "approved", member(BEN, "Ben", "reviewer"))) : undefined);
    await decideItem(SPACE_ID, ITEM_ID, { decision: "approved", expected_sha256: SHA, seen_seq: 4 });
    expect(calls.at(-1)!.body).toEqual({ decision: "approved", expected_sha256: SHA, seen_seq: 4, text: null });
  });

  it("counts as seen only what was loaded when the trail has more pages", () => {
    const events = [event(2, "item_shared", member(ANA, "Ana", "admin")), event(3, "comment", member(ANA, "Ana", "admin"))];
    expect(seenSeq({ events, latestSeq: 12, more: false, nextAfterSeq: null })).toBe(12);
    expect(seenSeq({ events, latestSeq: 12, more: true, nextAfterSeq: 3 })).toBe(3);
  });

  it("offers only shareable, non-withdrawn records, newest first", () => {
    const base = { subject: "MSFT", lineage_id: "l", parent_ids: [], schema_version: 1, client_created_at: null, sha256: SHA, chars: 1, is_head: true, withdrawn: false };
    const picked = shareableRecords([
      { ...base, record_id: "a", kind: "investigation_version", created_at: "2026-10-01T00:00:00Z" },
      { ...base, record_id: "b", kind: "workspace_layout", created_at: "2026-10-02T00:00:00Z" },
      { ...base, record_id: "c", kind: "note_version", created_at: "2026-10-03T00:00:00Z", withdrawn: true },
      { ...base, record_id: "d", kind: "answer_snapshot", created_at: "2026-10-04T00:00:00Z" },
    ]);
    expect(picked.map((record) => record.record_id)).toEqual(["d", "a"]);
  });
});

describe("sharing a saved version", () => {
  const record = { record_id: "ver-2", kind: "investigation_version", subject: "MSFT", lineage_id: "inv-1", parent_ids: ["ver-1"], schema_version: 3,
    client_created_at: null, created_at: "2026-10-15T13:00:00Z", sha256: "cd".repeat(32), chars: 140, is_head: true, withdrawn: false };

  beforeEach(() => {
    const ana = member(ANA, "Ana", "admin");
    routes = (url, method) => {
      if (url === `/api/work/spaces/${SPACE_ID}`) return json(200, space(ana, ["read", "export", "contribute", "review", "manage"]));
      if (url.startsWith(`/api/work/spaces/${SPACE_ID}/items`) && method === "GET") return json(200, { items: [{ ...item({ review: { status: "approved", approved_version_is_older: false } }), body: undefined }], next_cursor: null });
      if (url.startsWith(`/api/work/spaces/${SPACE_ID}/items`) && method === "POST") return json(201, { ...item({ item_id: "new-item", sha256: record.sha256 }), body: undefined });
      if (url.startsWith("/api/work/records")) return json(200, { records: [record], next_cursor: null });
      if (url.startsWith(`/api/work/spaces/${SPACE_ID}/invites`)) return json(200, { invites: [] });
      if (url.startsWith(`/api/alerts/spaces/${SPACE_ID}/rules`)) return json(200, { rules: [], durable: false });
      return undefined;
    };
  });

  it("shows the date, kind, subject and SHA-256 prefix of each saved version", async () => {
    render(wrap(<SpaceView spaceId={SPACE_ID} heading="h3" onGone={() => undefined} onClose={() => undefined} />));
    const form = await screen.findByRole("form", { name: "Share a saved version" });
    expect(within(form).getByRole("option", { name: /2026-10-15 13:00 UTC · Investigation version · MSFT · SHA-256 cdcdcdcdcdcd/ })).toBeInTheDocument();
  });

  it("needs the D9.3 confirmation before sharing, then sends the exact SHA-256 and the superseded item", async () => {
    render(wrap(<SpaceView spaceId={SPACE_ID} heading="h3" onGone={() => undefined} onClose={() => undefined} />));
    const form = await screen.findByRole("form", { name: "Share a saved version" });
    fireEvent.change(within(form).getByLabelText("Saved version"), { target: { value: "ver-2" } });
    const share = within(form).getByRole("button", { name: "Share this exact version" });
    expect(share).toBeDisabled();
    expect(within(form).getByLabelText(SHARE_CONFIRMATION)).not.toBeChecked();
    expect(SHARE_CONFIRMATION).toMatch(/exact version.*private notes.*until the space is deleted.*Retracting/);
    expect(within(form).getByLabelText("Replaces an earlier shared version")).toHaveValue(ITEM_ID);
    fireEvent.click(within(form).getByLabelText(SHARE_CONFIRMATION));
    fireEvent.click(share);
    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.url.endsWith("/items"))).toBe(true));
    expect(calls.find((call) => call.method === "POST" && call.url.endsWith("/items"))!.body).toEqual({ record_id: "ver-2", expected_sha256: record.sha256, supersedes_item_id: ITEM_ID });
  });

  it("marks a superseded item and an older approval on the item list", async () => {
    routes = ((previous) => (url: string, method: string, body: unknown) => {
      if (url.startsWith(`/api/work/spaces/${SPACE_ID}/items`) && method === "GET") return json(200, { items: [
        { ...item({ item_id: "v2", review: { status: "not_submitted", approved_version_is_older: true, approved_item_id: ITEM_ID } }), body: undefined },
        { ...item({ superseded_by: "v2", review: { status: "approved", approved_version_is_older: false } }), body: undefined },
      ], next_cursor: null });
      return previous(url, method, body);
    })(routes);
    render(wrap(<SpaceView spaceId={SPACE_ID} heading="h3" onGone={() => undefined} onClose={() => undefined} />));
    const list = await screen.findByRole("region", { name: "Shared items" });
    await within(list).findByText("Not submitted for review");
    expect(within(list).getByText("Approved version is older than the latest shared version")).toBeInTheDocument();
    expect(within(list).getByText("Superseded by a newer shared version")).toBeInTheDocument();
    expect(within(list).getByText("Approved")).toBeInTheDocument();
  });
});

describe("reviewing an item", () => {
  const ana = member(ANA, "Ana", "admin");
  const ben = member(BEN, "Ben", "reviewer");
  let trail: SpaceEvent[] = [];
  let latest = 4;
  let decisions = 0;

  beforeEach(() => {
    trail = [event(3, "item_shared", ana), event(4, "review_requested", ana)];
    latest = 4;
    decisions = 0;
    routes = (url, method) => {
      if (url === `/api/work/spaces/${SPACE_ID}/items/${ITEM_ID}`) return json(200, item());
      if (url.startsWith(`/api/work/spaces/${SPACE_ID}/events`)) return json(200, { events: trail, next_after_seq: null, latest_seq: latest });
      if (url.endsWith("/decisions") && method === "POST") {
        decisions += 1;
        if (decisions === 1) {
          // Ana commented after Ben loaded the trail.
          trail = [...trail, event(5, "comment", ana, "Updated the margin view.")];
          latest = 5;
          return json(409, { detail: { error: { code: "stale_review", message: "Newer entries exist.", latest_seq: 5 } } });
        }
        return json(201, event(6, "approved", ben));
      }
      return undefined;
    };
  });

  const view = (me: SpaceMember, capabilities: Space["capabilities"]) =>
    render(wrap(<ItemView space={space(me, capabilities)} itemId={ITEM_ID} heading="h4" handle={(error) => spaceErrorText(error)} onClose={() => undefined} />));

  it("shows the exact content, the SHA-256 prefix, the sharer with short id and the trail", async () => {
    view(ben, ["read", "export", "contribute", "review"]);
    const region = await screen.findByRole("region", { name: "Shared item" });
    await within(region).findByText("Azure margin");
    expect(within(region).getByText("abababababab")).toBeInTheDocument();
    expect(within(region).getByText(/Ana · a1a1a1/, { selector: "dd" })).toBeInTheDocument();
    expect(within(within(region).getByRole("region", { name: "Review trail" })).getAllByRole("listitem")).toHaveLength(2);
  });

  it("refuses a stale decision, re-reads the trail and names the entry the reviewer had not seen", async () => {
    view(ben, ["read", "export", "contribute", "review"]);
    const approve = await screen.findByRole("button", { name: "Approve this version" });
    fireEvent.click(approve);
    expect(await screen.findByText(/Not recorded: the trail changed since you loaded it \(1 new entry\)/)).toBeInTheDocument();
    const unseen = screen.getByRole("region", { name: "Entries you had not seen" });
    expect(unseen).toHaveTextContent("Ana · a1a1a1 commented: Updated the margin view.");
    const first = calls.filter((call) => call.url.endsWith("/decisions"))[0];
    expect(first.body).toMatchObject({ decision: "approved", expected_sha256: SHA, seen_seq: 4 });
    await waitFor(() => expect(within(screen.getByRole("region", { name: "Review trail" })).getAllByRole("listitem")).toHaveLength(3));
    fireEvent.click(screen.getByRole("button", { name: "Approve this version" }));
    await screen.findByText(/Approved SHA-256 abababababab/);
    expect(calls.filter((call) => call.url.endsWith("/decisions"))[1].body).toMatchObject({ seen_seq: 5 });
  });

  it("gives the sharer review requests and exports with a private choice, but no decision buttons", async () => {
    view(ana, ["read", "export", "contribute", "review", "manage"]);
    await screen.findByText("Azure margin");
    expect(screen.queryByRole("button", { name: "Approve this version" })).toBeNull();
    expect(screen.getByRole("form", { name: "Request review" })).toBeInTheDocument();
    expect(screen.getByLabelText("Export audience")).toBeInTheDocument();
  });

  it("gives a viewer only exports for the client audience", async () => {
    view(member("c3c3c3c3-0000-4000-8000-000000000003", "Cat", "viewer"), ["read", "export"]);
    await screen.findByText("Azure margin");
    for (const name of ["Approve this version", "Add comment", "Request review", "Retract item"]) expect(screen.queryByRole("button", { name })).toBeNull();
    expect(screen.queryByLabelText("Export audience")).toBeNull();
    expect(screen.getByText(/Exports use the client audience/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Export MD" })).toBeEnabled();
  });
});

describe("role-gated space controls", () => {
  const render_as = (me: SpaceMember, capabilities: Space["capabilities"]) => {
    routes = (url) => {
      if (url === `/api/work/spaces/${SPACE_ID}`) return json(200, space(me, capabilities));
      if (url.startsWith(`/api/work/spaces/${SPACE_ID}/items`)) return json(200, { items: [], next_cursor: null });
      if (url.startsWith("/api/work/records")) return json(200, { records: [], next_cursor: null });
      if (url.startsWith(`/api/work/spaces/${SPACE_ID}/invites`)) return json(200, { invites: [] });
      if (url.startsWith(`/api/alerts/spaces/${SPACE_ID}/rules`)) return json(200, { rules: [], durable: false });
      return undefined;
    };
    return render(wrap(<SpaceView spaceId={SPACE_ID} heading="h3" onGone={() => undefined} onClose={() => undefined} />));
  };

  it("shows invites, member management, rule creation and deletion to an admin", async () => {
    render_as(member(ANA, "Ana", "admin"), ["read", "export", "contribute", "review", "manage"]);
    await screen.findByRole("region", { name: "Space Coverage team" });
    expect(screen.getByRole("form", { name: "Create an invite" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Revoke Ben · b2b2b2" })).toBeInTheDocument();
    expect(screen.getByRole("form", { name: "New space alert rule" })).toBeInTheDocument();
    expect(screen.getByRole("form", { name: "Delete this space" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Share a saved version" })).toBeInTheDocument();
  });

  it("hides sharing and every admin control from a viewer, and says names are not verified", async () => {
    render_as(member(BEN, "Ben", "viewer"), ["read", "export"]);
    await screen.findByRole("region", { name: "Space Coverage team" });
    expect(screen.queryByRole("region", { name: "Share a saved version" })).toBeNull();
    expect(screen.queryByRole("region", { name: "Invites" })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Revoke / })).toBeNull();
    expect(screen.queryByRole("form", { name: "New space alert rule" })).toBeNull();
    expect(screen.queryByRole("form", { name: "Delete this space" })).toBeNull();
    expect(screen.getByRole("region", { name: "Members" })).toHaveTextContent("Names are entered by members and are not verified");
  });

  it("shows a server refusal even when the button was offered", async () => {
    render_as(member(ANA, "Ana", "admin"), ["read", "export", "contribute", "review", "manage"]);
    await screen.findByRole("region", { name: "Space Coverage team" });
    routes = ((previous) => (url: string, method: string, body: unknown) =>
      url.endsWith("/revoke") ? json(409, { detail: { error: { code: "last_admin", message: "last admin" } } }) : previous(url, method, body))(routes);
    fireEvent.click(screen.getByRole("button", { name: "Revoke Ben · b2b2b2" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm revoking Ben · b2b2b2" }));
    expect(await screen.findByText(/keeps at least one admin/)).toBeInTheDocument();
  });
});

describe("revoked access", () => {
  it("removes the space from view with a plain message when the server answers 404", async () => {
    const summary: SpaceSummary = { space_id: SPACE_ID, name: "Coverage team", created_at: "2026-10-15T12:00:00Z", member_id: BEN, short_id: "b2b2b2",
      role: "reviewer", display_name: "Ben", member_count: 2, item_count: 1, has_admin: true, my_item_count: 0, sole_admin: false, sole_member: false };
    let revoked = false;
    routes = (url) => {
      if (url === "/api/work/spaces") return json(200, { spaces: revoked ? [] : [summary], durable: false });
      if (url.startsWith(`/api/work/spaces/${SPACE_ID}`)) return revoked ? gone() : undefined;
      return undefined;
    };
    render(wrap(<TeamSpaces />));
    const button = await screen.findByRole("button", { name: "Coverage team" });
    revoked = true;
    fireEvent.click(button);
    expect(await screen.findByText(/You no longer have access to Coverage team|You no longer have access to this space/)).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Coverage team" })).toBeNull());
    expect(screen.queryByRole("region", { name: "Space Coverage team" })).toBeNull();
  });
});

describe("account deletion warnings", () => {
  const base = { created_at: "2026-10-15T12:00:00Z", member_id: ANA, short_id: "a1a1a1", role: "admin" as const, display_name: "Ana", member_count: 3, item_count: 4, has_admin: true };
  const spaces: SpaceSummary[] = [
    { ...base, space_id: "s1", name: "Coverage team", my_item_count: 2, sole_admin: true, sole_member: false },
    { ...base, space_id: "s2", name: "Credit desk", my_item_count: 0, sole_admin: false, sole_member: false },
    { ...base, space_id: "s3", name: "Scratch", my_item_count: 1, sole_admin: true, sole_member: true, member_count: 1 },
  ];

  it("sorts spaces into items that remain, spaces left without an admin and spaces deleted with the account", () => {
    const impact = deletionImpact(spaces);
    expect([impact.itemsRemain, impact.leftWithoutAdmin, impact.purged].map((list) => list.map((entry) => entry.name)))
      .toEqual([["Coverage team"], ["Coverage team"], ["Scratch"]]);
  });

  it("lists the affected spaces in the deletion dialog before confirmation", async () => {
    routes = (url) => (url === "/api/work/spaces" ? json(200, { spaces, durable: false }) : undefined);
    render(<AccountPanel />);
    const input = await screen.findByLabelText("Deletion confirmation");
    fireEvent.change(input, { target: { value: "d" } });
    const warnings = await screen.findByRole("region", { name: "Team spaces affected by deletion" });
    expect(warnings).toHaveTextContent("Shared items will remain in Coverage team (2 items)");
    expect(warnings).toHaveTextContent("Left without an admin: Coverage team.");
    expect(warnings).toHaveTextContent("(you are the only member): Scratch.");
    expect(screen.getByRole("button", { name: "Delete account and saved research" })).toBeDisabled();
  });
});

describe("space alerts and the TEAM window", () => {
  it("labels an alert from a space rule with the space name in the inbox", async () => {
    const alert: AlertEvent = {
      event_id: "aaaaaaaa-0000-4000-8000-000000000001", rule_id: "11111111-1111-4111-8111-111111111111", kind: "filing", ticker: "MSFT",
      title: "MSFT 10-Q", body: "MSFT filed a 10-Q.", accession: null, form: "10-Q", items: [], accepted_at: null, discovered_at: null,
      created_at: "2026-10-15T20:31:30Z", shown_at: "2026-10-15T20:32:00Z", shown_channel: "web", read_at: null, source_url: null,
      explanation: {}, space_id: SPACE_ID, space_name: "Coverage team",
    };
    routes = (url) => (url.startsWith("/api/alerts/inbox") ? json(200, { events: [alert], next_cursor: null, durable: false }) : undefined);
    render(wrap(<ServerInbox />));
    const row = await screen.findByRole("article", { name: /MSFT 10-Q/ });
    expect(within(row).getByText("Team space · Coverage team")).toBeInTheDocument();
  });

  it("registers TEAM as a global, single window with aliases", () => {
    expect(FUNCTIONS.TEAM).toMatchObject({ code: "TEAM", title: "Team spaces", global: true, single: true });
    expect(resolveFunction("SPACES")).toBe("TEAM");
    expect(WINDOW_COMPONENTS.TEAM).toBeTypeOf("function");
  });
});

describe("deleting a space", () => {
  it("lets an admin delete the space", () => {
    const ana = member(ANA, "Ana", "admin");
    expect(canDeleteSpace(space(ana, ["read", "contribute", "review", "manage", "export"]))).toBe(true);
  });

  it("lets the sole active member of a space with no admin delete it", () => {
    const ben = member(BEN, "Ben", "reviewer");
    const gone = member(ANA, "Ana", "admin", { status: "removed" });
    const orphan = { ...space(ben, ["read", "contribute", "review", "export"], [gone, ben]), has_admin: false };
    expect(canDeleteSpace(orphan)).toBe(true);
  });

  it("does not let a non-admin delete a space that still has other active members", () => {
    const ben = member(BEN, "Ben", "reviewer");
    const orphan = { ...space(ben, ["read", "contribute", "review", "export"], [member(ANA, "Ana", "viewer"), ben]), has_admin: false };
    expect(canDeleteSpace(orphan)).toBe(false);
  });
});
