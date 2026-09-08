import { describe, expect, it } from "vitest";
import sourceFixtures from "./fixtures/economic-investigation-responses.json";
import type { EconomicRelease, EconomicReleasesOut } from "../src/features/economic-releases/models";
import { normalizeEconomicSnapshot, snapshotEconomicRelease, type EconomicSnapshot } from "../src/features/research/economicSnapshot";
import { emptyInvestigationContent, investigationSourceLabel, investigationSourceMode, normalizeInvestigationDraft, normalizeInvestigationVersion } from "../src/features/research/investigationModels";
import { createResearchPin } from "../src/features/research/store";

const responses = sourceFixtures.responses as unknown as Record<string, EconomicReleasesOut>;
const capture = (family = "ppi") => snapshotEconomicRelease(responses[family].releases[0], responses[family])!;
const attachment = (economic = capture()) => ({ id: "economic-attachment", stance: "context" as const, note: "Personal context", snapshot: { kind: "economic" as const, economic } });

describe("economic snapshot preservation", () => {
  it.each(Object.keys(responses))("retains every native %s release field and its response provenance", (family) => {
    const data = structuredClone(responses[family]);
    const selected = data.releases[0];
    const { releases: _releases, ...provenance } = data;
    const saved = snapshotEconomicRelease(selected, data);
    expect(saved && { release: saved.release, provenance: saved.provenance }).toEqual({ release: selected, provenance });
  });
  it("accepts the retained older PPI and employment feed source shapes without adding dates or defaults", () => {
    const variants = sourceFixtures.release_variants as unknown as Record<string, EconomicRelease>;
    expect(Object.values(variants).map((release) => {
      const data = { ...responses[release.family], releases: [release] };
      return snapshotEconomicRelease(release, data)?.release;
    })).toEqual(Object.values(variants));
  });
  it("deep clones source extras, comparisons and coverage rather than sharing caller-owned values", () => {
    const data = structuredClone(responses.ppi);
    const selected = data.releases[0] as EconomicRelease & { publisher_metadata: { note: string } };
    selected.publisher_metadata = { note: "Original extra metadata" };
    const original = JSON.stringify(selected), saved = snapshotEconomicRelease(selected, data)!;
    selected.readings[0].value = 1234; selected.publisher_metadata.note = "Changed"; data.notes.push("Changed response");
    expect([JSON.stringify(saved.release), saved.provenance.notes.includes("Changed response")]).toEqual([original, false]);
  });
  it("gives repeated explicit captures separate snapshot identities", () => {
    expect(capture().id).not.toBe(capture().id);
  });
  it("accepts an exactly matching release with a different object property order", () => {
    const data = responses.gdp, selected = Object.fromEntries(Object.entries(data.releases[0]).reverse()) as unknown as EconomicRelease;
    expect(snapshotEconomicRelease(selected, data)?.release).toEqual(selected);
  });
  it.each(["missing", "changed", "duplicate", "wrong-family"])("rejects a %s selected response owner", (kind) => {
    const data = structuredClone(responses.ppi), selected = structuredClone(data.releases[0]);
    if (kind === "missing") data.releases = [];
    if (kind === "changed") data.releases[0].readings[0].value = 1234;
    if (kind === "duplicate") data.releases.push(structuredClone(selected));
    if (kind === "wrong-family") data.family = "cpi";
    expect(snapshotEconomicRelease(selected, data)).toBeNull();
  });
  it.each(["envelope-field", "future-schema", "nonfinite", "invalid-clock", "borrowed-clock", "invalid-calendar-date", "family-mismatch", "lost-synthetic", "extra-releases"])("rejects %s without rewriting the original payload", (kind) => {
    const saved = capture() as EconomicSnapshot & { unknown?: string };
    if (kind === "envelope-field") saved.unknown = "Keep unknown bytes";
    if (kind === "future-schema") (saved as { schemaVersion: number }).schemaVersion = 2;
    if (kind === "nonfinite") saved.release.readings[0].value = Infinity;
    if (kind === "invalid-clock") saved.release.retrieved_at = "2026-09-08";
    if (kind === "borrowed-clock") { saved.release.publication_precision = "unknown"; saved.release.published_at = saved.release.retrieved_at; }
    if (kind === "invalid-calendar-date") saved.savedAt = "2026-02-30T00:00:00Z";
    if (kind === "family-mismatch") saved.provenance.family = "cpi";
    if (kind === "lost-synthetic") delete (saved.provenance as Partial<EconomicSnapshot["provenance"]>).is_synthetic;
    if (kind === "extra-releases") Object.assign(saved.provenance, { releases: [] });
    const before = structuredClone(saved); const normalized = normalizeEconomicSnapshot(saved);
    expect([normalized, saved]).toEqual([null, before]);
  });
  it.each(["units", "annual-adjustment", "missing-hash", "source-owner", "policy-endpoint", "monthly-boundaries", "index-percent"])("rejects incoherent %s while leaving the source untouched", (kind) => {
    const saved = capture(kind === "policy-endpoint" ? "fomc" : kind === "index-percent" ? "michigan_sentiment" : "ppi");
    if (kind === "units") saved.release.readings[0].unit = "USD";
    if (kind === "annual-adjustment") { saved.release.readings[0].change_basis = "yoy"; saved.release.readings[0].seasonal_adjustment = "seasonally_adjusted"; }
    if (kind === "missing-hash") saved.release.source_sha256 = null;
    if (kind === "source-owner") saved.release.source_url = "https://example.com/different.pdf";
    if (kind === "policy-endpoint") saved.release.readings[0].upper_value = null;
    if (kind === "monthly-boundaries") { saved.release.reference_period_start = "2026-07-01"; saved.release.reference_period_end = "2026-07-31"; }
    if (kind === "index-percent") saved.release.readings[0].unit = "percent";
    expect(normalizeEconomicSnapshot(saved)).toBeNull();
  });
  it("preserves useful unavailable readings and absent fingerprints without manufacturing observations", () => {
    const saved = capture("gdp");
    saved.release.readings[0].value = null; saved.release.readings[0].reason = "Printed observation unavailable";
    delete saved.release.source_sha256;
    expect(normalizeEconomicSnapshot(saved)).toEqual(saved);
  });
  it("rejects cyclic or non-JSON metadata rather than losing it during serialization", () => {
    const saved = capture(), metadata: Record<string, unknown> = {}; metadata.self = metadata;
    Object.assign(saved.release, { metadata });
    expect(normalizeEconomicSnapshot(saved)).toBeNull();
  });
  it.each(["sparse", "array-extra", "accessor"])("rejects %s source metadata rather than dropping it during storage", (kind) => {
    const saved = capture();
    if (kind === "sparse") saved.release.notes = new Array(2);
    if (kind === "array-extra") Object.assign(saved.release.notes, { hiddenMeaning: "Preserve original metadata" });
    if (kind === "accessor") Object.defineProperty(saved.release, "publisher_metadata", { enumerable: true, get: () => { throw new Error("Must not invoke accessor"); } });
    expect(normalizeEconomicSnapshot(saved)).toBeNull();
  });
});

