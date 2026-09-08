import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EconomicRelease, EconomicReleasesOut, ReleaseFamily } from "../src/features/economic-releases/models";
import { normalizeEconomicSnapshot, snapshotEconomicRelease, type EconomicSnapshot } from "../src/features/research/economicSnapshot";
import { economicSnapshotText } from "../src/features/research/economicSnapshotText";
import { emptyInvestigationContent, investigationSourceLabel, investigationSourceMode, normalizeInvestigationVersion,
  type InvestigationAttachment, type InvestigationVersion } from "../src/features/research/investigationModels";
import { createInvestigationStore, INVESTIGATION_VERSION_PREFIX } from "../src/features/research/investigationStore";
import { investigationMarkdown } from "../src/features/research/investigationExport";
import { searchInvestigations } from "../src/features/research/investigationSearch";
import { createResearchPin } from "../src/features/research/store";
import fixtures from "./fixtures/economic-investigation-responses.json";

const NOW = "2026-09-08T03:00:00.000Z";
const families = Object.keys(fixtures.responses) as ReleaseFamily[];
const response = (family: ReleaseFamily) => structuredClone(fixtures.responses[family]) as unknown as EconomicReleasesOut;
const variant = (name: keyof typeof fixtures.release_variants) => structuredClone(fixtures.release_variants[name]) as unknown as EconomicRelease;

function snapshot(family: ReleaseFamily, release?: EconomicRelease): EconomicSnapshot {
  const data = response(family);
  if (release) data.releases = [release];
  const saved = snapshotEconomicRelease(data.releases[0], data);
  if (!saved) throw new Error(`Complete ${family} fixture was rejected before its acceptance case.`);
  return saved;
}

function attachment(economic: EconomicSnapshot, id = "economic-context"): InvestigationAttachment {
  return { id, stance: "context", note: "My assessment; this does not verify a company claim.", snapshot: { kind: "economic", economic } };
}

function version(economic: EconomicSnapshot, patch: Partial<InvestigationVersion> = {}): InvestigationVersion {
  return { schemaVersion: 2, id: "economic-v1", investigationId: "economic-investigation", ticker: "MSFT", createdAt: NOW,
    parentVersionIds: [], generation: 1, content: { ...emptyInvestigationContent(), title: "Economic context for a company question",
      question: "Which source supports my explanation?", workingView: "My view remains tentative.", attachments: [attachment(economic)] }, ...patch };
}

function memoryStorage(): Storage {
  const values = new Map<string, string>();
  return { get length() { return values.size; }, key: (index) => [...values.keys()][index] ?? null,
    getItem: (key) => values.get(key) ?? null, setItem: (key, value) => { values.set(key, value); },
    removeItem: (key) => { values.delete(key); }, clear: () => { values.clear(); } };
}

beforeEach(() => { localStorage.clear(); vi.useFakeTimers(); vi.setSystemTime(NOW); });
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

