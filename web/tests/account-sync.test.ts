// D7.6 sync layer: the account copy mirrors the exact locally stored string,
// is verified by SHA-256, and never blocks or alters the local save.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { sha256Hex } from "../src/api/work";
import { useOwnerStore } from "../src/features/account/ownerStore";
import { investigationRecordInput, mirrorInvestigationVersion, useAccountSync } from "../src/features/research/accountSync";
import { createInvestigationStore, INVESTIGATION_VERSION_PREFIX } from "../src/features/research/investigationStore";

const LINKED = { enabled: true, durable: false, linked: true, created_at: "2026-10-15T12:00:00Z", record_count: 0, stored_chars: 0 };

interface Call { url: string; method: string; body: string | null }
let calls: Call[] = [];
type Reply = (call: Call) => Response | Promise<Response>;
let reply: Reply = () => { throw new TypeError("network down"); };

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

/** Saves one investigation update locally and returns its id and exact bytes. */
function savedUpdate() {
  const store = createInvestigationStore(() => localStorage);
  const draft = store.getState().createInvestigation("MSFT", { title: "Cloud scope", question: "Does scope change?", workingView: "Private-view-é ✓" })!;
  const result = store.getState().saveUpdate(draft);
  expect(result.status).toBe("saved");
  const id = result.versionId!;
  return { store, id, raw: localStorage.getItem(INVESTIGATION_VERSION_PREFIX + id)! };
}

async function serverSaves(call: Call, shaOverride?: string) {
  const input = JSON.parse(call.body!) as { record_id: string; body: string };
  return json(201, { record_id: input.record_id, sha256: shaOverride ?? await sha256Hex(input.body), chars: input.body.length, created_at: "2026-10-15T12:00:01Z", status: "created" });
}

beforeEach(() => {
  localStorage.clear();
  calls = [];
  useAccountSync.setState({ copies: {} });
  useOwnerStore.setState({ status: LINKED, unavailable: false });
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const call = { url, method: init?.method ?? "GET", body: (init?.body as string | undefined) ?? null };
    calls.push(call);
    return reply(call);
  }));
});
afterEach(() => vi.unstubAllGlobals());

describe("mirroring a saved investigation update", () => {
  it("sends the exact stored string with its identity fields", () => {
    const { id, raw } = savedUpdate();
    const version = JSON.parse(raw);
    expect(investigationRecordInput(id)).toStrictEqual({ record_id: id, kind: "investigation_version", subject: "MSFT", lineage_id: version.investigationId,
      parent_ids: [], schema_version: version.schemaVersion, client_created_at: version.createdAt, body: raw });
  });

  it("shows verified when the server's SHA-256 equals the browser's", async () => {
    const { id, raw } = savedUpdate();
    reply = (call) => serverSaves(call);
    const copy = await mirrorInvestigationVersion(id);
    expect(copy.state).toBe("verified");
    expect(copy.sha256).toBe(await sha256Hex(raw));
    expect(JSON.parse(calls[0].body!).body).toBe(raw);
    expect(calls[0].url).toBe("/api/work/records");
    expect(useAccountSync.getState().copies[id].state).toBe("verified");
  });

  it("shows not confirmed when the server save fails", async () => {
    const { id } = savedUpdate();
    reply = () => { throw new TypeError("network down"); };
    expect((await mirrorInvestigationVersion(id)).state).toBe("unconfirmed");
  });

  it("shows not confirmed when the server reports different bytes", async () => {
    const { id } = savedUpdate();
    reply = (call) => serverSaves(call, "0".repeat(64));
    const copy = await mirrorInvestigationVersion(id);
    expect(copy.state).toBe("unconfirmed");
    expect(copy.message).toContain("fingerprint differs");
  });

  it("retries idempotently with the same bytes and then verifies", async () => {
    const { id } = savedUpdate();
    reply = () => json(500, { error: { code: "internal", message: "boom" } });
    expect((await mirrorInvestigationVersion(id)).state).toBe("unconfirmed");
    reply = async (call) => { const response = await serverSaves(call); const body = await response.json(); return json(200, { ...body, status: "existing" }); };
    expect((await mirrorInvestigationVersion(id)).state).toBe("verified");
    expect(calls).toHaveLength(2);
    expect(calls[1].body).toBe(calls[0].body);
  });

  it("leaves the local save and its stored bytes unchanged when the account fails", async () => {
    const { store, id, raw } = savedUpdate();
    reply = () => { throw new TypeError("network down"); };
    await mirrorInvestigationVersion(id);
    expect(localStorage.getItem(INVESTIGATION_VERSION_PREFIX + id)).toBe(raw);
    expect(store.getState().persistence[id]).toBe("saved");
  });

  it("does not contact the records endpoint when the device is not linked", async () => {
    const { id } = savedUpdate();
    useOwnerStore.setState({ status: { ...LINKED, linked: false } });
    const copy = await mirrorInvestigationVersion(id);
    expect(copy.state).toBe("none");
    expect(calls).toHaveLength(0);
  });

  it("reports a conflict without overwriting either copy", async () => {
    const { id } = savedUpdate();
    reply = () => json(409, { error: { code: "record_conflict", message: "different bytes" } });
    const copy = await mirrorInvestigationVersion(id);
    expect(copy.state).toBe("unconfirmed");
    expect(copy.message).toContain("Neither copy was overwritten");
  });
});

describe("mirroring a saved answer", () => {
  it("sends the answer snapshot itself, serialised exactly as the store wrote it", async () => {
    const { answerRecordInput } = await import("../src/features/research/accountSync");
    const answer = { id: "answer-1", ticker: "GOLD", savedAt: "2026-10-15T14:00:00.000Z", question: "Q", text: "T [D4]" };
    localStorage.setItem("fa-research-answer-v1:answer-1", JSON.stringify({ version: 1, id: "answer-1", answer }));
    expect(answerRecordInput("answer-1")).toMatchObject({ record_id: "answer-1", kind: "answer_snapshot", subject: "GOLD", body: JSON.stringify(answer) });
    localStorage.setItem("fa-research-answer-v1:answer-2", JSON.stringify({ version: 1, id: "answer-2", deleted: true }));
    expect(answerRecordInput("answer-2")).toBeNull();
  });
});
