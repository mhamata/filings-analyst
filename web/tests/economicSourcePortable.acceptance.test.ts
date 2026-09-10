// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  assembleEconomicPortableBackup, parseEconomicPortableBackup, economicPortableAssets, economicPortableMetadata,
  type EconomicPortableBackup,
} from "../src/features/research/economicSourcePortable";
import { canonicalEconomicSourceJson, type EconomicSourceAsset } from "../src/features/research/economicSourceModels";
import * as sourceStorage from "../src/features/research/economicSourceAssets";
import { createInvestigationStore } from "../src/features/research/investigationStore";
import { createInvestigationBackup, parseInvestigationBackup, type InvestigationBackup } from "../src/features/research/investigationTransfer";
import { associateCalendarPublication, createCalendarPreparation } from "../src/features/research/calendarPreparation";
import { snapshotCalendarEvent } from "../src/features/research/calendarSnapshot";
import type { EconomicSnapshot } from "../src/features/research/economicSnapshot";
import type { CalendarOut, EconomicEvent } from "../src/features/calendar/models";
import type { InvestigationAttachment } from "../src/features/research/investigationModels";
import golden from "../src/features/research/__fixtures__/economic-sources/cross-language-golden.json";

// All source bytes and canonical expectations are the frozen Python goldens.
// No publisher, archive endpoint, financial DB or browser storage is needed.
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));
const bytes = (text: string) => Uint8Array.from(atob(text), (character) => character.charCodeAt(0));
const base64 = (value: Uint8Array) => btoa(Array.from(value, (byte) => String.fromCharCode(byte)).join(""));
const asBundle = (value: unknown) => value as EconomicPortableBackup;
function source(name: string): EconomicSourceAsset {
  const item = golden.assets.find((asset) => asset.name === name)!;
  return { capture: clone(item.capture), view: clone(item.view), body: bytes(item.body_base64) } as EconomicSourceAsset;
}
function snapshot(name: string, legacy = false): EconomicSnapshot {
  const pair = golden.snapshots.find((item) => item.name === name)!;
  return clone(legacy ? pair.legacy : pair.retained) as unknown as EconomicSnapshot;
}
function attachment(id: string, economic: EconomicSnapshot): InvestigationAttachment {
  return { id, stance: "context", note: "My private interpretation", snapshot: { kind: "economic", economic } };
}
function memory(): Storage {
  const entries = new Map<string, string>();
  return { get length() { return entries.size; }, key: (index) => [...entries.keys()][index] ?? null,
    getItem: (key) => entries.get(key) ?? null, setItem: (key, value) => { entries.set(key, value); },
    removeItem: (key) => { entries.delete(key); }, clear: () => entries.clear() };
}
function seed() {
  const storage = memory(), store = createInvestigationStore(() => storage), fomc = snapshot("generated-fomc");
  const event: EconomicEvent = { id: "portable-fomc-event", date: "2026-07-29", time: null, title: "FOMC decision", agency: "Federal Reserve", topic: "rates", importance: "high", previous: null,
    description: "Synthetic schedule for offline portable identity acceptance", source_url: "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", exposed_tickers: [] };
  const calendar: CalendarOut = { earnings: [], economic: [event], source: "Synthetic event fixture", availability: "healthy", is_synthetic: true, as_of: "2026-07-01", timezone: "America/New_York", message: "Test only" };
  const preparation = createCalendarPreparation(snapshotCalendarEvent("economic", event, calendar)!, "What would change the private conclusion?");
  const associated = associateCalendarPublication(preparation, { kind: "economic", economic: fomc }, "My explicit association")!;
  const id = store.getState().createInvestigation("MSFT", { title: "Original policy question", question: "Do these publications change my view?", attachments: [attachment("fomc-direct", fomc)], calendarPreparations: [associated] })!;
  const first = store.getState().saveUpdate(id).versionId!;
  store.getState().updateDraft(id, { workingView: "Reconsider after the Michigan release", attachments: [attachment("fomc-direct", fomc), attachment("michigan-direct", snapshot("retained-michigan"))] });
  const second = store.getState().saveUpdate(id).versionId!;
  const other = store.getState().createInvestigation("AAPL", { title: "UNSELECTED_PRIVATE_RESEARCH", attachments: [attachment("other-gdp", snapshot("generated-gdp"))] })!;
  const investigationId = store.getState().drafts[id].investigationId;
  return { store, id, first, second, other, investigationId, metadata: createInvestigationBackup(store.getState(), [investigationId]),
    assets: [source("generated-fomc-primary"), source("generated-fomc-comparison"), source("retained-michigan-html")] };
}
async function bundle() { const data = seed(); return { ...data, portable: await assembleEconomicPortableBackup(data.metadata, data.assets) }; }
async function digest(value: Uint8Array) {
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new Uint8Array(value))), (byte) => byte.toString(16).padStart(2, "0")).join("");
}
async function reidentify(asset: EconomicSourceAsset) {
  const { capture_id: _id, ...unsigned } = asset.capture;
  asset.capture.capture_id = await digest(new TextEncoder().encode(canonicalEconomicSourceJson(unsigned)));
  return asset;
}
function sourceReferences(metadata: InvestigationBackup) {
  return metadata.records.flatMap(({ record }) => [
    ...record.content.attachments.map((entry) => entry.snapshot),
    ...(record.content.calendarPreparations ?? []).flatMap((entry) => entry.publications.map((publication) => publication.snapshot)),
  ]).flatMap((entry) => entry.kind === "economic" ? [entry.economic] : []);
}

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn(() => { throw new Error("Portable format validation attempted HTTP"); }));
  vi.spyOn(sourceStorage, "saveEconomicSourceAssets").mockRejectedValue(new Error("Portable pure functions attempted source saving"));
  vi.spyOn(sourceStorage, "readEconomicSourceAsset").mockRejectedValue(new Error("Portable pure functions attempted source storage"));
});
afterEach(() => {
  expect([vi.mocked(fetch).mock.calls.length, vi.mocked(sourceStorage.saveEconomicSourceAssets).mock.calls.length,
    vi.mocked(sourceStorage.readEconomicSourceAsset).mock.calls.length]).toEqual([0, 0, 0]);
  vi.restoreAllMocks(); vi.unstubAllGlobals();
});

