import { beforeEach, describe, expect, it, vi } from "vitest";
import { createInvestigationStore, INVESTIGATION_VERSION_PREFIX } from "../src/features/research/investigationStore";
import {
  createInvestigationBackup, parseInvestigationBackup, normalizeInvestigationBackup, INVESTIGATION_RESTORE_PREFIX,
  INVESTIGATION_BACKUP_LIMIT,
} from "../src/features/research/investigationTransfer";
import { investigationMarkdown } from "../src/features/research/investigationExport";
import { investigationViews } from "../src/features/research/investigationModels";
import { createResearchPin } from "../src/features/research/store";

function memoryStorage(): Storage {
  const entries = new Map<string, string>();
  return { get length() { return entries.size; }, key: (index) => [...entries.keys()][index] ?? null,
    getItem: (key) => entries.get(key) ?? null, setItem: (key, value) => { entries.set(key, value); },
    removeItem: (key) => { entries.delete(key); }, clear: () => entries.clear() };
}
const bytes = (storage: Storage) => Array.from({ length: storage.length }, (_, index) => storage.key(index)!).sort().map((key) => [key, storage.getItem(key)]);
function original() {
  const storage = memoryStorage(), store = createInvestigationStore(() => storage);
  const pin = createResearchPin({ n: "F1", ticker: "MSFT", header: "Reported revenue", snippet: "Literal original source — USD 0, not unavailable.",
    value: 0, unit: "USD", period: "Q1 FY2026", evidence_span: { kind: "structured_fact", value: 0, unit: "USD" } }, () => null, true)!;
  const draft = store.getState().createInvestigation("MSFT", { title: "Margins", question: "What changed?", workingView: "Original conclusion",
    attachments: [{ id: "attachment-one", stance: "challenges", note: "Personal judgment", snapshot: { kind: "pin", pin } }] })!;
  const first = store.getState().saveUpdate(draft).versionId!;
  store.getState().updateDraft(draft, { workingView: "Later conclusion", attachments: [] });
  const second = store.getState().saveUpdate(draft).versionId!;
  const otherDraft = store.getState().createInvestigation("MSFT", { title: "Cloud" })!;
  const apple = store.getState().createInvestigation("AAPL", { title: "Services" })!;
  store.getState().saveUpdate(apple);
  const investigationId = store.getState().drafts[draft].investigationId;
  const ids = [investigationId, store.getState().drafts[otherDraft].investigationId, store.getState().drafts[apple].investigationId];
  return { storage, store, draft, first, second, investigationId, ids, backup: createInvestigationBackup(store.getState(), ids) };
}
beforeEach(() => { vi.restoreAllMocks(); localStorage.clear(); });

