import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Citation, Report } from "../src/api/answers";
import type { EconomicReleasesOut } from "../src/features/economic-releases/models";
import { savedAnswerEvidence, type SavedAnswer } from "../src/features/research/answerSnapshot";
import { snapshotEconomicRelease } from "../src/features/research/economicSnapshot";
import { investigationMarkdown } from "../src/features/research/investigationExport";
import { emptyInvestigationContent, investigationSourceMode, investigationViews, type InvestigationAttachment,
  type InvestigationDraft, type InvestigationVersion } from "../src/features/research/investigationModels";
import { searchInvestigations } from "../src/features/research/investigationSearch";
import { createInvestigationStore, INVESTIGATION_DRAFT_PREFIX, INVESTIGATION_VERSION_PREFIX } from "../src/features/research/investigationStore";
import { createInvestigationBackup, normalizeInvestigationBackup, parseInvestigationBackup, parseInvestigationJson, INVESTIGATION_RESTORE_PREFIX,
  type InvestigationBackup, type InvestigationBackupRecord, type InvestigationTransferSource } from "../src/features/research/investigationTransfer";
import { savedPinEvidence } from "../src/features/research/pinNavigation";
import { createResearchPin } from "../src/features/research/store";
import microsoftSources from "./fixtures/microsoft-narrative-september-2026.json";
import economicResponses from "./fixtures/economic-investigation-responses.json";
import answerRendering from "../../tests/fixtures/answer_rendering.json";

const NOW = "2026-09-08T04:00:00.000Z";
const INVESTIGATION = "investigation-cloud";

function version(id = "v1", patch: Partial<InvestigationVersion> = {}): InvestigationVersion {
  return { schemaVersion: 2, id, investigationId: INVESTIGATION, ticker: "MSFT", createdAt: NOW,
    parentVersionIds: [], generation: 1, content: { ...emptyInvestigationContent(), title: "Cloud demand",
      question: "Which original sources support my view?", workingView: "Earlier private view", assumptions: "Scope remains comparable.",
      openQuestions: "What changed?", reviewTriggers: "Reconsider on a changed definition." }, ...patch };
}
function draft(id = "draft-original", patch: Partial<InvestigationDraft> = {}): InvestigationDraft {
  return { schemaVersion: 2, id, investigationId: INVESTIGATION, ticker: "MSFT", updatedAt: NOW,
    baseVersionIds: [], content: version().content, ...patch };
}
function entry(record: InvestigationVersion | InvestigationDraft, persistenceAtExport: InvestigationBackupRecord["persistenceAtExport"] = "saved"): InvestigationBackupRecord {
  return { kind: "generation" in record ? "version" : "draft", record, persistenceAtExport };
}
function backup(records: InvestigationBackupRecord[] = [entry(version())]): InvestigationBackup {
  return { format: "filings-analyst-investigations", schemaVersion: 1, id: "backup-original", createdAt: NOW,
    scope: "selected-investigations", records, warnings: [] };
}
function source(records: InvestigationBackupRecord[]): InvestigationTransferSource {
  return { drafts: Object.fromEntries(records.filter((item) => item.kind === "draft").map((item) => [item.record.id, item.record as InvestigationDraft])),
    versions: Object.fromEntries(records.filter((item) => item.kind === "version").map((item) => [item.record.id, item.record as InvestigationVersion])),
    persistence: Object.fromEntries(records.map((item) => [item.record.id, item.persistenceAtExport])), issues: [] };
}
function memoryStorage() {
  const values = new Map<string, string>();
  const writes: Array<[string, string]> = [];
  const storage: Storage = { get length() { return values.size; }, key: (index) => [...values.keys()][index] ?? null,
    getItem: (key) => values.get(key) ?? null, setItem: (key, value) => { writes.push([key, value]); values.set(key, value); },
    removeItem: (key) => { values.delete(key); }, clear: () => { values.clear(); } };
  return { storage, values, writes };
}
function fullAttachments(): InvestigationAttachment[] {
  const metric = structuredClone(microsoftSources.narrative_metrics.find((candidate) => candidate.metric_key === "msft_cloud_revenue"
    && candidate.period_basis === "quarterly_revenue"))!;
  const citations = metric.bundle.citations as unknown as Citation[];
  const root = citations.find((citation) => String(citation.n) === metric.evidence_id)!;
  const pin = createResearchPin(root, (id) => citations.find((citation) => String(citation.n) === id), false)!;
  const report = structuredClone((answerRendering as unknown as { cases: { name: string; result: { report: Report } }[] }).cases
    .find((candidate) => candidate.name === "demo analysis report")!.result.report);
  const answer: SavedAnswer = { id: "answer-original", answerId: "answer-completed", queryId: 0, ticker: "AAPL", requestTicker: "AAPL", tickers: ["AAPL", "MSFT"],
    savedAt: NOW, question: "What source was retained?", text: "Read the original attached source and report.", trustLine: "Source scope is limited.",
    route: "narrative", isSynthetic: true, sourceScope: "Saved original scope", limitations: ["Coverage remains incomplete."], report,
    reportPresentation: null, references: citations.map((citation) => ({ citation: structuredClone(citation) })) };
  const data = structuredClone(economicResponses.responses.ppi) as unknown as EconomicReleasesOut;
  const economic = snapshotEconomicRelease(data.releases[0], data)!;
  return [ { id: "filing", stance: "supports", note: "My judgment; not a verified claim.", snapshot: { kind: "pin", pin } },
    { id: "answer", stance: "challenges", note: "My opposing interpretation.", snapshot: { kind: "answer", answer } },
    { id: "economic", stance: "context", note: "Context cannot establish the company result.", snapshot: { kind: "economic", economic } } ];
}
function restoreRecords(records: InvestigationBackupRecord[]) {
  const memory = memoryStorage(), store = createInvestigationStore(() => memory.storage), file = backup(records);
  const preview = store.getState().previewRestore(file, [...new Set(records.map((item) => item.record.investigationId))]);
  return { ...memory, store, file, preview };
}

beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(NOW); });
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

describe("independent complete investigation recovery", () => {
  it("backs up every selected branch and draft while excluding another company's private investigation", () => {
    const first = version(), second = version("v2", { generation: 2, parentVersionIds: [first.id] });
    const branch = version("v2-branch", { generation: 2, parentVersionIds: [first.id] });
    const working = draft("working", { baseVersionIds: [second.id] });
    const other = version("apple-v1", { investigationId: "investigation-apple", ticker: "AAPL" });
    const records = [entry(first), entry(second), entry(branch), entry(working), entry(other)];
    const saved = createInvestigationBackup(source(records), [INVESTIGATION]);
    expect(saved.records).toEqual(records.slice(0, 4).sort((a, b) => a.record.id.localeCompare(b.record.id)));
  });

  it("preserves original saved, unsaved and unconfirmed capture states without silently certifying them", () => {
    const saved = createInvestigationBackup(source([entry(version()), entry(draft(), "unsaved"), entry(version("retained"), "unconfirmed")]), [INVESTIGATION]);
    expect([saved.records.map((item) => item.persistenceAtExport).sort(), saved.warnings.some((text) => text.includes("not been confirmed")),
      saved.warnings.some((text) => text.includes("could not be confirmed"))]).toEqual([["saved", "unconfirmed", "unsaved"], true, true]);
  });

  it("restores mixed full source snapshots and exact older search/export after all original browser data is gone", () => {
    const first = version("v1", { schemaVersion: 1, content: { ...version().content, attachments: fullAttachments().slice(0, 2) } });
    const second = version("v2", { generation: 2, parentVersionIds: [first.id], content: { ...first.content,
      workingView: "Later private view", attachments: fullAttachments() } });
    const working = draft("working", { baseVersionIds: [second.id], content: { ...second.content, question: "Unfinished draft question" } });
    const file = parseInvestigationBackup(JSON.stringify(createInvestigationBackup(source([entry(first), entry(second), entry(working)]), [INVESTIGATION])));
    const memory = memoryStorage(), store = createInvestigationStore(() => memory.storage);
    const preview = store.getState().previewRestore(file, [INVESTIGATION]);
    const result = store.getState().restoreBackup(preview);
    const reopened = createInvestigationStore(() => memory.storage).getState();
    const hit = searchInvestigations([reopened.versions[first.id]], "commercial portion LinkedIn")[0];
    const pin = reopened.versions[first.id].content.attachments[0].snapshot;
    const answer = reopened.versions[first.id].content.attachments[1].snapshot;
    expect([result.status, reopened.versions[first.id], reopened.versions[second.id], reopened.drafts[working.id], hit.record.id,
      investigationMarkdown(hit.record, reopened.persistence[first.id]).includes(JSON.stringify(first, null, 2)),
      pin.kind === "pin" && Boolean(savedPinEvidence(pin.pin)), answer.kind === "answer" && Boolean(savedAnswerEvidence(answer.answer, String(answer.answer.references[0].citation.n))),
      investigationSourceMode(reopened.versions[second.id].content), [...memory.values.keys()].every((key) => key.startsWith(INVESTIGATION_RESTORE_PREFIX))])
      .toEqual(["restored", first, second, working, first.id, true, true, true, "mixed", true]);
  });

  it("keeps original immutable records and clones a restored draft only on explicit continuation", () => {
    const original = draft("original-draft"), context = restoreRecords([entry(original)]);
    context.store.getState().restoreBackup(context.preview);
    const bytes = [...context.values.entries()];
    const resumed = context.store.getState().resumeDraft(original.id)!;
    context.store.getState().updateDraft(resumed, { workingView: "New editor view" });
    const again = context.store.getState().resumeDraft(original.id);
    expect([resumed !== original.id, again, context.store.getState().drafts[original.id], context.store.getState().drafts[resumed].content.workingView,
      bytes.every(([key, raw]) => context.values.get(key) === raw)]).toEqual([true, resumed, original, "New editor view", true]);
  });

  it("allows a later immutable update from recovered complete history and leaves the imported batch byte-identical", () => {
    const first = version(), context = restoreRecords([entry(first)]);
    context.store.getState().restoreBackup(context.preview);
    const originalBytes = [...context.values.entries()];
    const continued = context.store.getState().reviseVersion(first.id)!;
    context.store.getState().updateDraft(continued, { workingView: "After recovery" });
    const saved = context.store.getState().saveUpdate(continued);
    expect([saved.status, context.store.getState().versions[saved.versionId!].parentVersionIds, context.store.getState().versions[first.id],
      originalBytes.every(([key, raw]) => context.values.get(key) === raw)]).toEqual(["saved", [first.id], first, true]);
  });

  it("backs up imported history together with a later native update and restores all of it in a third browser", () => {
    const first = version("v1", { content: { ...version().content, attachments: fullAttachments() } });
    const context = restoreRecords([entry(first)]);
    context.store.getState().restoreBackup(context.preview);
    const continued = context.store.getState().reviseVersion(first.id)!;
    context.store.getState().updateDraft(continued, { workingView: "Continued after browser recovery" });
    const laterId = context.store.getState().saveUpdate(continued).versionId!;
    const secondBackup = createInvestigationBackup(context.store.getState(), [INVESTIGATION]);
    const thirdMemory = memoryStorage(), third = createInvestigationStore(() => thirdMemory.storage);
    const result = third.getState().restoreBackup(third.getState().previewRestore(parseInvestigationBackup(JSON.stringify(secondBackup)), [INVESTIGATION]));
    expect([result.status, third.getState().versions[first.id], third.getState().versions[laterId], third.getState().drafts[continued],
      thirdMemory.values.size, secondBackup.records.length])
      .toEqual(["restored", first, context.store.getState().versions[laterId], context.store.getState().drafts[continued], 1, 3]);
  });

  it("preserves all eleven economic families through a selected backup, restored update, old-source search and exact export", () => {
    const attachments: InvestigationAttachment[] = Object.entries(economicResponses.responses).map(([family, original]) => {
      const data = structuredClone(original) as unknown as EconomicReleasesOut;
      return { id: family, stance: "context", note: "My economic context", snapshot: { kind: "economic", economic: snapshotEconomicRelease(data.releases[0], data)! } };
    });
    const original = version("economic-all", { content: { ...version().content, attachments } });
    const file = parseInvestigationBackup(JSON.stringify(createInvestigationBackup(source([entry(original)]), [INVESTIGATION])));
    const context = restoreRecords(file.records);
    const result = context.store.getState().restoreBackup(context.preview);
    const restored = context.store.getState().versions[original.id];
    expect([result.status, restored, investigationMarkdown(restored, "saved").includes(JSON.stringify(original, null, 2)),
      searchInvestigations([restored], "policy").map((hit) => hit.record.id)])
      .toEqual(["restored", original, true, [original.id]]);
  });

  it("shows both recovered current branches and requires explicit reconciliation before another update", () => {
    const first = version(), left = version("left", { generation: 2, parentVersionIds: [first.id] }), right = version("right", { generation: 2, parentVersionIds: [first.id] });
    const context = restoreRecords([entry(first), entry(left), entry(right)]);
    context.store.getState().restoreBackup(context.preview);
    const view = investigationViews(context.store.getState().drafts, context.store.getState().versions)[0];
    const continued = context.store.getState().reviseVersion(left.id)!;
    expect([context.preview.rows[0].concurrentUpdates, view.headVersionIds.sort(), context.store.getState().saveUpdate(continued).status])
      .toEqual([true, [left.id, right.id], "conflict"]);
  });

  it("recovers a missing-parent record for inspection and makes continuation available only after its parent is recovered", () => {
    const parent = version(), child = version("v2", { generation: 2, parentVersionIds: [parent.id] });
    const context = restoreRecords([entry(child)]), first = context.store.getState().restoreBackup(context.preview);
    const blocked = context.store.getState().reviseVersion(child.id);
    const next = context.store.getState().previewRestore(backup([entry(parent)]), [INVESTIGATION]);
    const finished = context.store.getState().restoreBackup(next);
    expect([first.status, context.preview.rows[0].missingParents, blocked, finished.status,
      context.store.getState().persistence[child.id], Boolean(context.store.getState().reviseVersion(child.id))])
      .toEqual(["incomplete", [parent.id], null, "restored", "saved", true]);
  });

  it("imports an identical backup again without writing another batch or duplicating history", () => {
    const context = restoreRecords([entry(version()), entry(draft())]);
    context.store.getState().restoreBackup(context.preview);
    const before = context.writes.length;
    const next = context.store.getState().previewRestore(context.file, [INVESTIGATION]);
    const result = context.store.getState().restoreBackup(next);
    expect([result.status, result.recordsAdded, result.duplicates, context.writes.length - before, context.values.size])
      .toEqual(["restored", 0, 2, 0, 1]);
  });
});

