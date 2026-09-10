import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CalendarOut, EarningsEvent, EconomicEvent } from "../src/features/calendar/models";
import type { EconomicReleasesOut, ReleaseFamily } from "../src/features/economic-releases/models";
import type { ReportedEarningsEvent, ReportedEarningsOut } from "../src/features/reported-earnings/models";
import { associateCalendarPublication, calendarPreparationText, calendarPublicationProblem, createCalendarPreparation, createCalendarQuestion,
  normalizeCalendarPreparations, recordCalendarScheduleObservation, type CalendarPreparation } from "../src/features/research/calendarPreparation";
import { calendarReleaseFamily, normalizeCalendarEventSnapshot, normalizeReportedPublicationSnapshot,
  snapshotCalendarEvent, snapshotReportedPublication, type CalendarEventSnapshot, type ReportedPublicationSnapshot } from "../src/features/research/calendarSnapshot";
import { snapshotEconomicRelease } from "../src/features/research/economicSnapshot";
import { investigationMarkdown } from "../src/features/research/investigationExport";
import { emptyInvestigationContent, investigationSourceMode, type InvestigationAttachment, type InvestigationVersion } from "../src/features/research/investigationModels";
import { searchInvestigations } from "../src/features/research/investigationSearch";
import { createInvestigationStore, INVESTIGATION_VERSION_PREFIX } from "../src/features/research/investigationStore";
import { createInvestigationBackup, parseInvestigationBackup } from "../src/features/research/investigationTransfer";
import { createResearchPin } from "../src/features/research/store";
import economicFixtures from "./fixtures/economic-investigation-responses.json";

const NOW = "2026-09-08T04:00:00.000Z";
const source = { ticker: "TSLA", company: "Tesla, Inc.", cik: 1318605, accession: "0001628280-26-046717", form: "8-K", filing_date: "2026-07-02",
  report_date: "2026-06-30", document_id: 10, filename: "ex99.htm", doc_type: "ex99", source_url: "https://www.sec.gov/Archives/edgar/data/1318605/000162828026046717/ex99.htm" };