describe("independent economic snapshot preservation", () => {
  it.each(families)("preserves every original %s release and response provenance field without borrowing the research company", (family) => {
    const original = response(family), { releases, ...provenance } = original;
    const saved = snapshotEconomicRelease(releases[0], original)!;
    const normalized = normalizeEconomicSnapshot(saved)!;
    expect([normalized.release, normalized.provenance, normalizeInvestigationVersion(version(normalized))?.content.attachments[0].snapshot])
      .toEqual([releases[0], provenance, { kind: "economic", economic: saved }]);
  });

  it.each(families)("keeps the original %s vintage unchanged through V2, cleared query data, reload and exact export", (family) => {
    const data = response(family), expectedRelease = structuredClone(data.releases[0]);
    const original = snapshotEconomicRelease(data.releases[0], data)!;
    const storage = memoryStorage(), firstStore = createInvestigationStore(() => storage);
    const draftId = firstStore.getState().createInvestigation("AAPL", { ...emptyInvestigationContent(), question: "What did this source establish then?",
      workingView: "Earlier private view", attachments: [attachment(original)] })!;
    const firstId = firstStore.getState().saveUpdate(draftId).versionId!;
    const first = structuredClone(firstStore.getState().versions[firstId]);
    const firstBytes = storage.getItem(INVESTIGATION_VERSION_PREFIX + firstId);
    // The query cache and caller-owned source objects no longer contain V1.
    data.releases[0].readings[0].source_excerpt = "A later query replaced the original text.";
    data.releases.length = 0;
    firstStore.getState().updateDraft(draftId, { workingView: "Later private view", attachments: [] });
    firstStore.getState().saveUpdate(draftId);
    const restored = createInvestigationStore(() => storage).getState();
    const selected = restored.versions[firstId];
    const exported = investigationMarkdown(selected, restored.persistence[firstId]);
    expect([storage.getItem(INVESTIGATION_VERSION_PREFIX + firstId), selected, selected.content.attachments[0].snapshot,
      exported.includes(JSON.stringify(first, null, 2)), exported.includes("Later private view")])
      .toEqual([firstBytes, first, { kind: "economic", economic: { ...original, release: expectedRelease } }, true, false]);
  });

  it("does not let source or coverage mutations after capture rewrite the saved nested snapshot", () => {
    const data = response("michigan_sentiment"), expected = structuredClone(data);
    const saved = snapshotEconomicRelease(data.releases[0], data)!;
    data.notes.push("Coverage changed later"); data.releases[0].readings[0].prior_period!.value = 999;
    data.releases[0].source_updated_at = "Changed later";
    const { releases, ...provenance } = expected;
    expect([saved.release, saved.provenance]).toEqual([releases[0], provenance]);
  });

  it("preserves extra original JSON source metadata instead of discarding it during normalization", () => {
    const saved = snapshot("employment");
    Object.assign(saved.release, { retained_source_note: { text: "Original extra metadata", resolution: 1000 } });
    Object.assign(saved.release.readings[0].prior_period!, { original_revision_tag: "publisher-supplied-tag" });
    Object.assign(saved.provenance, { scope_detail: ["Retained provider limitation"] });
    expect(normalizeEconomicSnapshot(saved)).toEqual(saved);
  });

  it("keeps absent and explicitly null fingerprint and publication fields distinct", () => {
    const absent = snapshot("gdp"), explicit = structuredClone(absent);
    delete absent.release.source_sha256; delete absent.release.release_url;
    explicit.release.source_sha256 = null; explicit.release.release_url = null;
    expect([normalizeEconomicSnapshot(absent), normalizeEconomicSnapshot(explicit)]).toEqual([absent, explicit]);
  });

  it("retains degraded response provenance without relabeling it as healthy source coverage", () => {
    const data = response("gdp"); data.availability = "degraded"; data.message = "Archive unavailable; this selected page remains readable.";
    const saved = snapshotEconomicRelease(data.releases[0], data)!;
    expect([saved.provenance.availability, economicSnapshotText(saved).includes(data.message)]).toEqual(["degraded", true]);
  });
});