describe("independent offline portable economic-source closure", () => {
  it("round-trips exact selected V1/V2 records, repeated direct/calendar FOMC dependencies and historical Michigan bytes", async () => {
    const data = await bundle(), parsed = await parseEconomicPortableBackup(JSON.stringify(data.portable));
    const restored = await economicPortableAssets(parsed);
    const expected = [...data.assets].sort((a, b) => a.capture.capture_id.localeCompare(b.capture.capture_id));
    expect([parsed.schemaVersion, parsed.records, restored, parsed.originals.captures.length, parsed.originals.bodies.length, parsed.originals.views.length,
      JSON.stringify(parsed).includes("UNSELECTED_PRIVATE_RESEARCH")]).toEqual([2, data.metadata.records, expected, 3, 3, 3, false]);
  });

  it("projects exact V1 metadata without letting any binary or extracted-view payload enter the restore batch", async () => {
    const data = await bundle(), metadata = economicPortableMetadata(data.portable);
    expect([metadata.schemaVersion, metadata.records, Object.keys(metadata).sort(), parseInvestigationBackup(JSON.stringify(metadata)).records,
      data.assets.some((asset) => JSON.stringify(metadata).includes(base64(asset.body)))])
      .toEqual([1, data.metadata.records, ["createdAt", "format", "id", "records", "schemaVersion", "scope", "warnings"], data.metadata.records, false]);
  });

  it("returns deeply frozen copies independent of mutable metadata and asset inputs during verification", async () => {
    const data = seed(), originalRecords = clone(data.metadata.records), originalBodies = data.assets.map((item) => item.body.slice());
    const pending = assembleEconomicPortableBackup(data.metadata, data.assets);
    data.metadata.records[0].record.content.question = "Changed during verification";
    data.assets[0].body.fill(0); data.assets[1].capture.parser_id = "changed-parser";
    const portable = await pending;
    const actual = await economicPortableAssets(portable);
    expect([portable.records, Object.isFrozen(portable), Object.isFrozen(portable.originals.bodies), Object.isFrozen(portable.records[0].record.content),
      actual.map((item) => item.body).sort((a, b) => a.length - b.length)])
      .toEqual([originalRecords, true, true, true, originalBodies.sort((a, b) => a.length - b.length)]);
  });

  it("deduplicates repeated equal assembler inputs and sorts each table by its own identity", async () => {
    const data = seed();
    const portable = await assembleEconomicPortableBackup(data.metadata, [...data.assets].reverse().concat(data.assets));
    expect([portable.originals.captures.map((item) => item.capture_id), portable.originals.bodies.map((item) => item.sha256), portable.originals.views.map((item) => item.sha256)])
      .toEqual([data.assets.map((item) => item.capture.capture_id).sort(), data.assets.map((item) => item.capture.body_sha256).sort(), data.assets.map((item) => item.capture.view_sha256).sort()]);
  });

  it.each(["primary", "comparison"])("rejects an omitted FOMC %s even when repeated elsewhere in the selected record history", async (role) => {
    const data = seed();
    await expect(assembleEconomicPortableBackup(data.metadata, data.assets.filter((asset) => asset.capture.role !== role || asset.capture.family !== "fomc"))).rejects.toThrow();
  });

  it.each(["extra capture", "changed body", "changed view", "changed owner"])("rejects %s at the assembler boundary instead of dropping or repairing supplied data", async (change) => {
    const data = seed();
    if (change === "extra capture") data.assets.push(source("generated-unicode-html"));
    if (change === "changed body") data.assets[0].body[0] ^= 1;
    if (change === "changed view") data.assets[0].view.pages[0] += " Altered printed policy";
    if (change === "changed owner") { data.assets[0].capture.release_id = "other-owner"; await reidentify(data.assets[0]); }
    await expect(assembleEconomicPortableBackup(data.metadata, data.assets)).rejects.toThrow();
  });

  it("preserves distinct capture clocks sharing the same exact body and extracted view", async () => {
    const data = seed(), alternate = source("retained-michigan-html");
    alternate.capture.retrieved_at = "2026-09-07T20:47:00.206444Z"; await reidentify(alternate);
    const later = snapshot("retained-michigan"); later.id = "economic-later-same-body";
    later.release.retrieved_at = alternate.capture.retrieved_at; later.release.original_sources!.captures = [alternate.capture];
    data.metadata.records[0].record.content.attachments.push(attachment("later-observation", later)); data.assets.push(alternate);
    const portable = await assembleEconomicPortableBackup(data.metadata, data.assets);
    expect([portable.originals.captures.length, portable.originals.bodies.length, portable.originals.views.length,
      portable.originals.captures.filter((item) => item.body_sha256 === alternate.capture.body_sha256).map((item) => item.retrieved_at).sort()])
      .toEqual([4, 3, 3, ["2026-09-07T20:47:00.206443Z", "2026-09-07T20:47:00.206444Z"]]);
  });

  it("supports more than 128 distinct portable captures without collapsing shared body or observation identities", async () => {
    const data = seed();
    for (let index = 0; index < 129; index++) {
      const asset = source("generated-unicode-html"), economic = snapshot("generated-gdp");
      asset.capture.release_id = `generated-bulk-release-${index}`; await reidentify(asset);
      economic.id = `economic-bulk-${index}`; economic.release.id = asset.capture.release_id;
      economic.release.original_sources!.captures = [asset.capture];
      data.metadata.records[index % data.metadata.records.length].record.content.attachments.push(attachment(`bulk-${index}`, economic));
      data.assets.push(asset);
    }
    const portable = await assembleEconomicPortableBackup(data.metadata, data.assets);
    expect([portable.originals.captures.length, portable.originals.bodies.length, portable.originals.views.length,
      (await economicPortableAssets(portable)).length]).toEqual([132, 4, 4, 132]);
  });

  it("round-trips a valid near-reader-limit original while the complete encoded bundle remains below 25 MB", async () => {
    const data = seed(), asset = source("generated-unicode-html"), economic = snapshot("generated-gdp");
    asset.body = new Uint8Array(1_900_000).fill(65);
    asset.capture.byte_length = asset.body.length; asset.capture.body_sha256 = await digest(asset.body);
    asset.capture.release_id = "generated-large-valid-release"; await reidentify(asset);
    economic.id = "economic-large-valid"; economic.release.id = asset.capture.release_id; economic.release.original_sources!.captures = [asset.capture];
    data.metadata.records[0].record.content.attachments.push(attachment("large-valid", economic)); data.assets.push(asset);
    const portable = await assembleEconomicPortableBackup(data.metadata, data.assets);
    const restored = await economicPortableAssets(await parseEconomicPortableBackup(JSON.stringify(portable)));
    const found = restored.find((item) => item.capture.capture_id === asset.capture.capture_id)!;
    expect([found.capture, found.view, found.body.length, await digest(found.body)])
      .toEqual([asset.capture, asset.view, asset.body.length, asset.capture.body_sha256]);
  });

  it("applies the 25 MB ceiling after base64 expansion even when decoded originals fit below it", async () => {
    const data = seed();
    // Generated size-boundary bodies only. They are not historical publications
    // and do not establish the reused synthetic financial reading's value.
    for (let index = 0; index < 10; index++) {
      const asset = source("generated-unicode-html"), economic = snapshot("generated-gdp");
      asset.body = new Uint8Array(1_900_000).fill(65 + index);
      asset.capture.byte_length = asset.body.length; asset.capture.body_sha256 = await digest(asset.body);
      asset.capture.release_id = `generated-size-release-${index}`; await reidentify(asset);
      economic.id = `economic-size-${index}`; economic.release.id = asset.capture.release_id; economic.release.original_sources!.captures = [asset.capture];
      data.metadata.records[0].record.content.attachments.push(attachment(`size-${index}`, economic)); data.assets.push(asset);
    }
    expect(data.assets.reduce((sum, asset) => sum + asset.body.length, 0)).toBeLessThan(25_000_000);
    await expect(assembleEconomicPortableBackup(data.metadata, data.assets)).rejects.toThrow(/25 MB|encoded|limit/i);
  });

  it.each(["partial", "unavailable"])("refuses complete portability for an explicitly %s source snapshot", async (status) => {
    const data = seed();
    for (const economic of sourceReferences(data.metadata)) {
      if (economic.release.family !== "fomc") continue;
      const sources = economic.release.original_sources!;
      sources.status = status as "partial" | "unavailable"; sources.reason = "Prior source was never retained.";
      sources.captures = status === "partial" ? sources.captures.filter((item) => item.role === "primary") : [];
    }
    await expect(assembleEconomicPortableBackup(data.metadata, data.assets)).rejects.toThrow();
  });

  it("keeps legacy snapshots without inventing originals or upgrading unknown publication precision", async () => {
    const data = seed(), legacy = snapshot("generated-gdp", true);
    data.metadata.records[0].record.content.attachments.push(attachment("legacy", legacy));
    const portable = await assembleEconomicPortableBackup(data.metadata, data.assets);
    const retainedLegacy = portable.records[0].record.content.attachments.at(-1)!;
    expect([retainedLegacy.snapshot, portable.originals.captures.length, portable.warnings.join(" "),
      sourceReferences(economicPortableMetadata(portable)).find((item) => item.release.family === "michigan_sentiment")?.release.published_at])
      .toEqual([{ kind: "economic", economic: legacy }, 3, expect.stringMatching(/older|legacy|not recorded|without original/i), null]);
  });
});

