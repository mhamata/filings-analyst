// D7.6 restore from account beyond one export request: the listing cursor is
// followed to the end and the envelope is requested in batches within the
// server's `ids` limits, then reviewed and restored on the unchanged path.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { InvestigationTransfer } from "../src/features/research/InvestigationTransferPanel";
import { createInvestigationStore } from "../src/features/research/investigationStore";
import { accountRestoreNotice, exportIdBatches, listAccountInvestigationIds, readAccountEnvelope } from "../src/features/research/accountRestore";
import { useOwnerStore } from "../src/features/account/ownerStore";
import type { InvestigationVersion } from "../src/features/research/investigationModels";

let store: ReturnType<typeof createInvestigationStore>;
vi.mock("../src/features/research/investigationStore", async (importOriginal) => {
  const original = await importOriginal<typeof import("../src/features/research/investigationStore")>();
  return { ...original, useInvestigationStore: Object.assign(() => store(), { getState: () => store.getState() }) };
});

function memoryStorage(): Storage {
  const values = new Map<string, string>();
  return { get length() { return values.size; }, key: (index) => [...values.keys()][index] ?? null, getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => { values.set(key, value); }, removeItem: (key) => { values.delete(key); }, clear: () => values.clear() };
}

/** An account owner with `count` investigations, one saved update each. */
function accountWith(count: number): InvestigationVersion[] {
  const sourceStorage = memoryStorage(), source = createInvestigationStore(() => sourceStorage);
  for (let index = 0; index < count; index += 1) {
    const draft = source.getState().createInvestigation("MSFT", { title: `Thesis ${index}`, question: `Question ${index}` })!;
    source.getState().saveUpdate(draft);
  }
  return Object.values(source.getState().versions);
}

interface ServerLog { listings: number; exports: string[][] }

/** The work API's listing (newest first, cursor pages) and batch export, with the server's limits. */
function serve(versions: InvestigationVersion[], log: ServerLog) {
  vi.stubGlobal("fetch", vi.fn(async (input: string) => {
    const url = new URL(input, "http://localhost");
    if (url.pathname === "/api/work/records") {
      log.listings += 1;
      const limit = Number(url.searchParams.get("limit") ?? 50), start = Number(url.searchParams.get("cursor") ?? 0);
      const page = versions.slice(start, start + limit);
      return Response.json({ records: page.map((version) => ({ record_id: version.id, kind: "investigation_version", subject: version.ticker, lineage_id: version.investigationId })),
        next_cursor: start + limit < versions.length ? String(start + limit) : null });
    }
    if (url.pathname === "/api/work/export/investigations") {
      const raw = url.searchParams.get("ids") ?? "", ids = raw.split(",");
      log.exports.push(ids);
      if (ids.length > 50 || raw.length > 8200) return Response.json({ error: { code: "invalid_request", message: "Choose 1 to 50 investigation ids." } }, { status: 422 });
      const chosen = versions.filter((version) => ids.includes(version.investigationId)).sort((a, b) => a.id.localeCompare(b.id));
      const items = chosen.map((version) => `{"kind":"version","record":${JSON.stringify(version)},"persistenceAtExport":"saved"}`).join(",");
      return new Response(`{"format":"filings-analyst-investigations","schemaVersion":1,"id":"backup-${crypto.randomUUID()}","createdAt":"2026-10-15T12:00:00.000Z","scope":"selected-investigations","records":[${items}],"warnings":[]}`,
        { status: 200, headers: { "Content-Type": "application/json" } });
    }
    return new Response("not found", { status: 404 });
  }));
}

let log: ServerLog;
beforeEach(() => {
  log = { listings: 0, exports: [] };
  const storage = memoryStorage();
  store = createInvestigationStore(() => storage);
  useOwnerStore.getState().setStatus({ enabled: true, linked: true } as never);
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); useOwnerStore.getState().setStatus(null); });

describe("export id batches", () => {
  it("keeps every request at or under 50 ids", () => {
    const ids = Array.from({ length: 130 }, (_, index) => `investigation-${index}`);
    expect(exportIdBatches(ids).map((batch) => batch.length)).toEqual([50, 50, 30]);
  });

  it("keeps every ids query within the server's 8,200-character limit", () => {
    const ids = Array.from({ length: 50 }, (_, index) => `${"x".repeat(155)}-${String(index).padStart(3, "0")}`);
    expect(exportIdBatches(ids).every((batch) => batch.join(",").length <= 8200)).toBe(true);
  });

  it("keeps the ids in their listed order across batches", () => {
    const ids = Array.from({ length: 120 }, (_, index) => `investigation-${index}`);
    expect(exportIdBatches(ids).flat()).toEqual(ids);
  });
});

describe("listing the account's investigations", () => {
  it("follows the cursor until the listing is exhausted", async () => {
    serve(accountWith(130), log);
    const listing = await listAccountInvestigationIds(100);
    expect({ ids: listing.ids.length, capped: listing.capped }).toEqual({ ids: 100, capped: true });
  });

  it("reports an uncapped listing when every update was read", async () => {
    serve(accountWith(130), log);
    expect((await listAccountInvestigationIds()).capped).toBe(false);
  });

  it("passes a single batch through byte for byte", async () => {
    const fetchBatch = vi.fn(async () => "exact server text");
    expect((await readAccountEnvelope(["one", "two"], fetchBatch)).text).toBe("exact server text");
  });
});

describe("restore from a research account with 130 investigations", () => {
  async function readAccount() {
    render(<InvestigationTransfer />);
    fireEvent.click(screen.getByText("Back up or restore investigations"));
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Restore from research account" })); });
    await waitFor(() => expect(screen.queryByRole("group", { name: "Investigations to restore" })).not.toBeNull());
  }

  it("lists every investigation for review", async () => {
    serve(accountWith(130), log); await readAccount();
    expect(within(screen.getByRole("group", { name: "Investigations to restore" })).getAllByRole("checkbox")).toHaveLength(130);
  });

  it("requests the envelope in three batches within the server's limits", async () => {
    serve(accountWith(130), log); await readAccount();
    expect(log.exports.map((ids) => ids.length)).toEqual([50, 50, 30]);
  });

  it("restores all 130 saved updates through the reviewed restore", async () => {
    const versions = accountWith(130);
    serve(versions, log); await readAccount();
    fireEvent.click(screen.getByRole("button", { name: "Preview selected restore" }));
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Restore reviewed investigations" })); });
    await waitFor(() => expect(Object.keys(store.getState().versions).sort()).toEqual(versions.map((version) => version.id).sort()));
  });

  it("says so when the listing stops at its safety cap", async () => {
    serve(accountWith(130), log);
    const listing = await listAccountInvestigationIds(60);
    expect(accountRestoreNotice(listing, await readAccountEnvelope(listing.ids))).toContain("safety cap of 10,000 saved updates");
  });
});
