import { beforeEach, describe, expect, it, vi } from "vitest";
import { createInvestigationStore, INVESTIGATION_DRAFT_PREFIX, INVESTIGATION_VERSION_PREFIX } from "../src/features/research/investigationStore";
import { emptyInvestigationContent, investigationViews, investigationSourceMode, normalizeInvestigationVersion, type InvestigationVersion, type InvestigationAttachment } from "../src/features/research/investigationModels";
import { createResearchPin, createResearchStore } from "../src/features/research/store";
import type { SavedAnswer } from "../src/features/research/answerSnapshot";
import { snapshotEconomicRelease } from "../src/features/research/economicSnapshot";
import type { EconomicReleasesOut } from "../src/features/economic-releases/models";
import economicFixtures from "./fixtures/economic-investigation-responses.json";

function memoryStorage(): Storage {
  const values = new Map<string, string>();
  return { get length() { return values.size; }, key: (index) => [...values.keys()][index] ?? null,
    getItem: (key) => values.get(key) ?? null, setItem: (key, value) => { values.set(key, value); },
    removeItem: (key) => { values.delete(key); }, clear: () => { values.clear(); } };
}
const attachment = (id = "attachment-one", synthetic = false): InvestigationAttachment => ({ id, stance: "context", note: "My reading", snapshot: { kind: "pin", pin: createResearchPin({ n: "F1", ticker: "MSFT", header: "Revenue", snippet: "Source text", value: 10, unit: "USD", evidence_span: { kind: "structured_fact", value: 10, unit: "USD" } }, () => null, synthetic)! } });
const answer = (): SavedAnswer => ({ id: "answer-snapshot", answerId: "answer-source", queryId: 1, ticker: "MSFT", requestTicker: "MSFT", tickers: ["MSFT"],
  savedAt: "2026-09-08T12:00:00Z", question: "What changed?", text: "The evidence is conflicting [F1].", trustLine: "Inspect the source limitation", route: "general",
  isSynthetic: false, sourceScope: null, limitations: ["Conflicting source values"], report: null, reportPresentation: null,
  references: [{ citation: { n: "F1", ticker: "MSFT", value: 10, unit: "USD", evidence_span: { kind: "structured_fact", value: 11, unit: "USD" } }, note: "Conflicting values retained" }] });
beforeEach(() => { vi.restoreAllMocks(); localStorage.clear(); });
const economicAttachment = (): InvestigationAttachment => {
  const data = economicFixtures.responses.ppi as unknown as EconomicReleasesOut;
  return { id: "economic-attachment", stance: "context", note: "My economic context", snapshot: { kind: "economic", economic: snapshotEconomicRelease(data.releases[0], data)! } };
};