describe("independent reviewed and atomic restore safety", () => {
  it("parsing and reviewing a selected subset writes nothing and excludes unselected research", () => {
    const context = restoreRecords([entry(version()), entry(version("apple", { ticker: "AAPL", investigationId: "apple" }))]);
    const preview = context.store.getState().previewRestore(parseInvestigationBackup(JSON.stringify(context.file)), [INVESTIGATION]);
    expect([context.writes, preview.backup.records.map((item) => item.record.id), preview.rows.map((item) => item.id)])
      .toEqual([[], ["v1"], [INVESTIGATION]]);
  });

  it("rejects a cloned or another store's preview instead of allowing unreviewed writes", () => {
    const context = restoreRecords([entry(version())]), other = createInvestigationStore(() => context.storage);
    expect([context.store.getState().restoreBackup(structuredClone(context.preview)).status, other.getState().restoreBackup(context.preview).status, context.writes])
      .toEqual(["invalid", "invalid", []]);
  });

  it("isolates and freezes the reviewed payload from a later change to the caller's selected file", () => {
    const context = restoreRecords([entry(version())]);
    context.file.records[0].record.content.workingView = "Changed after preview";
    const result = context.store.getState().restoreBackup(context.preview);
    expect([Object.isFrozen(context.preview.backup.records[0].record.content), result.status, context.store.getState().versions.v1.content.workingView])
      .toEqual([true, "restored", "Earlier private view"]);
  });

  it("requires a new review after selected local research changes and preserves the new native bytes", () => {
    const context = restoreRecords([entry(version())]), external = draft("external-draft");
    context.storage.setItem(INVESTIGATION_DRAFT_PREFIX + external.id, JSON.stringify(external));
    const before = [...context.values.entries()];
    expect([context.store.getState().restoreBackup(context.preview).status, [...context.values.entries()]])
      .toEqual(["review", before]);
  });

  it("allows unrelated valid research changes without silently including them in the selected import", () => {
    const context = restoreRecords([entry(version())]), foreign = version("apple", { ticker: "AAPL", investigationId: "apple" });
    context.storage.setItem(INVESTIGATION_VERSION_PREFIX + foreign.id, JSON.stringify(foreign));
    expect([context.store.getState().restoreBackup(context.preview).status, context.store.getState().versions[foreign.id],
      context.preview.backup.records.map((item) => item.record.id)]).toEqual(["restored", foreign, ["v1"]]);
  });

  it.each(["quota", "no-op", "write-before-throw", "readback-throws"] as const)("keeps the recovery retry safe when storage fails with %s", (failure) => {
    const context = restoreRecords([entry(version()), entry(draft())]);
    const set = context.storage.setItem, get = context.storage.getItem;
    let wrote = false;
    context.storage.setItem = (key, raw) => {
      if (failure === "quota") throw new Error("QuotaExceededError");
      if (failure === "no-op") return;
      set(key, raw); wrote = true;
      if (failure === "write-before-throw") throw new Error("Acknowledgement failed");
    };
    context.storage.getItem = (key) => { if (failure === "readback-throws" && wrote) throw new Error("Read unavailable"); return get(key); };
    const first = context.store.getState().restoreBackup(context.preview);
    context.storage.setItem = set; context.storage.getItem = get;
    const retry = context.store.getState().restoreBackup(context.preview);
    expect([first.status, retry.status, context.values.size, context.writes.length, [...context.values.keys()].every((key) => key.startsWith(INVESTIGATION_RESTORE_PREFIX)),
      Object.keys(createInvestigationStore(() => context.storage).getState().versions)])
      .toEqual(["unconfirmed", "restored", 1, 1, true, ["v1"]]);
  });

  it("refuses a retry after a failed write when a different original record has appeared", () => {
    const context = restoreRecords([entry(version())]), set = context.storage.setItem;
    context.storage.setItem = () => { throw new Error("quota"); };
    context.store.getState().restoreBackup(context.preview);
    context.storage.setItem = set;
    const external = version("v1", { content: { ...version().content, workingView: "External private view" } });
    set(INVESTIGATION_VERSION_PREFIX + external.id, JSON.stringify(external));
    const before = [...context.values.entries()];
    expect([context.store.getState().restoreBackup(context.preview).status, [...context.values.entries()]])
      .toEqual(["review", before]);
  });

  it("does not certify a collision inserted between final review and the atomic batch write", () => {
    const original = version(), context = restoreRecords([entry(original)]), set = context.storage.setItem;
    const external = version("v1", { content: { ...original.content, workingView: "Concurrent external content" } });
    context.storage.setItem = (key, raw) => { set(INVESTIGATION_VERSION_PREFIX + original.id, JSON.stringify(external)); set(key, raw); };
    const result = context.store.getState().restoreBackup(context.preview);
    const fresh = createInvestigationStore(() => context.storage).getState();
    expect([result.status, context.values.size, context.values.get(INVESTIGATION_VERSION_PREFIX + original.id), fresh.versions[original.id], fresh.issues.length > 0])
      .toEqual(["unconfirmed", 2, JSON.stringify(external), undefined, true]);
  });

  it("does not confirm a recovered draft when an unreadable update with the same identity appears during the write", () => {
    const original = draft(), context = restoreRecords([entry(original)]), set = context.storage.setItem;
    const nativeKey = INVESTIGATION_VERSION_PREFIX + original.id;
    context.storage.setItem = (key, raw) => { set(nativeKey, "{unreadable-concurrent-update"); set(key, raw); };
    const result = context.store.getState().restoreBackup(context.preview);
    const fresh = createInvestigationStore(() => context.storage).getState();
    expect([result.status, context.values.get(nativeKey), fresh.drafts[original.id], context.values.size])
      .toEqual(["unconfirmed", "{unreadable-concurrent-update", undefined, 2]);
  });

  it("preserves both conflicting import batches without presenting either payload as confirmed", () => {
    const original = version(), context = restoreRecords([entry(original)]), set = context.storage.setItem;
    const external = version("v1", { content: { ...original.content, workingView: "Different imported conclusion" } });
    const otherBatch = { schemaVersion: 1, id: "restore-other", restoredAt: NOW, backup: backup([entry(external)]) };
    context.storage.setItem = (key, raw) => { set(INVESTIGATION_RESTORE_PREFIX + otherBatch.id, JSON.stringify(otherBatch)); set(key, raw); };
    const result = context.store.getState().restoreBackup(context.preview);
    expect([result.status, context.values.size, createInvestigationStore(() => context.storage).getState().versions[original.id]])
      .toEqual(["unconfirmed", 2, undefined]);
  });

  it.each(["different-content", "different-kind", "deleted", "corrupt"] as const)("blocks an original identity occupied by %s without replacing stored bytes", (mode) => {
    const context = restoreRecords([entry(draft())]), id = "draft-original";
    if (mode === "different-content") context.storage.setItem(INVESTIGATION_DRAFT_PREFIX + id, JSON.stringify(draft(id, { content: { ...version().content, workingView: "Keep mine" } })));
    if (mode === "different-kind") context.storage.setItem(INVESTIGATION_VERSION_PREFIX + id, JSON.stringify(version(id)));
    if (mode === "deleted") context.storage.setItem(INVESTIGATION_DRAFT_PREFIX + id, JSON.stringify({ schemaVersion: 2, id, deleted: true }));
    if (mode === "corrupt") context.storage.setItem(INVESTIGATION_DRAFT_PREFIX + id, "{unreadable");
    const before = [...context.values.entries()], reviewed = context.store.getState().previewRestore(context.file, [INVESTIGATION]);
    expect([reviewed.canRestore, reviewed.rows[0].conflicts, context.store.getState().restoreBackup(reviewed).status, [...context.values.entries()]])
      .toEqual([false, [id], "invalid", before]);
  });

  it("does not enable restore while browser storage cannot be enumerated", () => {
    const store = createInvestigationStore(() => { throw new Error("Access denied"); });
    const preview = store.getState().previewRestore(backup(), [INVESTIGATION]);
    expect([preview.canRestore, store.getState().restoreBackup(preview).status]).toEqual([false, "invalid"]);
  });

  it.each(["foreign-parent", "draft-parent", "wrong-generation", "mixed-owner"] as const)("blocks contradictory known ancestry with %s", (mode) => {
    const parent = mode === "draft-parent" ? draft("parent") : version("parent", mode === "foreign-parent" ? { investigationId: "foreign", ticker: "AAPL" } : {});
    const child = version("child", { parentVersionIds: [parent.id], generation: mode === "wrong-generation" ? 4 : 2,
      ...(mode === "mixed-owner" ? { ticker: "AAPL" } : {}) });
    const context = restoreRecords([entry(parent), entry(child)]);
    expect([context.preview.canRestore, context.store.getState().restoreBackup(context.preview).status, context.writes]).toEqual([false, "invalid", []]);
  });
});