describe("economic meaning remains inspectable", () => {
  it("keeps PPI baskets, annual adjustment and preliminary prior-month values across both retained months", () => {
    const july = snapshot("ppi"), january = snapshot("ppi", variant("ppi_january"));
    expect([july.release.reference_period_label, january.release.reference_period_label,
      july.release.readings.map((reading) => [reading.id, reading.value, reading.change_basis, reading.seasonal_adjustment,
        reading.prior_period?.value ?? null, reading.prior_estimate, reading.prior_period_unrevised]),
      economicSnapshotText(july).includes("may differ from the original prior release"), economicSnapshotText(july).includes(july.release.source_sha256!)])
      .toEqual(["July 2026", "January 2026", [
        ["ppi_final_demand_mom", 0, "mom", "seasonally_adjusted", -0.1, null, null],
        ["ppi_final_demand_yoy", 4.7, "yoy", "not_seasonally_adjusted", null, null, null],
        ["ppi_ex_food_energy_trade_mom", 0.4, "mom", "seasonally_adjusted", 0.1, null, null],
        ["ppi_ex_food_energy_trade_yoy", 4.7, "yoy", "not_seasonally_adjusted", null, null, null],
      ], true, true]);
  });

  it("keeps all Michigan indices and printed percent changes without inventing a publication clock or point change", () => {
    const saved = snapshot("michigan_sentiment"), text = economicSnapshotText(saved);
    expect([saved.release.published_at, saved.release.published_date, saved.release.publication_precision,
      saved.release.readings.map((reading) => [reading.value, reading.prior_period!.value, reading.prior_year!.value,
        reading.percent_change_from_prior_period, reading.percent_change_from_prior_year, reading.change_from_prior_period]),
      text.includes("Publication date/time not stated"), text.includes("51.7 index points"), text.includes("-6.3%"),
      text.includes(saved.release.retrieved_at), text.includes(saved.release.source_updated_at!)])
      .toEqual([null, null, "unknown", [[51.7, 55.2, 58.2, -6.3, -11.2, null], [51.9, 54.8, 61.7, -5.3, -15.9, null], [51.5, 55.4, 55.9, -7, -7.9, null]], true, true, true, true, true]);
  });

  it("preserves a deliberately date-only survey fixture without converting its date to a timestamp", () => {
    const saved = snapshot("michigan_sentiment"); saved.release.publication_precision = "date"; saved.release.published_date = "2026-08-28";
    const normalized = normalizeEconomicSnapshot(saved)!;
    expect([normalized.release.published_at, normalized.release.published_date, economicSnapshotText(normalized).includes("publication time not stated")])
      .toEqual([null, "2026-08-28", true]);
  });

  it.each(["advance", "second", "third"] as const)("retains the %s GDP estimate separately from its prior-quarter and same-quarter comparison", (stage) => {
    // Alternative stage labels are synthetic geometry around the existing GDP
    // fixture, not claims that this value was observed in a fetched third release.
    const saved = snapshot("gdp"); saved.release.estimate_stage = stage;
    saved.release.title = `Synthetic GDP ${stage} estimate fixture`;
    if (stage === "advance") saved.release.readings[0].prior_estimate = null;
    if (stage === "third") saved.release.readings[0].prior_estimate!.estimate_stage = "second";
    const normalized = normalizeEconomicSnapshot(saved)!;
    expect([normalized.release.estimate_stage, normalized.release.readings[0].change_basis,
      normalized.release.readings[0].prior_period?.period_label, normalized.release.readings[0].prior_estimate?.period_label ?? null,
      investigationMarkdown(version(normalized), "saved").includes(JSON.stringify(version(normalized), null, 2))])
      .toEqual([stage, "annualized_qoq", "Q1 2026", stage === "advance" ? null : "Q2 2026", true]);
  });

  it("retains both policy endpoints and separately owned prior decision without filling an unstated effective date", () => {
    const saved = snapshot("fomc"), reading = saved.release.readings[0], text = economicSnapshotText(saved);
    expect([reading.value, reading.upper_value, saved.release.decision_date, saved.release.effective_date,
      reading.prior_period!.source_url, reading.prior_period!.published_at,
      text.includes("3.50–3.75%"), text.includes("Policy effective date: Not stated"), text.includes("not an observed effective rate")])
      .toEqual([3.5, 3.75, "2026-07-29", null, "https://www.federalreserve.gov/newsevents/pressreleases/monetary20260617a.htm", "2026-06-17T18:00:00Z", true, true, true]);
  });

  it("retains a source-stated effective date and a genuine zero lower policy bound in a synthetic variation", () => {
    const saved = snapshot("fomc"); saved.release.effective_date = "2026-07-30";
    saved.release.readings[0].value = 0; saved.release.readings[0].upper_value = 0.25;
    const text = economicSnapshotText(normalizeEconomicSnapshot(saved)!);
    expect([text.includes("0.00–0.25%"), text.includes("Policy decision date: 2026-07-29"), text.includes("Policy effective date: 2026-07-30")]).toEqual([true, true, true]);
  });

  it("keeps employment counts, revised and negative unrevised counts separate from unemployment rate levels", () => {
    const saved = snapshot("employment"), readings = saved.release.readings, text = economicSnapshotText(saved);
    expect([readings[0].value, readings[0].unit, readings[0].prior_period!.value, readings[0].prior_period_unrevised!.value,
      readings[1].value, readings[1].change_basis, text.includes("+162,000 jobs"), text.includes("-23,000 jobs"), text.includes("4.1%")])
      .toEqual([162000, "jobs", 21000, -23000, 4.1, "monthly_level", true, true, true]);
  });

  it("keeps an employment feed snapshot's unstated reference year and publication scope", () => {
    const saved = snapshot("employment", variant("employment_feed"));
    expect([saved.release.reference_period_label, saved.release.reference_period_start, saved.release.reference_period_end,
      saved.release.publication_basis, economicSnapshotText(saved).includes("feed timestamp is not the release announcement time")])
      .toEqual(["August (year not stated)", null, null, "feed_entry", true]);
  });

  it("retains claims revisions and fractional moving averages without changing counts into percentages", () => {
    const saved = snapshot("jobless_claims");
    const reading = saved.release.readings[1]; reading.value = 207250.25; reading.change_from_prior_period = -500.25;
    const normalized = normalizeEconomicSnapshot(saved)!, text = economicSnapshotText(normalized);
    expect([normalized.release.readings[0].prior_period!.value, normalized.release.readings[0].prior_period_unrevised!.value,
      text.includes("207,250.25"), text.includes("Published change from prior period: -500.25 claims")]).toEqual([204000, 203000, true, true]);
  });

  it.each(["retail_sales", "durable_goods", "housing_starts"] as const)("prints full native %s numbers with their original basis without additional scaling", (family) => {
    const saved = snapshot(family), reading = saved.release.readings[0], text = economicSnapshotText(saved);
    expect([text.includes(`Saved numeric value: ${reading.value} ${reading.unit}`), text.includes(`(${reading.change_basis})`),
      text.includes(reading.source_excerpt), text.includes("A publisher's current PDF")]).toEqual([true, true, true, true]);
  });

  it("retains a PCE zero and a deliberately unavailable CPI reading with its original reason", () => {
    const pce = snapshot("personal_income"), cpi = snapshot("cpi");
    cpi.release.readings[0].value = null; cpi.release.readings[0].reason = "Synthetic unavailable variation: conflicting published readings.";
    expect([pce.release.readings.find((reading) => reading.id === "core_pce_price_mom")!.value,
      normalizeEconomicSnapshot(cpi)?.release.readings[0].value, economicSnapshotText(cpi).includes(cpi.release.readings[0].reason)])
      .toEqual([0, null, true]);
  });
});