describe("independent malformed portable-file acceptance", () => {
  it.each(["captures", "bodies", "views"] as const)("rejects equal duplicate %s table entries on import", async (table) => {
    const data = await bundle(), portable = clone(data.portable);
    const entries = portable.originals[table] as unknown[]; entries.push(clone(entries[0]));
    await expect(parseEconomicPortableBackup(JSON.stringify(portable))).rejects.toThrow();
  });

  it.each(["capture", "body", "view"])("rejects a missing %s table entry on import", async (table) => {
    const data = await bundle(), portable = clone(data.portable);
    if (table === "capture") portable.originals.captures.pop();
    if (table === "body") portable.originals.bodies.pop();
    if (table === "view") portable.originals.views.pop();
    await expect(parseEconomicPortableBackup(JSON.stringify(portable))).rejects.toThrow();
  });

  it.each(["body", "view"])("rejects an unreferenced but internally valid extra %s", async (table) => {
    const data = await bundle(), portable = clone(data.portable), other = source("generated-pdf");
    if (table === "body") portable.originals.bodies.push({ sha256: other.capture.body_sha256, byteLength: other.body.length, base64: base64(other.body) });
    else portable.originals.views.push({ sha256: other.capture.view_sha256, view: other.view });
    await expect(parseEconomicPortableBackup(JSON.stringify(portable))).rejects.toThrow();
  });

  it.each(["envelope", "originals", "body", "view", "capture"])("rejects extra fields in the %s instead of losing supplied file metadata", async (where) => {
    const data = await bundle(), portable = clone(data.portable);
    const target = where === "envelope" ? portable : where === "originals" ? portable.originals : where === "body" ? portable.originals.bodies[0]
      : where === "view" ? portable.originals.views[0] : portable.originals.captures[0];
    Object.assign(target, { unrepresented: "Keep this original metadata" });
    await expect(parseEconomicPortableBackup(JSON.stringify(portable))).rejects.toThrow();
  });

  it.each(["envelope", "nested source", "unicode equivalent"])("rejects duplicate decoded JSON keys in %s", async (where) => {
    const data = await bundle(); let text = JSON.stringify(data.portable);
    if (where === "envelope") text = text.replace('"schemaVersion":2', '"schemaVersion":1,"schemaVersion":2');
    if (where === "nested source") text = text.replace('"body_sha256":', '"body_sha256":"' + "0".repeat(64) + '","body_sha256":');
    if (where === "unicode equivalent") text = text.replace('"body_sha256":', '"body_\\u0073ha256":"' + "0".repeat(64) + '","body_sha256":');
    await expect(parseEconomicPortableBackup(text)).rejects.toThrow();
  });

  it("keeps braces, commas and apparent JSON keys literal inside the selected private text", async () => {
    const data = seed(); data.metadata.records[0].record.content.question = 'Quoted {"body_sha256":"x","body_sha256":"y"}, brackets [1,2] and backslash \\ remain private text.';
    const portable = await assembleEconomicPortableBackup(data.metadata, data.assets);
    expect((await parseEconomicPortableBackup(JSON.stringify(portable))).records).toEqual(data.metadata.records);
  });

  it.each(["whitespace", "missing padding", "extra padding", "invalid character", "nonzero pad bits"])("rejects noncanonical base64 with %s even when a permissive decoder could recover bytes", async (change) => {
    const data = await bundle(), portable = clone(data.portable);
    const item = portable.originals.bodies.find((entry) => entry.base64.endsWith("="))!;
    if (change === "whitespace") item.base64 = item.base64.slice(0, 4) + "\n" + item.base64.slice(4);
    if (change === "missing padding") item.base64 = item.base64.replace(/=+$/, "");
    if (change === "extra padding") item.base64 += "=";
    if (change === "invalid character") item.base64 = "!" + item.base64.slice(1);
    if (change === "nonzero pad bits") {
      const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
      const index = item.base64.length - (item.base64.endsWith("==") ? 3 : 2);
      item.base64 = item.base64.slice(0, index) + alphabet[alphabet.indexOf(item.base64[index]) + 1] + item.base64.slice(index + 1);
    }
    await expect(parseEconomicPortableBackup(JSON.stringify(portable))).rejects.toThrow();
  });

  it.each(["declared length", "body digest", "view digest", "capture digest", "financial owner"])("rejects changed %s without accepting an incomplete source graph", async (change) => {
    const data = await bundle(), portable = clone(data.portable);
    if (change === "declared length") portable.originals.bodies[0].byteLength += 1;
    if (change === "body digest") portable.originals.bodies[0].sha256 = "0".repeat(64);
    if (change === "view digest") portable.originals.views[0].sha256 = "0".repeat(64);
    if (change === "capture digest") portable.originals.captures[0].capture_id = "0".repeat(64);
    if (change === "financial owner") {
      const economic = portable.records[0].record.content.attachments.find((entry) => entry.snapshot.kind === "economic")!.snapshot;
      if (economic.kind === "economic") economic.economic.release.id = "different-financial-source-owner";
    }
    await expect(parseEconomicPortableBackup(JSON.stringify(portable))).rejects.toThrow();
  });

  it("reverifies an extracted asset request instead of trusting a cast or an earlier parse", async () => {
    const data = await bundle(), changed = clone(data.portable); changed.originals.bodies[0].base64 = "AAAA";
    await expect(economicPortableAssets(changed)).rejects.toThrow();
  });

  it("rejects unsupported future envelope and asset-table versions", async () => {
    const data = await bundle();
    for (const changed of [{ ...data.portable, schemaVersion: 3 }, { ...data.portable, originals: { ...data.portable.originals, schemaVersion: 2 } }]) {
      await expect(parseEconomicPortableBackup(JSON.stringify(changed))).rejects.toThrow();
    }
  });

  it("preserves the per-record cap even when the whole portable file fits the encoded limit", async () => {
    const data = seed();
    const retained = sourceReferences(data.metadata).find((item) => item.release.family === "fomc")!;
    retained.release.notes.push("X".repeat(4_000_001));
    await expect(assembleEconomicPortableBackup(data.metadata, data.assets)).rejects.toThrow();
  });

  it("rejects an oversized UTF-8 input before treating its metadata or assets as a valid file", async () => {
    await expect(parseEconomicPortableBackup(" ".repeat(25_000_001))).rejects.toThrow();
  });

  it("rejects sparse or annotated programmatic asset lists without silently dropping values", async () => {
    const data = seed(), sparse = new Array<EconomicSourceAsset>(4); data.assets.forEach((asset, index) => { sparse[index] = asset; });
    const annotated = Object.assign([...data.assets], { hiddenOwnership: "unrepresented" });
    await expect(assembleEconomicPortableBackup(data.metadata, sparse)).rejects.toThrow();
    await expect(assembleEconomicPortableBackup(data.metadata, annotated)).rejects.toThrow();
  });

  it("does not read a getter supplied in a source manifest", async () => {
    const data = seed(); let reads = 0;
    Object.defineProperty(data.assets[0].capture, "source_url", { enumerable: true, get: () => { reads += 1; return "https://example.org/"; } });
    await expect(assembleEconomicPortableBackup(data.metadata, data.assets)).rejects.toThrow();
    expect(reads).toBe(0);
  });

  it("refuses a malformed programmatic envelope rather than projecting dropped assets as valid V1 metadata", async () => {
    const data = await bundle();
    expect(() => economicPortableMetadata(asBundle({ ...data.portable, unrepresented: "source metadata" }))).toThrow();
  });
});