describe("versioned investigation persistence", () => {
  it("keeps original schema-one bytes immutable while resuming and revising into schema two", () => {
    const storage = memoryStorage(), creator = createInvestigationStore(() => storage);
    const originalDraft = creator.getState().createInvestigation("MSFT", { attachments: [attachment()] })!;
    const originalVersion = creator.getState().saveUpdate(originalDraft).versionId!;
    const draftKey = INVESTIGATION_DRAFT_PREFIX + originalDraft, versionKey = INVESTIGATION_VERSION_PREFIX + originalVersion;
    const legacyDraft = JSON.parse(storage.getItem(draftKey)!), legacyVersion = JSON.parse(storage.getItem(versionKey)!);
    legacyDraft.schemaVersion = 1; legacyVersion.schemaVersion = 1;
    const draftRaw = JSON.stringify(legacyDraft), versionRaw = JSON.stringify(legacyVersion);
    storage.setItem(draftKey, draftRaw); storage.setItem(versionKey, versionRaw);
    const reader = createInvestigationStore(() => storage), resumed = reader.getState().resumeDraft(originalDraft)!;
    reader.getState().attachSnapshot(resumed, economicAttachment());
    const nextVersion = reader.getState().saveUpdate(resumed).versionId!;
    const reload = createInvestigationStore(() => storage).getState();
    expect([storage.getItem(draftKey), storage.getItem(versionKey), reload.drafts[resumed].schemaVersion,
      reload.versions[nextVersion].schemaVersion, reload.versions[nextVersion].parentVersionIds,
      reload.versions[originalVersion].content.attachments.length]).toEqual([draftRaw, versionRaw, 2, 2, [originalVersion], 1]);
  });
  it("leaves an economic attachment in an invalid legacy envelope untouched and recoverable", () => {
    const storage = memoryStorage(), creator = createInvestigationStore(() => storage);
    const draft = creator.getState().createInvestigation("MSFT", { attachments: [economicAttachment()] })!;
    const id = creator.getState().saveUpdate(draft).versionId!, key = INVESTIGATION_VERSION_PREFIX + id;
    const record = JSON.parse(storage.getItem(key)!); record.schemaVersion = 1;
    const raw = JSON.stringify(record); storage.setItem(key, raw);
    const reader = createInvestigationStore(() => storage); reader.getState().retryPersistence();
    expect([storage.getItem(key), reader.getState().versions[id], reader.getState().issues.length > 0]).toEqual([raw, undefined, true]);
  });
  it("retries one failed economic update without changing its original vintage or later draft edits", () => {
    const storage = memoryStorage(), store = createInvestigationStore(() => storage);
    const source = economicAttachment(), draft = store.getState().createInvestigation("MSFT", { attachments: [source] })!;
    const setter = storage.setItem.bind(storage);
    vi.spyOn(storage, "setItem").mockImplementation((key, value) => { if (key.startsWith(INVESTIGATION_VERSION_PREFIX)) throw new Error("Quota"); setter(key, value); });
    const pending = store.getState().saveUpdate(draft), original = JSON.stringify(store.getState().versions[pending.versionId!]);
    store.getState().updateDraft(draft, { workingView: "Later view", attachments: [] });
    vi.restoreAllMocks(); store.getState().retryPersistence(); store.getState().retryPersistence();
    expect([pending.status, JSON.stringify(store.getState().versions[pending.versionId!]), Object.keys(store.getState().versions).length,
      store.getState().persistence[pending.versionId!], store.getState().drafts[draft].content.workingView,
      store.getState().drafts[draft].content.attachments]).toEqual(["unsaved", original, 1, "saved", "Later view", []]);
  });
  it("keeps two investigations for one company independent through reload", () => {
    const storage = memoryStorage(), store = createInvestigationStore(() => storage);
    const first = store.getState().createInvestigation("MSFT", { question: "Cloud?" })!;
    const second = store.getState().createInvestigation("MSFT", { question: "Backlog?" })!;
    store.getState().updateDraft(first, { workingView: "First conclusion" });
    const reloaded = createInvestigationStore(() => storage).getState();
    expect([Object.keys(reloaded.drafts).length, reloaded.drafts[first].content.workingView, reloaded.drafts[second].content.workingView,
      reloaded.drafts[first].investigationId === reloaded.drafts[second].investigationId]).toEqual([2, "First conclusion", "", false]);
  });
  it("requires a separate editor draft before changing another editor's saved draft", () => {
    const storage = memoryStorage(), first = createInvestigationStore(() => storage);
    const original = first.getState().createInvestigation("MSFT", { question: "Original" })!;
    const second = createInvestigationStore(() => storage);
    expect(second.getState().updateDraft(original, { question: "Overwrite" })).toBe(false);
    const resumed = second.getState().resumeDraft(original)!;
    second.getState().updateDraft(resumed, { question: "Separate edit" });
    first.getState().hydrate();
    expect([first.getState().drafts[original].content.question, first.getState().drafts[resumed].content.question]).toEqual(["Original", "Separate edit"]);
  });
  it("keeps the complete first version immutable when the draft and second version change", () => {
    const storage = memoryStorage(), store = createInvestigationStore(() => storage);
    const draft = store.getState().createInvestigation("MSFT", { workingView: "Version one", attachments: [attachment()] })!;
    const first = store.getState().saveUpdate(draft).versionId!;
    const original = storage.getItem(INVESTIGATION_VERSION_PREFIX + first);
    store.getState().updateDraft(draft, { workingView: "Version two", attachments: [] });
    const second = store.getState().saveUpdate(draft).versionId!;
    expect([storage.getItem(INVESTIGATION_VERSION_PREFIX + first), store.getState().versions[second].parentVersionIds,
      store.getState().versions[first].content.attachments.length]).toEqual([original, [first], 1]);
  });
  it("deep-clones attachments so later mutation of the caller's input cannot alter a draft", () => {
    const store = createInvestigationStore(() => memoryStorage());
    const source = attachment();
    const draft = store.getState().createInvestigation("MSFT", { attachments: [source] })!;
    source.note = "Changed input";
    if (source.snapshot.kind === "pin") source.snapshot.pin.bundle.citations[0].snippet = "Changed source";
    const kept = store.getState().drafts[draft].content.attachments[0];
    expect([kept.note, kept.snapshot.kind === "pin" && kept.snapshot.pin.bundle.citations[0].snippet]).toEqual(["My reading", "Source text"]);
  });
  it("retains embedded pin and answer snapshots after their original records are removed", () => {
    const storage = memoryStorage(), research = createResearchStore(() => storage), store = createInvestigationStore(() => storage);
    const source = attachment(), savedAnswer = answer();
    if (source.snapshot.kind !== "pin") throw new Error("Pin required");
    research.getState().addPin(source.snapshot.pin); research.getState().addAnswer(savedAnswer);
    const draft = store.getState().createInvestigation("MSFT", { attachments: [source, { id: "answer-attachment", stance: "challenges", note: "Conflicting evidence", snapshot: { kind: "answer", answer: savedAnswer } }] })!;
    const update = store.getState().saveUpdate(draft).versionId!;
    research.getState().removePin(source.snapshot.pin.id); research.getState().removeAnswer(savedAnswer.id);
    const content = createInvestigationStore(() => storage).getState().versions[update].content;
    expect(content.attachments.map((entry) => entry.snapshot.kind)).toEqual(["pin", "answer"]);
    expect(content.attachments[1].snapshot).toEqual({ kind: "answer", answer: savedAnswer });
  });
  it("preserves identical citation markers in independent attachment namespaces", () => {
    const store = createInvestigationStore(() => memoryStorage()), first = attachment("first"), second = attachment("second");
    if (second.snapshot.kind === "pin") second.snapshot.pin.bundle.citations[0].header = "Different source";
    const draft = store.getState().createInvestigation("MSFT", { attachments: [first, second] })!;
    expect(store.getState().drafts[draft].content.attachments.map((entry) => entry.snapshot.kind === "pin" && entry.snapshot.pin.bundle.citations[0].n)).toEqual(["F1", "F1"]);
  });
  it("labels mixed source snapshots without relabeling either attachment", () => {
    const content = { ...emptyInvestigationContent(), attachments: [attachment("filing"), attachment("demo", true)] };
    expect(investigationSourceMode(content)).toBe("mixed");
  });
  it("retains a failed draft write in memory and confirms it only after retry", () => {
    const storage = memoryStorage(), store = createInvestigationStore(() => storage);
    const write = vi.spyOn(storage, "setItem").mockImplementation(() => { throw new Error("Quota"); });
    const id = store.getState().createInvestigation("MSFT", { question: "Still here" })!;
    expect([store.getState().drafts[id].content.question, store.getState().persistence[id]]).toEqual(["Still here", "unsaved"]);
    write.mockRestore(); store.getState().retryPersistence();
    expect(createInvestigationStore(() => storage).getState().drafts[id].content.question).toBe("Still here");
  });
  it("retries one failed update with its original identity and does not clear the draft", () => {
    const storage = memoryStorage(), store = createInvestigationStore(() => storage), draft = store.getState().createInvestigation("MSFT", { workingView: "Pending" })!;
    const originalWrite = storage.setItem.bind(storage);
    const write = vi.spyOn(storage, "setItem").mockImplementation((key, value) => { if (key.startsWith(INVESTIGATION_VERSION_PREFIX)) throw new Error("Quota"); originalWrite(key, value); });
    const result = store.getState().saveUpdate(draft);
    expect([result.status, store.getState().persistence[result.versionId!], store.getState().drafts[draft].content.workingView]).toEqual(["unsaved", "unsaved", "Pending"]);
    const originalSnapshot = JSON.stringify(store.getState().versions[result.versionId!]);
    store.getState().updateDraft(draft, { workingView: "Later draft edit" });
    write.mockRestore(); store.getState().retryPersistence();
    expect([Object.keys(store.getState().versions), JSON.stringify(store.getState().versions[result.versionId!]), store.getState().drafts[draft].content.workingView]).toEqual([[result.versionId], originalSnapshot, "Later draft edit"]);
  });
  it("does not claim a save succeeded when its exact bytes cannot be read back", () => {
    const storage = memoryStorage(), store = createInvestigationStore(() => storage), draft = store.getState().createInvestigation("MSFT")!;
    const write = storage.setItem.bind(storage);
    vi.spyOn(storage, "setItem").mockImplementation((key, value) => { if (!key.startsWith(INVESTIGATION_VERSION_PREFIX)) write(key, value); });
    expect(store.getState().saveUpdate(draft).status).toBe("unsaved");
  });
  it("rejects a fresh save based on an older head while preserving its complete draft", () => {
    const storage = memoryStorage(), first = createInvestigationStore(() => storage), draft = first.getState().createInvestigation("MSFT")!;
    first.getState().saveUpdate(draft);
    const second = createInvestigationStore(() => storage), other = second.getState().resumeDraft(draft)!;
    first.getState().updateDraft(draft, { workingView: "New saved view" }); first.getState().saveUpdate(draft);
    second.getState().updateDraft(other, { workingView: "Other local view" });
    expect([second.getState().saveUpdate(other).status, second.getState().drafts[other].content.workingView]).toEqual(["conflict", "Other local view"]);
  });
  it("preserves both immutable updates when saves interleave after reading the same parent", () => {
    const storage = memoryStorage(), first = createInvestigationStore(() => storage), draft = first.getState().createInvestigation("MSFT")!;
    first.getState().saveUpdate(draft);
    const second = createInvestigationStore(() => storage), other = second.getState().resumeDraft(draft)!;
    first.getState().updateDraft(draft, { workingView: "First editor" }); second.getState().updateDraft(other, { workingView: "Second editor" });
    const write = storage.setItem.bind(storage); let interleaved = false;
    vi.spyOn(storage, "setItem").mockImplementation((key, value) => {
      if (key.startsWith(INVESTIGATION_VERSION_PREFIX) && !interleaved) { interleaved = true; second.getState().saveUpdate(other); }
      write(key, value);
    });
    const result = first.getState().saveUpdate(draft); second.getState().hydrate();
    const state = first.getState(), view = investigationViews(state.drafts, state.versions)[0];
    expect([result.status, Object.keys(state.versions).length, view.headVersionIds.length, view.hasConcurrentUpdates]).toEqual(["conflict", 3, 2, true]);
  });
  it("combines only the complete current head set and preserves the user's content", () => {
    const storage = memoryStorage(), store = createInvestigationStore(() => storage), draft = store.getState().createInvestigation("MSFT", { workingView: "My conclusion" })!;
    const first = store.getState().saveUpdate(draft).versionId!;
    expect(store.getState().combineDraft(draft, [])).toBe(false);
    expect([store.getState().combineDraft(draft, [first]), store.getState().drafts[draft].content.workingView]).toEqual([true, "My conclusion"]);
  });
  it("leaves malformed record bytes untouched and exposes a recovery issue", () => {
    const storage = memoryStorage(), key = INVESTIGATION_VERSION_PREFIX + "unreadable";
    storage.setItem(key, "{broken");
    const store = createInvestigationStore(() => storage); store.getState().retryPersistence();
    expect([storage.getItem(key), store.getState().issues.length > 0]).toEqual(["{broken", true]);
  });
  it("retains a known update as unconfirmed when storage replaces its immutable content", () => {
    const storage = memoryStorage(), store = createInvestigationStore(() => storage), draft = store.getState().createInvestigation("MSFT", { question: "Original" })!;
    const id = store.getState().saveUpdate(draft).versionId!, key = INVESTIGATION_VERSION_PREFIX + id;
    const changed = JSON.parse(storage.getItem(key)!); changed.content.question = "Changed externally"; storage.setItem(key, JSON.stringify(changed));
    store.getState().hydrate();
    expect([store.getState().versions[id].content.question, store.getState().persistence[id], JSON.parse(storage.getItem(key)!).content.question]).toEqual(["Original", "unconfirmed", "Changed externally"]);
  });
  it("retains readable content with missing ancestry without claiming a complete history", () => {
    const storage = memoryStorage(), id = "orphan-update";
    storage.setItem(INVESTIGATION_VERSION_PREFIX + id, JSON.stringify({ schemaVersion: 1, id, investigationId: "investigation-one", ticker: "MSFT", createdAt: "2026-09-08T12:00:00Z", parentVersionIds: ["missing-parent"], generation: 2, content: { ...emptyInvestigationContent(), workingView: "Recoverable" } }));
    const state = createInvestigationStore(() => storage).getState();
    expect([state.versions[id].content.workingView, state.persistence[id], investigationViews(state.drafts, state.versions)[0].hasIncompleteHistory]).toEqual(["Recoverable", "unconfirmed", true]);
  });
  it("does not erase a draft when its explicit discard cannot be persisted", () => {
    const storage = memoryStorage(), store = createInvestigationStore(() => storage), draft = store.getState().createInvestigation("MSFT")!;
    vi.spyOn(storage, "setItem").mockImplementation(() => { throw new Error("Quota"); });
    expect([store.getState().discardDraft(draft), Boolean(store.getState().drafts[draft]), store.getState().persistence[draft]]).toEqual([false, true, "unsaved"]);
  });
  it("records a successful explicit draft removal without changing saved updates", () => {
    const storage = memoryStorage(), store = createInvestigationStore(() => storage), draft = store.getState().createInvestigation("MSFT")!;
    const version = store.getState().saveUpdate(draft).versionId!;
    store.getState().discardDraft(draft);
    const reloaded = createInvestigationStore(() => storage).getState();
    expect([reloaded.drafts[draft], Boolean(reloaded.versions[version]), JSON.parse(storage.getItem(INVESTIGATION_DRAFT_PREFIX + draft)!).deleted]).toEqual([undefined, true, true]);
  });
  it("does not overwrite an externally changed owned draft after hydration and another local edit", () => {
    const storage = memoryStorage(), store = createInvestigationStore(() => storage), draft = store.getState().createInvestigation("MSFT", { question: "Local original" })!;
    const key = INVESTIGATION_DRAFT_PREFIX + draft, external = JSON.parse(storage.getItem(key)!);
    external.content.question = "External draft"; const original = JSON.stringify(external); storage.setItem(key, original);
    store.getState().hydrate(); store.getState().updateDraft(draft, { question: "Later local edit" }); store.getState().retryPersistence();
    expect([storage.getItem(key), store.getState().drafts[draft].content.question, store.getState().persistence[draft]]).toEqual([original, "Later local edit", "unsaved"]);
  });
  it("does not allow another editor to discard a draft it has not resumed", () => {
    const storage = memoryStorage(), first = createInvestigationStore(() => storage), draft = first.getState().createInvestigation("MSFT")!;
    const second = createInvestigationStore(() => storage), original = storage.getItem(INVESTIGATION_DRAFT_PREFIX + draft);
    expect([second.getState().discardDraft(draft), storage.getItem(INVESTIGATION_DRAFT_PREFIX + draft)]).toEqual([false, original]);
  });

  it("rejects a complete record whose ancestry metadata exceeds the same storage read bound", () => {
    const source = attachment();
    if (source.snapshot.kind === "pin") source.snapshot.pin.bundle.citations[0].snippet = "S".repeat(3_900_000);
    const record = { schemaVersion: 1, id: "large", investigationId: "investigation-one", ticker: "MSFT", createdAt: "2026-09-08T12:00:00Z",
      parentVersionIds: Array.from({ length: 1000 }, (_, index) => `parent-${String(index).padStart(4, "0")}-${"a".repeat(145)}`), generation: 2, content: { ...emptyInvestigationContent(), attachments: [source] } };
    expect(normalizeInvestigationVersion(record)).toBeNull();
  });
  it("checks a long reverse-ordered version lineage without a recursive stack walk", () => {
    const versions: Record<string, InvestigationVersion> = {};
    for (let index = 5000; index >= 1; index -= 1) versions[`update-${index}`] = { schemaVersion: 1, id: `update-${index}`, investigationId: "investigation-one", ticker: "MSFT", createdAt: "2026-09-08T12:00:00Z",
      generation: index, parentVersionIds: index > 1 ? [`update-${index - 1}`] : [], content: emptyInvestigationContent() };
    expect(investigationViews({}, versions)[0].hasIncompleteHistory).toBe(false);
  });

  it.each(["envelope", "content", "attachment", "future-schema"])("preserves an unknown %s record unchanged and exposes recovery instead of editable normalized data", (kind) => {
    const storage = memoryStorage(), creator = createInvestigationStore(() => storage), draft = creator.getState().createInvestigation("MSFT", { attachments: [attachment()] })!;
    const id = creator.getState().saveUpdate(draft).versionId!, key = INVESTIGATION_VERSION_PREFIX + id;
    const record = JSON.parse(storage.getItem(key)!);
    if (kind === "envelope") record.newMeaning = "Preserve this field";
    if (kind === "content") record.content.newMeaning = "Preserve this field";
    if (kind === "attachment") record.content.attachments[0].newMeaning = "Preserve this field";
    if (kind === "future-schema") record.schemaVersion = 3;
    const raw = JSON.stringify(record); storage.setItem(key, raw);
    const reader = createInvestigationStore(() => storage); reader.getState().retryPersistence();
    expect([storage.getItem(key), reader.getState().versions[id], reader.getState().issues.length > 0]).toEqual([raw, undefined, true]);
  });

});
