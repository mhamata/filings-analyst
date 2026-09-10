// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  createEconomicSourceRestoreReceipt, saveEconomicSourceRestoreReceipt, completeEconomicSourceRestoreReceipt,
  readEconomicSourceRestoreReceipt, type EconomicSourceRestoreReceipt,
} from "../src/features/research/economicSourceRestoreReceipts";
import { fixtureMetadata } from "./economicSourceRestoreReceipts.harness";
import golden from "../src/features/research/__fixtures__/economic-sources/cross-language-golden.json";

beforeEach(() => { vi.stubGlobal("fetch", vi.fn(() => { throw new Error("Receipt service attempted network"); })); });
afterEach(() => { expect(fetch).not.toHaveBeenCalled(); vi.unstubAllGlobals(); });
async function digest(text: string) {
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text))), (byte) => byte.toString(16).padStart(2, "0")).join("");
}
describe("durable restore receipt intent", () => {
  it("derives the complete direct and calendar source closure with both FOMC owners", async () => {
    const metadata = fixtureMetadata(), receipt = await createEconomicSourceRestoreReceipt(metadata);
    const captureIds = golden.assets.filter((value) => ["generated-fomc-primary", "generated-fomc-comparison", "retained-michigan-html"].includes(value.name))
      .map((value) => value.capture.capture_id).sort();
    expect([receipt.metadata, receipt.captureIds, receipt.metadataSha256, receipt.assetSetSha256, receipt.status, receipt.completedAt])
      .toEqual([metadata, captureIds, await digest(JSON.stringify(metadata)), await digest(JSON.stringify(captureIds)), "pending", null]);
  });
  it("detaches all metadata before hashing can yield", async () => {
    const metadata = fixtureMetadata(), expected = structuredClone(metadata), pending = createEconomicSourceRestoreReceipt(metadata);
    metadata.records[0].record.content.title = "changed"; metadata.records.length = 0;
    expect((await pending).metadata).toEqual(expected);
  });
  it("creates separate attempt identities for the same immutable research", async () => {
    const metadata = fixtureMetadata(), first = await createEconomicSourceRestoreReceipt(metadata), second = await createEconomicSourceRestoreReceipt(metadata);
    expect([first.id !== second.id, first.metadataSha256 === second.metadataSha256, first.assetSetSha256 === second.assetSetSha256]).toEqual([true, true, true]);
  });
  it("rejects metadata accessors without evaluating their private source fields", async () => {
    const metadata = fixtureMetadata(); let reads = 0;
    Object.defineProperty(metadata, "warnings", { enumerable: true, get() { reads++; return []; } });
    await expect(createEconomicSourceRestoreReceipt(metadata)).rejects.toMatchObject({ code: "integrity" }); expect(reads).toBe(0);
  });
  it("rejects a well-shaped changed source manifest before creating a receipt", async () => {
    const metadata = fixtureMetadata(), attachment = metadata.records[0].record.content.attachments[0];
    if (attachment.snapshot.kind !== "economic") throw new Error("Missing fixture");
    attachment.snapshot.economic.release.original_sources!.captures[0].parser_id = "changed-parser-v1";
    await expect(createEconomicSourceRestoreReceipt(metadata)).rejects.toThrow();
  });
  it.each(["metadata", "id", "captureIds", "status"])("rejects a receipt %s accessor without evaluating it", async (field) => {
    const receipt = await createEconomicSourceRestoreReceipt(fixtureMetadata()); let reads = 0;
    Object.defineProperty(receipt, field, { enumerable: true, get() { reads++; throw new Error("Never evaluate"); } });
    await expect(saveEconomicSourceRestoreReceipt(receipt)).rejects.toMatchObject({ code: "integrity" }); expect(reads).toBe(0);
  });
  it.each(["unknown", "hidden", "symbol"])("rejects %s receipt fields rather than dropping them", async (kind) => {
    const receipt = await createEconomicSourceRestoreReceipt(fixtureMetadata());
    if (kind === "unknown") Object.assign(receipt, { futureMeaning: "private" });
    if (kind === "hidden") Object.defineProperty(receipt, "futureMeaning", { value: "private" });
    if (kind === "symbol") Object.assign(receipt, { [Symbol("private")]: "value" });
    await expect(saveEconomicSourceRestoreReceipt(receipt)).rejects.toMatchObject({ code: "integrity" });
  });
  it.each(["metadataSha256", "assetSetSha256"])("rejects a changed %s before opening storage", async (field) => {
    const receipt = await createEconomicSourceRestoreReceipt(fixtureMetadata());
    receipt[field as "metadataSha256" | "assetSetSha256"] = "0".repeat(64);
    await expect(saveEconomicSourceRestoreReceipt(receipt)).rejects.toMatchObject({ code: "integrity" });
  });
  it.each(["metadataSha256", "assetSetSha256"])("rejects trailing line breaks in %s", async (field) => {
    const receipt = await createEconomicSourceRestoreReceipt(fixtureMetadata());
    receipt[field as "metadataSha256" | "assetSetSha256"] += "\n";
    await expect(saveEconomicSourceRestoreReceipt(receipt)).rejects.toMatchObject({ code: "integrity" });
  });
  it("rejects an incomplete selected source subset even if its set hash agrees", async () => {
    const receipt = await createEconomicSourceRestoreReceipt(fixtureMetadata()); receipt.captureIds.pop();
    receipt.assetSetSha256 = await digest(JSON.stringify(receipt.captureIds));
    await expect(saveEconomicSourceRestoreReceipt(receipt)).rejects.toMatchObject({ code: "integrity" });
  });
  it("does not coerce a supplied status object", async () => {
    const receipt = await createEconomicSourceRestoreReceipt(fixtureMetadata()); let reads = 0;
    Object.assign(receipt, { status: { toString() { reads++; return "pending"; } } });
    await expect(saveEconomicSourceRestoreReceipt(receipt)).rejects.toMatchObject({ code: "integrity" }); expect(reads).toBe(0);
  });
  it("rejects completion envelopes with a missing completion clock", async () => {
    const receipt = await createEconomicSourceRestoreReceipt(fixtureMetadata()); receipt.status = "complete";
    await expect(completeEconomicSourceRestoreReceipt(receipt)).rejects.toMatchObject({ code: "integrity" });
  });
  it("rejects a completion clock earlier than the immutable intent", async () => {
    const receipt = await createEconomicSourceRestoreReceipt(fixtureMetadata()); receipt.status = "complete"; receipt.completedAt = "2000-01-01T00:00:00.000Z";
    await expect(saveEconomicSourceRestoreReceipt(receipt)).rejects.toMatchObject({ code: "integrity" });
  });
  it.each(["__proto__", "source-restore-00000000-0000-4000-8000-000000000001\n"])("rejects unsupported storage identity %j", async (id) => {
    await expect(readEconomicSourceRestoreReceipt(id)).rejects.toMatchObject({ code: "integrity" });
  });
  it("rejects oversized metadata without truncation", async () => {
    const receipt = await createEconomicSourceRestoreReceipt(fixtureMetadata());
    const changed = { ...receipt, metadata: { ...receipt.metadata, warnings: ["x".repeat(25_000_001)] } } as EconomicSourceRestoreReceipt;
    await expect(saveEconomicSourceRestoreReceipt(changed)).rejects.toMatchObject({ code: "integrity" });
  });
});