describe("portable investigation files", () => {
  it("backs up all selected histories and embedded sources without including another company", () => {
    const source = original(), file = createInvestigationBackup(source.store.getState(), [source.investigationId]);
    expect(file.records.map((item) => item.record)).toEqual([source.store.getState().drafts[source.draft], source.store.getState().versions[source.first], source.store.getState().versions[source.second]].sort((a, b) => a.id.localeCompare(b.id)));
  });
  it("keeps the prepared backup frozen in time when the live draft changes", () => {
    const source = original(), file = JSON.stringify(source.backup);
    source.store.getState().updateDraft(source.draft, { question: "Changed after preparation" });
    expect(JSON.stringify(source.backup)).toBe(file);
  });
  it("retains unsaved work and its capture status in a readable file", () => {
    const source = original(); vi.spyOn(source.storage, "setItem").mockImplementation(() => { throw new Error("Quota"); });
    source.store.getState().updateDraft(source.draft, { workingView: "Only retained in this tab" });
    const file = createInvestigationBackup(source.store.getState(), [source.investigationId]);
    expect([file.records.find((item) => item.record.id === source.draft)?.persistenceAtExport, file.warnings.length > 0,
      parseInvestigationBackup(JSON.stringify(file)).records.find((item) => item.record.id === source.draft)?.record.content.workingView]).toEqual(["unsaved", true, "Only retained in this tab"]);
  });
  it("rejects a vanished selection rather than exporting a different scope", () => {
    expect(() => createInvestigationBackup(original().store.getState(), ["missing"])).toThrow(/no longer available/);
  });
  it.each(["future", "duplicate", "unknown-field", "reserved-id", "extra-source-metadata", "nonfinite"])("rejects %s without silently changing the supplied record", (mutation) => {
    const file = structuredClone(original().backup);
    if (mutation === "future") (file as { schemaVersion: number }).schemaVersion = 2;
    if (mutation === "duplicate") file.records.push(file.records[0]);
    if (mutation === "unknown-field") Object.assign(file.records[0].record, { unexplained: "Preserve this" });
    if (mutation === "reserved-id") file.records[0].record.id = "__proto__";
    if (mutation === "extra-source-metadata") {
      const attachment = file.records.find((item) => item.record.content.attachments.length)!.record.content.attachments[0];
      if (attachment.snapshot.kind === "pin") Object.assign(attachment.snapshot.pin, { unexplained: "Never discard a source field" });
    }
    if (mutation === "nonfinite") Object.assign(file.records[0].record.content, { workingView: Number.POSITIVE_INFINITY });
    expect(normalizeInvestigationBackup(file)).toBeNull();
  });
  it("extracts the exact Markdown record while keeping fake source headings literal", () => {
    const source = original(), record = structuredClone(source.store.getState().versions[source.first]);
    record.content.workingView = '## Exact investigation record\n\n```text\n{"fake":"record"}\n```\n<script>alert(1)</script>';
    const file = parseInvestigationBackup(investigationMarkdown(record, "saved"));
    expect([file.scope, file.records[0].record, file.records[0].persistenceAtExport]).toEqual(["single-record", record, "unconfirmed"]);
  });
  it("rejects ambiguous top-level Markdown records", () => {
    const source = original(), markdown = investigationMarkdown(source.store.getState().versions[source.first], "saved");
    expect(() => parseInvestigationBackup(markdown + markdown)).toThrow(/unambiguous/);
  });
  it("rejects a truncated Markdown record", () => {
    const source = original(), markdown = investigationMarkdown(source.store.getState().versions[source.first], "saved");
    expect(() => parseInvestigationBackup(markdown.slice(0, -5))).toThrow(/cut off/);
  });
  it("rejects oversized files before parsing their content", () => {
    expect(() => parseInvestigationBackup(" ".repeat(INVESTIGATION_BACKUP_LIMIT + 1))).toThrow(/25 MB/);
  });
});