describe("economic ownership, failure and historical search boundaries", () => {
  it.each(["missing", "changed", "duplicate", "foreign-family"])("rejects a %s selected source instead of attaching a substituted response member", (fault) => {
    const data = response("ppi"), selected = structuredClone(data.releases[0]);
    if (fault === "missing") data.releases = [];
    if (fault === "changed") selected.readings[0].value = 999;
    if (fault === "duplicate") data.releases.push(structuredClone(selected));
    if (fault === "foreign-family") data.family = "cpi";
    expect(snapshotEconomicRelease(selected, data)).toBeNull();
  });

  it.each([
    ["reversed policy bounds", "fomc", (saved: EconomicSnapshot) => { saved.release.readings[0].upper_value = 3.25; }],
    ["missing policy endpoint", "fomc", (saved: EconomicSnapshot) => { saved.release.readings[0].upper_value = null; }],
    ["prior policy source without its clock", "fomc", (saved: EconomicSnapshot) => { saved.release.readings[0].prior_period!.published_at = null; }],
    ["effective date before decision", "fomc", (saved: EconomicSnapshot) => { saved.release.effective_date = "2026-07-28"; }],
    ["fractional payroll jobs", "employment", (saved: EconomicSnapshot) => { saved.release.readings[0].value = 1.5; }],
    ["annual PPI seasonal relabeling", "ppi", (saved: EconomicSnapshot) => { saved.release.readings[1].seasonal_adjustment = "seasonally_adjusted"; }],
    ["unknown survey clock replaced by retrieval", "michigan_sentiment", (saved: EconomicSnapshot) => { saved.release.published_at = saved.release.retrieved_at; }],
    ["dollars relabeled as a percentage", "retail_sales", (saved: EconomicSnapshot) => { saved.release.readings[0].unit = "percent"; }],
    ["housing pace relabeled as a monthly count", "housing_starts", (saved: EconomicSnapshot) => { saved.release.readings[0].change_basis = "monthly_total"; }],
    ["nonfinite source value", "gdp", (saved: EconomicSnapshot) => { saved.release.readings[0].value = Number.NaN; }],
    ["duplicate reading identity", "cpi", (saved: EconomicSnapshot) => { saved.release.readings.push(structuredClone(saved.release.readings[0])); }],
  ] as Array<[string, ReleaseFamily, (saved: EconomicSnapshot) => void]>)("rejects %s without coercing the original source", (_label, family, mutate) => {
    const saved = snapshot(family); mutate(saved); expect(normalizeEconomicSnapshot(saved)).toBeNull();
  });

  it("distinguishes economic, filing and synthetic sources while preserving the economic publisher under another company", () => {
    const economic = snapshot("ppi"); economic.provenance.is_synthetic = false;
    const pin = createResearchPin({ n: "F1", ticker: "MSFT", header: "Company filing fixture", value: 0, unit: "USD", evidence_span: { kind: "structured_fact", value: 0, unit: "USD" } }, () => null, false)!;
    const content = version(economic, { ticker: "AAPL" }).content;
    const economicOnly = investigationSourceMode(content);
    content.attachments.push({ id: "filed", stance: "supports", note: "My classification", snapshot: { kind: "pin", pin } });
    content.attachments.push(attachment(snapshot("michigan_sentiment"), "synthetic"));
    expect([economicOnly, investigationSourceMode(content), investigationSourceLabel(content), content.attachments[0].snapshot])
      .toEqual(["economic", "mixed", "Saved filing sources · Saved economic context · Demo / synthetic snapshots", { kind: "economic", economic }]);
  });

  it("finds an old economic source phrase and exports exactly that version after a new view removes it", () => {
    const first = version(snapshot("michigan_sentiment")), second = { ...first, id: "economic-v2", generation: 2, parentVersionIds: [first.id],
      content: { ...first.content, workingView: "Only the later explanation", attachments: [] } };
    const hits = searchInvestigations([first, second], "51.7 -6.3");
    const exported = investigationMarkdown(hits[0].record, "saved");
    expect([hits.map((hit) => [hit.record.id, hit.matchedField]), exported.includes(JSON.stringify(first, null, 2)), exported.includes("Only the later explanation")])
      .toEqual([[[first.id, "Economic release snapshot"]], true, false]);
  });

  it("finds a separately owned prior policy source's publication date in the original exact update", () => {
    const original = version(snapshot("fomc"));
    expect(searchInvestigations([original], "monetary20260617a.htm 2026-06-17T18:00:00Z").map((hit) => hit.record.id)).toEqual([original.id]);
  });

  it("exports captured freshness and source limitations without implying an archived publisher file or approved company conclusion", () => {
    const original = version(snapshot("ppi")); original.content.attachments[0].stance = "challenges";
    const exported = investigationMarkdown(original, "unconfirmed");
    expect([exported.includes("Opposing evidence"), exported.includes("client's judgment"), exported.includes("Current freshness has not been rechecked"),
      exported.includes("not an archive of the complete source document"), exported.includes("Save status unavailable"), exported.includes("not a verified filing answer")])
      .toEqual([true, true, true, true, true, true]);
  });

  it("preserves schema-one source records while a new economic update uses schema two", () => {
    const storage = memoryStorage(), original: InvestigationVersion = { ...version(snapshot("gdp")), schemaVersion: 1,
      content: { ...emptyInvestigationContent(), question: "Original question without an economic attachment" } };
    const raw = JSON.stringify(original); storage.setItem(INVESTIGATION_VERSION_PREFIX + original.id, raw);
    const store = createInvestigationStore(() => storage), draftId = store.getState().reviseVersion(original.id)!;
    store.getState().attachSnapshot(draftId, attachment(snapshot("gdp")));
    const saved = store.getState().saveUpdate(draftId);
    expect([saved.status, store.getState().versions[saved.versionId!].schemaVersion, storage.getItem(INVESTIGATION_VERSION_PREFIX + original.id)])
      .toEqual(["saved", 2, raw]);
  });

  it("leaves unsupported schema bytes untouched while retaining unrelated complete economic updates", () => {
    const storage = memoryStorage(), unknown = JSON.stringify({ ...version(snapshot("ppi")), schemaVersion: 99 });
    storage.setItem(INVESTIGATION_VERSION_PREFIX + "economic-v1", unknown);
    const valid = version(snapshot("gdp"), { id: "other-version", investigationId: "other-investigation" });
    storage.setItem(INVESTIGATION_VERSION_PREFIX + valid.id, JSON.stringify(valid));
    const restored = createInvestigationStore(() => storage).getState();
    expect([storage.getItem(INVESTIGATION_VERSION_PREFIX + "economic-v1"), restored.versions[valid.id], restored.issues.length > 0])
      .toEqual([unknown, valid, true]);
  });

  it("rejects economic sources in schema one rather than quietly changing its original contract", () => {
    expect(normalizeInvestigationVersion({ ...version(snapshot("gdp")), schemaVersion: 1 })).toBeNull();
  });

  it("keeps a failed economic update exportable and retries the same identity without losing later edits", () => {
    const memory = memoryStorage(); let fail = false;
    const storage: Storage = { ...memory, get length() { return memory.length; }, setItem: (key, value) => {
      if (fail && key.startsWith(INVESTIGATION_VERSION_PREFIX)) throw new Error("quota"); memory.setItem(key, value);
    } };
    const store = createInvestigationStore(() => storage), draft = store.getState().createInvestigation("MSFT", { attachments: [attachment(snapshot("ppi"))] })!;
    fail = true; const pending = store.getState().saveUpdate(draft), original = structuredClone(store.getState().versions[pending.versionId!]);
    store.getState().updateDraft(draft, { workingView: "Later draft edit after failed save" });
    const pendingExport = investigationMarkdown(original, store.getState().persistence[original.id]);
    fail = false; store.getState().retryPersistence();
    expect([pending.status, pendingExport.includes("Unsaved work in this tab"), store.getState().versions[original.id],
      store.getState().drafts[draft].content.workingView, store.getState().persistence[original.id]])
      .toEqual(["unsaved", true, original, "Later draft edit after failed save", "saved"]);
  });

  it("rejects an oversized economic attachment without shortening or replacing the existing source", () => {
    const storage = memoryStorage(), store = createInvestigationStore(() => storage), original = attachment(snapshot("ppi"));
    const draft = store.getState().createInvestigation("MSFT", { attachments: [original] })!;
    const oversized = snapshot("gdp"); oversized.release.readings[0].source_excerpt = "x".repeat(4_000_001);
    expect([store.getState().attachSnapshot(draft, attachment(oversized, "oversized")), store.getState().drafts[draft].content.attachments])
      .toEqual([false, [original]]);
  });
});