function earnings(patch: Partial<EarningsEvent> = {}): EarningsEvent {
  return { id: "announced-tsla", ticker: "TSLA", company: "Tesla, Inc.", date: "2026-07-22", time: "Time unannounced", fiscal_period: "Q2", status: "confirmed",
    context_period: null, revenue_b: null, revenue_yoy: null, eps: null, growth_streak: null, new_risks: null, expected_filings: null,
    source_url: source.source_url, source_name: "SEC company announcement", retrieved_at: NOW, data_note: "Original date context.",
    announcement: { source_kind: "indexed_sec", source, chunk_id: 102, source_excerpt: "Tesla will report second quarter results on July 22, 2026. Its conference call begins at 5:30 p.m. Eastern.",
      source_sha256: "a".repeat(64), release_date: "2026-07-22", release_session: "Time unannounced", fiscal_period: "Q2", checked_at: NOW, date_note: "Call time does not establish release time." },
    provider_estimate: { date: "2026-07-20", date_end: "2026-07-21", source_url: "https://finance.yahoo.com/quote/TSLA/", source_name: "Provider estimate", retrieved_at: NOW }, ...patch };
}
function economic(family: "ppi" | "employment" | "michigan_sentiment" | "fomc" = "ppi", patch: Partial<EconomicEvent> = {}): EconomicEvent {
  const identity = { ppi: ["Producer Price Index", "BLS", "inflation"], employment: ["Employment Situation", "BLS", "employment"],
    michigan_sentiment: ["Consumer sentiment", "University of Michigan", "consumer_sentiment"], fomc: ["FOMC Meeting", "Federal Reserve", "interest_rates"] }[family];
  return { id: `scheduled-${family}`, date: "2026-09-17", time: family === "michigan_sentiment" ? null : "08:30", title: identity[0], agency: identity[1],
    importance: "high", importance_basis: "editorial", previous: null, previous_reason: "No verified previous schedule reading.", actual: null,
    actual_reason: "Schedule is not a publication.", description: "Prepare separate questions using the original source context.", topic: identity[2], exposed_tickers: [],
    source_url: family === "michigan_sentiment" ? "https://www.sca.isr.umich.edu/" : family === "fomc" ? "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm" : "https://www.bls.gov/schedule/2026/home.htm",
    source_name: identity[1], retrieved_at: NOW, ...patch };
}
function scheduleSnapshot(event: EarningsEvent | EconomicEvent = earnings(), kind: "earnings" | "economic" = "earnings"): CalendarEventSnapshot {
  const provenance: Omit<CalendarOut, "earnings" | "economic"> = { source: "Synthetic retained schedule acceptance", availability: "healthy", is_synthetic: true,
    message: "Synthetic context, not a newly verified schedule.", as_of: "2026-09-07", timezone: "America/New_York", coverage_start: "2026-07-01", coverage_end: "2026-12-31",
    feeds: [{ id: "original-feed", name: "Retained provider", source_url: "https://www.sec.gov/", availability: "healthy", event_count: 1, checked_at: NOW, message: "Original capture scope." }] };
  return { schemaVersion: 1, id: `snapshot-${event.id}`, savedAt: NOW, kind, event, provenance } as CalendarEventSnapshot;
}
function reported(patch: Partial<ReportedEarningsEvent> = {}): ReportedPublicationSnapshot {
  const event: ReportedEarningsEvent = { id: "reported-tsla", ticker: "TSLA", company: "Tesla, Inc.", title: "Tesla second quarter results", date: "2026-07-22", date_basis: "release_date",
    release_date: "2026-07-22", filing_date: "2026-07-23", fiscal_period: "Second quarter 2026", release_time: null,
    source: { ...source, accession: "0001628280-26-047000", filing_date: "2026-07-23", document_id: 20,
      source_url: "https://www.sec.gov/Archives/edgar/data/1318605/000162828026047000/ex99.htm" },
    chunk_id: 202, source_excerpt: "July 22, 2026 — Tesla reports financial results for the second quarter ended June 30, 2026.",
    date_note: "The printed release date is separate from its SEC filing date; release time unverified.", can_read: true, ...patch };
  const provenance: Omit<ReportedEarningsOut, "events"> = { tickers: [event.ticker], source: "SEC indexed earnings exhibits", is_synthetic: true, availability: "healthy",
    checked_at: NOW, coverage_note: "Bounded retained fixture, not full exhibit text.", message: "Dates retain their original source meaning.", missing_tickers: [], more_available: true };
  return { schemaVersion: 1, id: `publication-${event.id}`, savedAt: NOW, event, provenance };
}
function economicPublication(family: ReleaseFamily = "ppi") {
  const data = structuredClone(economicFixtures.responses[family]) as unknown as EconomicReleasesOut;
  return snapshotEconomicRelease(data.releases[0], data)!;
}
function priorEvidence(): InvestigationAttachment {
  const pin = createResearchPin({ n: "F1", ticker: "TSLA", header: "Original revenue source", snippet: "Original revenue was zero.", value: 0, unit: "USD",
    evidence_span: { kind: "structured_fact", value: 0, unit: "USD" } }, () => null, true)!;
  return { id: "prior-source", stance: "context", note: "My prior evidence, not a forecast.", snapshot: { kind: "pin", pin } };
}
function preparation(snapshot = scheduleSnapshot()): CalendarPreparation {
  const result = createCalendarPreparation(snapshot, "Preparation-only-onyx: which definition should I check?");
  result.questions.push(createCalendarQuestion("Which uncertainty remains after the publication?"));
  result.questions[0].expectation = "My expectation remains unverified.";
  return result;
}
function memoryStorage() {
  const values = new Map<string, string>();
  const storage: Storage = { get length() { return values.size; }, key: (index) => [...values.keys()][index] ?? null,
    getItem: (key) => values.get(key) ?? null, setItem: (key, raw) => { values.set(key, raw); }, removeItem: (key) => { values.delete(key); }, clear: () => { values.clear(); } };
  return { storage, values };
}
function reviewed(prepared: CalendarPreparation, family?: ReleaseFamily) {
  const next = associateCalendarPublication(prepared, family ? { kind: "economic", economic: economicPublication(family) } : { kind: "earnings", reported: reported() },
    "My explicit association; correspondence is not independently verified.")!;
  next.questions = structuredClone(next.questions);
  Object.assign(next.questions[0], { reviewStatus: "partly_addressed", review: "The selected source addresses scope but leaves comparability uncertain.",
    remaining: "Check the next source's definition.", publicationIds: [next.publications[0].id] });
  return next;
}

beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(NOW); });
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

describe("independent calendar preparation source meaning", () => {
  it("retains the entire confirmed event, separate provider estimate, source excerpt and unknown release session", () => {
    const original = scheduleSnapshot();
    expect(normalizeCalendarEventSnapshot(original)).toStrictEqual(original);
  });
  it("retains the entire reported exhibit without substituting filing date, period end or call time", () => {
    const original = reported();
    expect(normalizeReportedPublicationSnapshot(original)).toStrictEqual(original);
  });
  it("copies only the selected calendar event while retaining source coverage and extra confirmation metadata", () => {
    const original = scheduleSnapshot(), event = original.event as EarningsEvent;
    const provenance = structuredClone(original.provenance);
    Object.assign(provenance.feeds![0], { confirmation_conflicts: ["TSLA"], original_policy: { period: "Not verified" } });
    const data: CalendarOut = { ...provenance, earnings: [event, earnings({ id: "unselected-event" })], economic: [] };
    const saved = snapshotCalendarEvent("earnings", event, data)!;
    expect([saved.event, saved.provenance, "earnings" in saved.provenance, "economic" in saved.provenance]).toEqual([event, provenance, false, false]);
  });
  it.each(["changed-selection", "duplicate-id"] as const)("rejects %s when capturing a source member from a calendar or reported response", (mode) => {
    const original = scheduleSnapshot(), event = original.event as EarningsEvent, publication = reported();
    const selected = structuredClone(event), selectedPublication = structuredClone(publication.event);
    const data: CalendarOut = { ...original.provenance, earnings: [event], economic: [] };
    const response: ReportedEarningsOut = { ...publication.provenance, events: [publication.event] };
    if (mode === "changed-selection") { selected.date = "2026-08-01"; selectedPublication.source_excerpt = "Different selected source text."; }
    else { data.earnings.push(structuredClone(event)); response.events.push(structuredClone(publication.event)); }
    expect([snapshotCalendarEvent("earnings", selected, data), snapshotReportedPublication(selectedPublication, response)]).toEqual([null, null]);
  });
  it.each(["calendar", "reported"] as const)("rejects a %s response with a provenance accessor before evaluating it", (kind) => {
    const original = scheduleSnapshot(), publication = reported();
    const data = kind === "calendar" ? { ...original.provenance, earnings: [original.event], economic: [] } : { ...publication.provenance, events: [publication.event] };
    let reads = 0;
    Object.defineProperty(data, "message", { enumerable: true, get: () => { reads += 1; return "Computed source provenance"; } });
    const saved = kind === "calendar" ? snapshotCalendarEvent("earnings", original.event, data as CalendarOut) : snapshotReportedPublication(publication.event, data as ReportedEarningsOut);
    expect([saved, reads]).toEqual([null, 0]);
  });
  it("preserves mixed schedule/publication source flags without treating demo publication as a verified event match", () => {
    const original = scheduleSnapshot(); original.provenance.is_synthetic = false;
    const prepared = reviewed(preparation(original));
    const content = { ...emptyInvestigationContent(), calendarPreparations: [prepared] };
    expect([investigationSourceMode(content), prepared.event.provenance.is_synthetic, prepared.publications[0].snapshot.kind === "earnings" && prepared.publications[0].snapshot.reported.provenance.is_synthetic,
      calendarPreparationText(prepared).includes("event-publication correspondence is not verified")]).toEqual(["mixed", false, true, true]);
  });
  it("captures original questions independently of later caller-owned schedule edits", () => {
    const snapshot = scheduleSnapshot(), expected = structuredClone(snapshot), saved = preparation(snapshot);
    snapshot.event.date = "2026-12-31";
    expect([saved.event, saved.questions.map((question) => question.reviewStatus), new Set(saved.questions.map((question) => question.id)).size])
      .toEqual([expected, ["open", "open"], 2]);
  });
  it("preserves a changed date as another personal observation and leaves the original schedule intact", () => {
    const original = preparation(), later = scheduleSnapshot(earnings({ id: "replacement-provider-id", date: "2026-07-24", announcement: null, status: "expected", time: "After close" }));
    const updated = recordCalendarScheduleObservation(original, later, "The provider now shows another date; I have not verified cancellation.")!;
    expect([updated.event, updated.scheduleObservations[0].snapshot, normalizeCalendarPreparations([updated], [])])
      .toEqual([original.event, later, [updated]]);
  });
  it("keeps an economic schedule's publisher separate from the company that owns the research question", () => {
    const original = preparation(scheduleSnapshot(economic(), "economic"));
    const associated = reviewed(original, "ppi");
    expect([normalizeCalendarPreparations([associated], []), associated.event.kind === "economic" && associated.event.event.agency,
      associated.publications[0].association]).toEqual([[associated], "BLS", "client_association"]);
  });
  it("preserves Michigan's unknown publication date and clock despite its scheduled date and retrieval timestamp", () => {
    const prepared = reviewed(preparation(scheduleSnapshot(economic("michigan_sentiment"), "economic")), "michigan_sentiment");
    const snapshot = prepared.publications[0].snapshot;
    expect([normalizeCalendarPreparations([prepared], []), snapshot.kind === "economic" && snapshot.economic.release.published_at,
      snapshot.kind === "economic" && snapshot.economic.release.published_date, calendarPreparationText(prepared).includes("Publication date/time not stated")])
      .toEqual([[prepared], null, null, true]);
  });
  it("retains explicit filing-date fallback as a personal association with no inferred release day", () => {
    const original = preparation(scheduleSnapshot(earnings({ announcement: null, status: "expected", fiscal_period: "Period unverified", date_end: "2026-07-25" })));
    const publication = reported({ date: "2026-07-23", date_basis: "filing_date", release_date: null, fiscal_period: null, source_excerpt: "Tesla reports results; no printed publication date is retained." });
    const linked = associateCalendarPublication(original, { kind: "earnings", reported: publication }, "My possible association; publication date and period remain uncertain.")!;
    expect([normalizeCalendarPreparations([linked], []), linked.publications[0].association, linked.publications[0].snapshot]).toEqual([[linked], "client_association", { kind: "earnings", reported: publication }]);
  });
  it.each(["wrong-issuer", "wrong-kind", "wrong-family", "minutes"] as const)("does not allow %s to become a publication association", (mode) => {
    let prepared = preparation();
    if (mode === "wrong-issuer") expect(calendarPublicationProblem(prepared, { kind: "earnings", reported: reported({ ticker: "AAPL" }) })).not.toBeNull();
    if (mode === "wrong-kind") expect(associateCalendarPublication(prepared, { kind: "economic", economic: economicPublication() }, "Review this release.")).toBeNull();
    if (mode === "wrong-family") {
      prepared = preparation(scheduleSnapshot(economic(), "economic"));
      expect(associateCalendarPublication(prepared, { kind: "economic", economic: economicPublication("employment") }, "Review this source.")).toBeNull();
    }
    if (mode === "minutes") {
      prepared = preparation(scheduleSnapshot(economic("fomc", { title: "FOMC Meeting minutes" }), "economic"));
      expect([calendarReleaseFamily(prepared.event), associateCalendarPublication(prepared, { kind: "economic", economic: economicPublication("fomc") }, "Review this statement.")]).toEqual([null, null]);
    }
  });
  it.each(["agency", "topic", "family"] as const)("rejects a later schedule observation with a different %s", (field) => {
    const prepared = preparation(scheduleSnapshot(economic(), "economic"));
    const event = economic();
    if (field === "agency") event.agency = "Census";
    if (field === "topic") event.topic = "housing";
    if (field === "family") event.title = "Employment Situation";
    expect(recordCalendarScheduleObservation(prepared, scheduleSnapshot(event, "economic"), "Changed source.")).toBeNull();
  });
  it("keeps unsupported economic preparation useful through separately selected evidence without inventing a publication family", () => {
    const prepared = preparation(scheduleSnapshot(economic("ppi", { agency: "Unconnected publisher", title: "Unsupported survey", topic: "unknown" }), "economic"));
    const evidence = priorEvidence();
    Object.assign(prepared.questions[0], { reviewStatus: "partly_addressed", review: "Separate filing evidence helps with one part.", remaining: "No matching publication source is connected.", evidenceAttachmentIds: [evidence.id] });
    expect([calendarReleaseFamily(prepared.event), normalizeCalendarPreparations([prepared], [evidence]), prepared.publications]).toEqual([null, [prepared], []]);
  });
});