describe("reviewed local recovery", () => {
  it("restores three investigations in one additive write and continues their original history after reload", () => {
    const source = original(), target = memoryStorage(), destination = createInvestigationStore(() => target), writes = vi.spyOn(target, "setItem");
    const preview = destination.getState().previewRestore(source.backup, source.ids);
    expect(target.length).toBe(0);
    expect(destination.getState().restoreBackup(preview).status).toBe("restored");
    expect(writes.mock.calls.map(([key]) => key.startsWith(INVESTIGATION_RESTORE_PREFIX))).toEqual([true]);
    const reader = createInvestigationStore(() => target);
    expect([...Object.values(reader.getState().drafts), ...Object.values(reader.getState().versions)].sort((a, b) => a.id.localeCompare(b.id))).toEqual(source.backup.records.map((item) => item.record));
    const continued = reader.getState().resumeDraft(source.draft)!;
    reader.getState().updateDraft(continued, { workingView: "Recovered and continued" });
    const saved = reader.getState().saveUpdate(continued);
    expect([saved.status, reader.getState().versions[saved.versionId!].parentVersionIds, reader.getState().drafts[source.draft].content.workingView,
      reader.getState().versions[source.first].content.attachments]).toEqual(["saved", [source.second], "Later conclusion", source.store.getState().versions[source.first].content.attachments]);
  });
  it("reimporting an identical file adds no records or storage writes", () => {
    const source = original(), target = memoryStorage(), destination = createInvestigationStore(() => target);
    destination.getState().restoreBackup(destination.getState().previewRestore(source.backup, source.ids));
    const before = bytes(target), preview = destination.getState().previewRestore(source.backup, source.ids);
    expect([preview.rows.reduce((sum, row) => sum + row.duplicates, 0), destination.getState().restoreBackup(preview).recordsAdded, bytes(target)]).toEqual([source.backup.records.length, 0, before]);
  });
  it("requires a fresh review after the destination draft changes", () => {
    const source = original(), preview = source.store.getState().previewRestore(source.backup, source.ids);
    source.store.getState().updateDraft(source.draft, { question: "Changed while reviewing" }); const before = bytes(source.storage);
    expect([source.store.getState().restoreBackup(preview).status, bytes(source.storage)]).toEqual(["review", before]);
  });
  it("leaves an existing same-identity draft and the recovery file unchanged when their content conflicts", () => {
    const source = original(), file = JSON.stringify(source.backup);
    source.store.getState().updateDraft(source.draft, { workingView: "New active work" });
    const before = bytes(source.storage), preview = source.store.getState().previewRestore(source.backup, [source.investigationId]);
    expect([preview.canRestore, preview.rows[0].conflicts, source.store.getState().restoreBackup(preview).status, bytes(source.storage), JSON.stringify(source.backup)]).toEqual([false, [source.draft], "invalid", before, file]);
  });
  it("preserves an explicitly removed draft instead of resurrecting it from an old file", () => {
    const source = original(); source.store.getState().discardDraft(source.draft);
    const preview = source.store.getState().previewRestore(source.backup, [source.investigationId]);
    expect([preview.canRestore, preview.rows[0].conflicts]).toEqual([false, [source.draft]]);
  });
  it("recovers a missing parent later and makes the original imported update continuable", () => {
    const source = original(), target = memoryStorage(), destination = createInvestigationStore(() => target);
    const later = parseInvestigationBackup(investigationMarkdown(source.store.getState().versions[source.second], "saved"));
    expect(destination.getState().restoreBackup(destination.getState().previewRestore(later, [source.investigationId])).status).toBe("incomplete");
    expect(destination.getState().reviseVersion(source.second)).toBeNull();
    const earlier = parseInvestigationBackup(investigationMarkdown(source.store.getState().versions[source.first], "saved"));
    expect(destination.getState().restoreBackup(destination.getState().previewRestore(earlier, [source.investigationId])).status).toBe("restored");
    expect(destination.getState().reviseVersion(source.second)).toBeTruthy();
  });
  it.each(["wrong-company", "cycle", "generation"])("blocks contradictory %s ancestry before mutation", (mutation) => {
    const source = original(), file = structuredClone(source.backup), target = memoryStorage(), destination = createInvestigationStore(() => target);
    const second = file.records.find((item) => item.record.id === source.second)!.record;
    if (!("generation" in second)) throw new Error("Version required");
    if (mutation === "wrong-company") second.ticker = "AAPL";
    if (mutation === "cycle") { second.generation = 1; const first = file.records.find((item) => item.record.id === source.first)!.record; if ("generation" in first) first.parentVersionIds = [second.id]; }
    if (mutation === "generation") second.generation = 9;
    const preview = destination.getState().previewRestore(file, source.ids);
    expect([preview.canRestore, destination.getState().restoreBackup(preview).status, target.length]).toEqual([false, "invalid", 0]);
  });
  it.each(["throw", "no-op"])("retains the reviewed file through a %s write failure and retries without duplication", (failure) => {
    const source = original(), target = memoryStorage(), destination = createInvestigationStore(() => target);
    const preview = destination.getState().previewRestore(source.backup, source.ids), write = vi.spyOn(target, "setItem").mockImplementation(() => { if (failure === "throw") throw new Error("Quota"); });
    expect(destination.getState().restoreBackup(preview).status).toBe("unconfirmed");
    expect(target.length).toBe(0);
    write.mockRestore();
    expect([destination.getState().restoreBackup(preview).status, destination.getState().restoreBackup(preview).status, target.length]).toEqual(["restored", "restored", 1]);
  });
  it("recognizes an atomic write that succeeded before acknowledgement failed", () => {
    const source = original(), target = memoryStorage(), destination = createInvestigationStore(() => target);
    const preview = destination.getState().previewRestore(source.backup, source.ids), setter = target.setItem.bind(target);
    const write = vi.spyOn(target, "setItem").mockImplementation((key, raw) => { setter(key, raw); throw new Error("Acknowledgement lost"); });
    expect(destination.getState().restoreBackup(preview).status).toBe("unconfirmed"); write.mockRestore();
    expect([destination.getState().restoreBackup(preview).status, target.length]).toEqual(["restored", 1]);
  });
  it("preserves a concurrently arriving native record and the complete recovery batch without choosing between conflicting content", () => {
    const source = original(), target = memoryStorage(), destination = createInvestigationStore(() => target), setter = target.setItem.bind(target);
    const preview = destination.getState().previewRestore(source.backup, source.ids);
    const conflicting = structuredClone(source.store.getState().versions[source.first]); conflicting.content.workingView = "Concurrent original-key payload";
    vi.spyOn(target, "setItem").mockImplementation((key, raw) => { setter(INVESTIGATION_VERSION_PREFIX + conflicting.id, JSON.stringify(conflicting)); setter(key, raw); });
    expect(destination.getState().restoreBackup(preview).status).toBe("unconfirmed");
    const reloaded = createInvestigationStore(() => target).getState();
    expect([JSON.parse(target.getItem(INVESTIGATION_VERSION_PREFIX + conflicting.id)!).content.workingView,
      bytes(target).some(([key, raw]) => key!.startsWith(INVESTIGATION_RESTORE_PREFIX) && raw!.includes("Original conclusion")), reloaded.versions[conflicting.id], reloaded.issues.length > 0]).toEqual(["Concurrent original-key payload", true, undefined, true]);
  });
  it("preserves both concurrent restoration payloads when the same identity disagrees", () => {
    const source = original(), target = memoryStorage(), left = createInvestigationStore(() => target), right = createInvestigationStore(() => target);
    const other = structuredClone(source.backup); other.records.find((item) => item.record.id === source.first)!.record.content.workingView = "Other recovery file";
    const firstReview = left.getState().previewRestore(source.backup, source.ids), secondReview = right.getState().previewRestore(other, source.ids);
    const setter = target.setItem.bind(target); let raced = false;
    vi.spyOn(target, "setItem").mockImplementation((key, raw) => { if (!raced) { raced = true; right.getState().restoreBackup(secondReview); } setter(key, raw); });
    expect(left.getState().restoreBackup(firstReview).status).toBe("unconfirmed");
    expect([target.length, createInvestigationStore(() => target).getState().versions[source.first]]).toEqual([2, undefined]);
  });
  it("blocks a copied or mutated preview object even when its file looks valid", () => {
    const source = original(), target = memoryStorage(), destination = createInvestigationStore(() => target);
    const preview = destination.getState().previewRestore(source.backup, source.ids);
    expect([destination.getState().restoreBackup(structuredClone(preview)).status, target.length]).toEqual(["invalid", 0]);
  });
  it("does not overwrite unrelated storage while restoring a selected investigation", () => {
    const source = original(), target = memoryStorage(); target.setItem("personal-company-note", "Keep my separate research");
    const destination = createInvestigationStore(() => target);
    destination.getState().restoreBackup(destination.getState().previewRestore(source.backup, [source.investigationId]));
    expect([target.getItem("personal-company-note"), investigationViews(destination.getState().drafts, destination.getState().versions).map((view) => view.id)]).toEqual(["Keep my separate research", [source.investigationId]]);
  });
});
