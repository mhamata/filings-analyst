// @vitest-environment node
import { afterEach, beforeEach, describe, it, expect, vi } from "vitest";
import { fixtureIntent } from "./economicSourceSaveJournal.harness";
import { normalizeEconomicSourceSaveIntent, verifyEconomicSourceSaveIntent } from "../src/features/research/economicSourceSaveIntent";
import { saveEconomicSourceSaveIntent, readEconomicSourceSaveIntent } from "../src/features/research/economicSourceSaveJournal";
beforeEach(() => { vi.stubGlobal("fetch", vi.fn(() => { throw new Error("No source save network"); })); });
afterEach(() => { expect(fetch).not.toHaveBeenCalled(); vi.unstubAllGlobals(); });
describe("source-save journal admission", () => {
  it("binds the exact complete private proposal to both declared FOMC source owners", async () => {
    const intent = await fixtureIntent();
    expect([await verifyEconomicSourceSaveIntent(intent), intent.captureIds.length, intent.candidate.id]).toEqual([intent, 2, `draft-${intent.id}`]);
  });
  it.each(["id", "source", "candidate", "captureIds", "status"])("rejects a %s accessor without evaluating it", async (field) => {
    const intent = await fixtureIntent(); let reads = 0;
    Object.defineProperty(intent, field, { enumerable: true, get() { reads++; throw new Error("Private accessor"); } });
    expect(normalizeEconomicSourceSaveIntent(intent)).toBeNull(); await expect(saveEconomicSourceSaveIntent(intent)).rejects.toThrow(); expect(reads).toBe(0);
  });
  it.each(["id", "candidateSha256", "baselineSha256", "assetSetSha256"])("rejects a trailing newline in %s", async (field) => {
    const intent = await fixtureIntent(); Object.assign(intent, { [field]: String(intent[field as keyof typeof intent]) + "\n" });
    expect(normalizeEconomicSourceSaveIntent(intent)).toBeNull();
  });
  it.each(["hidden", "symbol", "unknown"])("rejects %s meaning without dropping it", async (kind) => {
    const intent = await fixtureIntent();
    if (kind === "hidden") Object.defineProperty(intent, "future", { value: true });
    if (kind === "symbol") Object.assign(intent, { [Symbol("future")]: true });
    if (kind === "unknown") Object.assign(intent, { future: true });
    expect(normalizeEconomicSourceSaveIntent(intent)).toBeNull();
  });
  it("rejects a bad source hash before opening IndexedDB", async () => {
    const intent = await fixtureIntent(); intent.source.release.original_sources!.captures[0].capture_id = "0".repeat(64);
    await expect(saveEconomicSourceSaveIntent(intent)).rejects.toThrow();
  });
  it("rejects a bad read identity without opening IndexedDB", async () => { await expect(readEconomicSourceSaveIntent("source-save-bad")).rejects.toMatchObject({ code: "integrity" }); });
});