describe("independent question and version references", () => {
  it.each(["blank-question", "blank-review", "no-source", "partial-without-remaining", "dangling-publication", "dangling-evidence", "duplicate-question", "verified-association"] as const)("rejects %s without marking unsupported work addressed", (mode) => {
    const prepared = reviewed(preparation());
    if (mode === "blank-question") prepared.questions[0].text = " ";
    if (mode === "blank-review") prepared.questions[0].review = " ";
    if (mode === "no-source") prepared.questions[0].publicationIds = [];
    if (mode === "partial-without-remaining") prepared.questions[0].remaining = "";
    if (mode === "dangling-publication") prepared.questions[0].publicationIds = ["another-preparation-publication"];
    if (mode === "dangling-evidence") prepared.questions[0].evidenceAttachmentIds = ["missing-attachment"];
    if (mode === "duplicate-question") prepared.questions[1].id = prepared.questions[0].id;
    if (mode === "verified-association") Object.assign(prepared.publications[0], { association: "verified_event_match" });
    expect(normalizeCalendarPreparations([prepared], [])).toBeNull();
  });
  it.each(["publication", "observation"] as const)("rejects an impossible calendar date in a %s review timestamp", (kind) => {
    let prepared = reviewed(preparation());
    if (kind === "publication") prepared.publications[0].selectedAt = "2026-02-30T12:00:00Z";
    else {
      prepared = recordCalendarScheduleObservation(prepared, scheduleSnapshot(), "I selected this later observation.")!;
      prepared.scheduleObservations[0].notedAt = "2026-02-30T12:00:00Z";
    }
    expect(normalizeCalendarPreparations([prepared], [])).toBeNull();
  });
  it("keeps a publication reference scoped to its own preparation even when another preparation contains that ID", () => {
    const first = reviewed(preparation()), second = reviewed(preparation());
    first.questions[0].publicationIds = [second.publications[0].id];
    expect(normalizeCalendarPreparations([first, second], [])).toBeNull();
  });
  it("preserves stable question identities and exact source links through question reordering", () => {
    const prepared = reviewed(preparation()), original = structuredClone(prepared.questions);
    prepared.questions.reverse();
    expect(normalizeCalendarPreparations([prepared], [])?.[0].questions).toEqual([...original].reverse());
  });
  it("requires an explicit explanation before attaching a publication or later schedule observation", () => {
    const prepared = preparation();
    expect([associateCalendarPublication(prepared, { kind: "earnings", reported: reported() }, " "), recordCalendarScheduleObservation(prepared, scheduleSnapshot(), " ")]).toEqual([null, null]);
  });
  it.each(["array-extra", "symbol", "accessor", "unknown-field", "non-finite"] as const)("rejects %s without dropping supplied preparation data", (mode) => {
    const prepared = preparation();
    if (mode === "array-extra") Object.assign(prepared.questions, { privateInstruction: "Must not disappear" });
    if (mode === "symbol") Object.assign(prepared, { [Symbol("private")]: "Retain this" });
    if (mode === "accessor") Object.defineProperty(prepared.questions[0], "text", { enumerable: true, get: () => "Computed question" });
    if (mode === "unknown-field") Object.assign(prepared.questions[0], { approved: true });
    if (mode === "non-finite") Object.assign(prepared.event.event, { original_value: Infinity });
    expect(normalizeCalendarPreparations([prepared], [])).toBeNull();
  });
});