describe("economic investigation record compatibility", () => {
  it.each([1, 2, 3])("accepts economic attachments only in supported schema 2 rather than schema %s", (schemaVersion) => {
    const common = { schemaVersion, id: "record-one", investigationId: "investigation-one", ticker: "MSFT", content: { ...emptyInvestigationContent(), attachments: [attachment()] } };
    const draft = normalizeInvestigationDraft({ ...common, updatedAt: "2026-09-08T12:00:00Z", baseVersionIds: [] });
    const version = normalizeInvestigationVersion({ ...common, createdAt: "2026-09-08T12:00:00Z", parentVersionIds: [], generation: 1 });
    expect([Boolean(draft), Boolean(version)]).toEqual([schemaVersion === 2, schemaVersion === 2]);
  });
  it("distinguishes real economic context, real filing sources and synthetic research", () => {
    const economic = capture(); economic.provenance.is_synthetic = false;
    const content = { ...emptyInvestigationContent(), attachments: [attachment(economic)] };
    const pin = { id: "pin-attachment", stance: "context" as const, note: "", snapshot: { kind: "pin" as const, pin: createResearchPin({ n: "F1", ticker: "MSFT", header: "Source", snippet: "Filing text" }, () => null, false)! } };
    const mixed = { ...content, attachments: [...content.attachments, pin] };
    const demo = { ...content, attachments: [attachment()] };
    expect([investigationSourceMode(content), investigationSourceMode(mixed), investigationSourceMode(demo), investigationSourceLabel(mixed)])
      .toEqual(["economic", "mixed", "synthetic", "Saved filing sources · Saved economic context"]);
  });
});