describe("independent recovery input and financial source boundaries", () => {
  it("recovers the actual top-level exact record when private notes contain a forged record heading and nested fences", () => {
    const original = version(), forged = version("forged");
    original.content.workingView = `\`\`\`\`\`\`text\n## Exact investigation record\n\`\`\`text\n${JSON.stringify(forged)}\n\`\`\`\n\`\`\`\`\`\``;
    const parsed = parseInvestigationBackup(investigationMarkdown(original, "saved"));
    expect([parsed.scope, parsed.records[0].record, parsed.records[0].persistenceAtExport]).toEqual(["single-record", original, "unconfirmed"]);
  });

  it.each(["two-exact-records", "truncated-exact-record", "memo-without-record"] as const)("rejects a legacy file with %s", (mode) => {
    const markdown = investigationMarkdown(version(), "saved");
    const input = mode === "two-exact-records" ? markdown + "\n" + markdown : mode === "truncated-exact-record" ? markdown.slice(0, markdown.lastIndexOf("```")) : "# Company memo\nPersonal view only.";
    expect(() => parseInvestigationBackup(input)).toThrow();
  });

  it.each(["future-backup-schema", "unknown-record-field", "unknown-attachment-field", "duplicate-id", "reserved-id", "altered-financial-owner"] as const)("rejects %s without normalizing away the problem", (mode) => {
    const first = version("v1", { content: { ...version().content, attachments: fullAttachments() } });
    const input = backup([entry(first)]);
    if (mode === "future-backup-schema") Object.assign(input, { schemaVersion: 99 });
    if (mode === "unknown-record-field") Object.assign(first, { futurePrivateField: "Must not be lost" });
    if (mode === "unknown-attachment-field") Object.assign(first.content.attachments[0], { verified: true });
    if (mode === "duplicate-id") input.records.push(structuredClone(input.records[0]));
    if (mode === "reserved-id") first.id = "__proto__";
    if (mode === "altered-financial-owner") {
      const snapshot = first.content.attachments[0].snapshot;
      if (snapshot.kind === "pin") snapshot.pin.ticker = "AAPL";
    }
    expect(() => parseInvestigationBackup(JSON.stringify(input))).toThrow();
  });

  it("rejects duplicate JSON property names instead of silently selecting the last private conclusion", () => {
    const text = JSON.stringify(backup()).replace('"workingView":"Earlier private view"', '"workingView":"Original signed view","workingView":"Replacement view"');
    expect(() => parseInvestigationBackup(text)).toThrow();
  });

  it.each([
    ['{"value":1,"value":2}', "nested value"],
    ['{"outer":{"value":1,"value":2}}', "nested source value"],
    [String.raw`{"value":1,"\u0076alue":2}`, "escaped equivalent field"],
    ['{"items":[{"owner":"SEC","owner":"Other"}]}', "source in array"],
  ])("rejects repeated decoded keys in %s (%s)", (text) => {
    expect(() => parseInvestigationJson(text)).toThrow();
  });

  it("preserves punctuation and escaped JSON-like source text without mistaking it for repeated fields", () => {
    const original = version("literal", { content: { ...version().content,
      workingView: String.raw`He wrote: {"value":1,"value":2}, ["a","a"], backslash \ and quote \".` } });
    expect(parseInvestigationBackup(JSON.stringify(backup([entry(original)]))).records[0].record).toEqual(original);
  });

  it("rejects a duplicate numeric source field inside an otherwise valid backup", () => {
    const original = version("source", { content: { ...version().content, attachments: fullAttachments() } });
    const text = JSON.stringify(backup([entry(original)])).replace(/"value":([^,}]+)/, '"value":0,"value":$1');
    expect(() => parseInvestigationBackup(text)).toThrow();
  });

  it("rejects a duplicate field in the legacy exact record block", () => {
    const markdown = investigationMarkdown(version(), "saved").replace('"generation": 1,', '"generation": 1, "generation": 2,');
    expect(() => parseInvestigationBackup(markdown)).toThrow();
  });

  it("keeps a stored restore batch with ambiguous JSON unchanged and excludes it from confirmed history", () => {
    const memory = memoryStorage(), batch = { schemaVersion: 1, id: "restore-ambiguous", restoredAt: NOW, backup: backup() };
    const raw = JSON.stringify(batch).replace('"generation":1', '"generation":1,"generation":2');
    memory.storage.setItem(INVESTIGATION_RESTORE_PREFIX + batch.id, raw);
    const restored = createInvestigationStore(() => memory.storage).getState();
    expect([Object.keys(restored.versions), restored.issues.length > 0, memory.values.get(INVESTIGATION_RESTORE_PREFIX + batch.id)])
      .toEqual([[], true, raw]);
  });

  it("rejects a file above the UTF-8 byte limit even when its JavaScript string is below the character limit", () => {
    const text = '"' + "€".repeat(8_333_334) + '"';
    expect(() => parseInvestigationBackup(text)).toThrow(/25 MB/);
  });

  it("rejects too many individually valid records without preparing a partial backup", () => {
    const records = Array.from({ length: 10_001 }, (_, index) => entry(version(`record-${index}`)));
    expect(normalizeInvestigationBackup(backup(records))).toBeNull();
  });

  it("rejects a copied record containing non-JSON array metadata instead of silently dropping it", () => {
    const input = backup();
    Object.assign((input.records[0].record as InvestigationVersion).parentVersionIds, { originalExplanation: "Retain my interpretation" });
    expect(normalizeInvestigationBackup(input)).toBeNull();
  });

  it.each(["sparse-warnings", "accessor", "symbol", "non-enumerable", "custom-prototype", "cycle"] as const)("rejects %s anywhere in an in-memory backup without losing metadata", (mode) => {
    const input = backup();
    if (mode === "sparse-warnings") input.warnings = new Array(1);
    if (mode === "accessor") Object.defineProperty(input.records[0].record.content, "workingView", { enumerable: true, get: () => "Derived content" });
    if (mode === "symbol") Object.assign(input, { [Symbol("private")]: "Invisible private field" });
    if (mode === "non-enumerable") Object.defineProperty(input, "privateMetadata", { value: "Must not be dropped" });
    if (mode === "custom-prototype") Object.setPrototypeOf(input, { originalOwner: "Outside JSON" });
    if (mode === "cycle") Object.assign(input, { self: input });
    expect(normalizeInvestigationBackup(input)).toBeNull();
  });

  it("rejects a non-finite economic reading without converting it to a different financial value", () => {
    const attachments = fullAttachments(), snapshot = attachments[2].snapshot;
    if (snapshot.kind === "economic") snapshot.economic.release.readings[0].value = Infinity;
    expect(normalizeInvestigationBackup(backup([entry(version("v1", { content: { ...version().content, attachments } }))]))).toBeNull();
  });
});