describe("independent complete calendar investigation continuity", () => {
  it.each(["confirmed-earnings", "estimated-earnings", "economic-revisions", "unknown-publication"] as const)("preserves the complete %s preparation and follow-through after missing schedules, changed latest sources, reload and backup recovery", (journey) => {
    const macro = journey === "economic-revisions" || journey === "unknown-publication";
    const family = journey === "unknown-publication" ? "michigan_sentiment" : "ppi";
    const snapshot = macro ? scheduleSnapshot(economic(family), "economic") : scheduleSnapshot(earnings(journey === "estimated-earnings" ? { status: "expected", announcement: null, date_end: "2026-07-25", fiscal_period: "Unverified period" } : {}));
    const prepared = preparation(snapshot), prior = priorEvidence();
    prepared.questions[0].priorAttachmentIds = [prior.id];
    const memory = memoryStorage(), store = createInvestigationStore(() => memory.storage);
    const draftId = store.getState().createInvestigation(macro ? "AAPL" : "TSLA", { title: `Calendar ${journey}`, question: "My company research question", attachments: [prior], calendarPreparations: [prepared] })!;
    const firstId = store.getState().saveUpdate(draftId).versionId!;
    const original = structuredClone(store.getState().versions[firstId]), originalBytes = memory.storage.getItem(INVESTIGATION_VERSION_PREFIX + firstId);
    const followed = reviewed(prepared, macro ? family : undefined);
    // No current calendar row or query cache is needed to keep this record.
    snapshot.event.date = "2027-01-01";
    store.getState().updateDraft(draftId, { calendarPreparations: [followed], workingView: "Later review-only-sapphire conclusion." });
    const secondId = store.getState().saveUpdate(draftId).versionId!;
    const second = structuredClone(store.getState().versions[secondId]);
    const backup = createInvestigationBackup(store.getState(), [original.investigationId]);
    memory.storage.clear();
    const fresh = createInvestigationStore(() => memory.storage);
    const restore = fresh.getState().restoreBackup(fresh.getState().previewRestore(parseInvestigationBackup(JSON.stringify(backup)), [original.investigationId]));
    const hit = searchInvestigations([fresh.getState().versions[firstId]], "Preparation-only-onyx")[0];
    expect([original.schemaVersion, restore.status, fresh.getState().versions[firstId], fresh.getState().versions[secondId], hit.record.id,
      investigationMarkdown(hit.record, "saved").includes(JSON.stringify(original, null, 2)), originalBytes,
      Boolean(fresh.getState().reviseVersion(secondId))])
      .toEqual([3, "restored", original, second, firstId, true, JSON.stringify(original), true]);
  });
  it("retains old schema1 and schema2 bytes while adding calendar preparation only to the new schema3 descendant", () => {
    const memory = memoryStorage();
    const legacy: InvestigationVersion = { schemaVersion: 1, id: "legacy-v1", investigationId: "legacy-investigation", ticker: "TSLA", createdAt: NOW, parentVersionIds: [], generation: 1, content: emptyInvestigationContent() };
    const second: InvestigationVersion = { ...structuredClone(legacy), schemaVersion: 2, id: "legacy-v2", generation: 2, parentVersionIds: [legacy.id] };
    const old = [legacy, second].map((record) => [INVESTIGATION_VERSION_PREFIX + record.id, JSON.stringify(record)] as const);
    old.forEach(([key, raw]) => memory.storage.setItem(key, raw));
    const store = createInvestigationStore(() => memory.storage), draftId = store.getState().reviseVersion(second.id)!;
    store.getState().updateDraft(draftId, { calendarPreparations: [preparation()] });
    const saved = store.getState().saveUpdate(draftId);
    expect([saved.status, store.getState().versions[saved.versionId!].schemaVersion, old.map(([key]) => memory.storage.getItem(key))])
      .toEqual(["saved", 3, old.map(([, raw]) => raw)]);
  });
  it.each(["event", "publication", "observation"] as const)("refuses replacement of an existing %s snapshot under its original identity", (kind) => {
    let prepared = reviewed(preparation());
    prepared = recordCalendarScheduleObservation(prepared, scheduleSnapshot(earnings({ id: "later-date", announcement: null, status: "expected", date: "2026-07-24" })), "I selected this later observation.")!;
    const memory = memoryStorage(), store = createInvestigationStore(() => memory.storage), draftId = store.getState().createInvestigation("TSLA", { calendarPreparations: [prepared] })!;
    const changed = structuredClone(prepared);
    if (kind === "event") changed.event.provenance.message = "Replaced original event source context.";
    if (kind === "publication" && changed.publications[0].snapshot.kind === "earnings") changed.publications[0].snapshot.reported.event.source_excerpt = "Different excerpt under the same snapshot identity.";
    if (kind === "observation") changed.scheduleObservations[0].snapshot.provenance.message = "Different observation under its original identity.";
    expect([store.getState().updateDraft(draftId, { calendarPreparations: [changed] }), store.getState().drafts[draftId].content.calendarPreparations]).toEqual([false, [prepared]]);
  });
  it("does not retarget a question's source link by replacing an attachment snapshot under the same identity", () => {
    const prepared = preparation(), evidence = priorEvidence();
    prepared.questions[0].priorAttachmentIds = [evidence.id];
    const memory = memoryStorage(), store = createInvestigationStore(() => memory.storage), draftId = store.getState().createInvestigation("TSLA", { attachments: [evidence], calendarPreparations: [prepared] })!;
    const changed = structuredClone(evidence);
    if (changed.snapshot.kind === "pin") changed.snapshot.pin.savedAt = "2026-09-09T04:00:00.000Z";
    expect([store.getState().updateDraft(draftId, { attachments: [changed] }), store.getState().drafts[draftId].content.attachments]).toEqual([false, [evidence]]);
  });
  it("refuses removal of a linked attachment until the same draft explicitly removes its question references", () => {
    const prepared = preparation(), evidence = priorEvidence();
    prepared.questions[0].priorAttachmentIds = [evidence.id];
    const memory = memoryStorage(), store = createInvestigationStore(() => memory.storage), draftId = store.getState().createInvestigation("TSLA", { attachments: [evidence], calendarPreparations: [prepared] })!;
    const refused = store.getState().removeAttachment(draftId, evidence.id);
    const unlinked = structuredClone(prepared); unlinked.questions[0].priorAttachmentIds = [];
    const removed = store.getState().updateDraft(draftId, { attachments: [], calendarPreparations: [unlinked] });
    expect([refused, removed, store.getState().drafts[draftId].content.attachments]).toEqual([false, true, []]);
  });
  it("preserves the exact failed follow-through update for retry while later question edits remain separate", () => {
    const memory = memoryStorage(), store = createInvestigationStore(() => memory.storage), prepared = reviewed(preparation());
    const draftId = store.getState().createInvestigation("TSLA", { calendarPreparations: [prepared] })!;
    const set = memory.storage.setItem;
    memory.storage.setItem = () => { throw new Error("QuotaExceededError"); };
    const failed = store.getState().saveUpdate(draftId), pending = structuredClone(store.getState().versions[failed.versionId!]);
    const later = structuredClone(prepared); later.questions[1].text = "Later private question while save is pending.";
    store.getState().updateDraft(draftId, { calendarPreparations: [later] });
    memory.storage.setItem = set;
    store.getState().retryPersistence();
    expect([failed.status, store.getState().versions[failed.versionId!], store.getState().persistence[failed.versionId!], store.getState().drafts[draftId].content.calendarPreparations])
      .toEqual(["unsaved", pending, "saved", [later]]);
  });
  it("keeps two concurrent follow-through views and their original question evidence instead of choosing the newer clock", () => {
    const memory = memoryStorage(), firstStore = createInvestigationStore(() => memory.storage), prepared = preparation();
    const draftId = firstStore.getState().createInvestigation("TSLA", { calendarPreparations: [prepared] })!;
    const firstId = firstStore.getState().saveUpdate(draftId).versionId!;
    const secondStore = createInvestigationStore(() => memory.storage), left = firstStore.getState().reviseVersion(firstId)!, right = secondStore.getState().reviseVersion(firstId)!;
    firstStore.getState().updateDraft(left, { calendarPreparations: [reviewed(prepared)] });
    const saved = firstStore.getState().saveUpdate(left);
    const other = structuredClone(prepared); other.questions[0].remaining = "My separate unresolved interpretation.";
    secondStore.getState().updateDraft(right, { calendarPreparations: [other] });
    const conflicted = secondStore.getState().saveUpdate(right);
    expect([saved.status, conflicted.status, secondStore.getState().drafts[right].content.calendarPreparations, secondStore.getState().versions[firstId].content.calendarPreparations])
      .toEqual(["saved", "conflict", [other], [prepared]]);
  });
});
