import { create } from "zustand";
import {
  emptyInvestigationContent, investigationViews, normalizeInvestigationDraft,
  normalizeInvestigationVersion, validInvestigationId, validInvestigationTicker, INVESTIGATION_RECORD_LIMIT,
  investigationSchemaVersion, normalizeInvestigationContent,
  type InvestigationAttachment, type InvestigationContent, type InvestigationDraft, type InvestigationVersion,
  type InvestigationPersistence, type SaveResult,
} from "./investigationModels";
import {
  INVESTIGATION_RESTORE_PREFIX, INVESTIGATION_BACKUP_LIMIT, normalizeInvestigationBackup, normalizeInvestigationRestoreBatch, parseInvestigationJson,
  sameInvestigationJson, investigationAncestryProblems, restoreRows, normalizeInvestigationSourceReceiptBinding,
  type InvestigationBackup, type InvestigationBackupRecord, type InvestigationRestoreBatch,
  type InvestigationRestorePreview, type InvestigationRestoreResult, type InvestigationSourceReceiptBinding,
} from "./investigationTransfer";

// Key names remain stable across envelope versions. Reading old records never
// migrates their bytes; calendar research uses schema 3 when explicitly added.
export const INVESTIGATION_DRAFT_PREFIX = "fa-investigation-draft-v1:";
export const INVESTIGATION_VERSION_PREFIX = "fa-investigation-update-v1:";
const storageWarning = "Investigation changes remain in this tab, but browser storage is unavailable or full. Export your investigation before closing, then retry saving.";
const recoveryWarning = "Some investigation records are unreadable or missing. Their stored bytes are untouched; retained content remains available for inspection and export.";
const conflictWarning = "Another update was saved for this investigation. Both versions and your draft are preserved. Review the current updates before combining them.";
type DraftRemoval = { schemaVersion: 1 | 2; id: string; deleted: true };
type DraftRecord = InvestigationDraft | DraftRemoval;
interface PendingVersion { version: InvestigationVersion; draftId: string }
interface ReadSnapshot {
  drafts: Record<string, InvestigationDraft>;
  versions: Record<string, InvestigationVersion>;
  raw: Map<string, string | null>;
  deletedDrafts: Set<string>;
  invalid: Set<string>;
  readable: boolean;
}
export interface InvestigationSourceSavePreview {
  candidate: InvestigationDraft;
  currentTarget: InvestigationDraft | InvestigationVersion | null;
  canCommit: boolean; alreadySaved: boolean; message: string;
}
export interface InvestigationSourceSaveResult {
  status: "saved" | "unconfirmed" | "review" | "invalid"; message: string; draft?: InvestigationDraft;
}
export interface InvestigationState {
  drafts: Record<string, InvestigationDraft>;
  versions: Record<string, InvestigationVersion>;
  persistence: Record<string, InvestigationPersistence>;
  issues: string[];
  createInvestigation: (ticker: string, initial?: Partial<InvestigationContent>) => string | null;
  resumeDraft: (draftId: string) => string | null;
  reviseVersion: (versionId: string) => string | null;
  updateDraft: (draftId: string, patch: Partial<InvestigationContent>) => boolean;
  attachSnapshot: (draftId: string, attachment: InvestigationAttachment) => boolean;
  removeAttachment: (draftId: string, attachmentId: string) => boolean;
  saveUpdate: (draftId: string) => SaveResult;
  combineDraft: (draftId: string, reviewedHeadIds: string[]) => boolean;
  discardDraft: (draftId: string) => boolean;
  hydrate: () => void;
  retryPersistence: () => void;
  sourceSaveTarget: (id: string) => { record: InvestigationDraft | InvestigationVersion | null; reviewDraft?: InvestigationDraft };
  sourceSaveSignature: (investigationId: string) => string;
  previewSourceSave: (candidate: InvestigationDraft, target: InvestigationDraft | InvestigationVersion | null) => InvestigationSourceSavePreview;
  commitSourceSave: (preview: InvestigationSourceSavePreview) => InvestigationSourceSaveResult;
  confirmSourceSave: (preview: InvestigationSourceSavePreview) => InvestigationSourceSaveResult;
  previewRestore: (backup: InvestigationBackup, investigationIds: string[], sourceReceipt?: InvestigationSourceReceiptBinding) => InvestigationRestorePreview;
  restoreBackup: (preview: InvestigationRestorePreview) => InvestigationRestoreResult;
}

function freeze<T>(value: T): T {
  if (value && typeof value === "object" && !Object.isFrozen(value)) {
    Object.values(value).forEach(freeze); Object.freeze(value);
  }
  return value;
}
const sameIds = (left: string[], right: string[]) => left.length === right.length && [...left].sort().every((id, index) => id === [...right].sort()[index]);
const uuid = (prefix: string) => `${prefix}-${crypto.randomUUID()}`;

function readSnapshot(storage: () => Storage): ReadSnapshot {
  const result: ReadSnapshot = { drafts: {}, versions: {}, raw: new Map(), deletedDrafts: new Set(), invalid: new Set(), readable: true };
  try {
    const saved = storage();
    const keys: string[] = [];
    for (let index = 0; index < saved.length; index += 1) {
      const key = saved.key(index);
      if (key && (key.startsWith(INVESTIGATION_DRAFT_PREFIX) || key.startsWith(INVESTIGATION_VERSION_PREFIX) || key.startsWith(INVESTIGATION_RESTORE_PREFIX))) keys.push(key);
    }
    const restored: Array<{ key: string; item: InvestigationBackupRecord }> = [];
    for (const key of keys) {
      try {
        const raw = saved.getItem(key); result.raw.set(key, raw);
        if (raw === null) continue;
        if (key.startsWith(INVESTIGATION_RESTORE_PREFIX)) {
          if (raw.length > INVESTIGATION_BACKUP_LIMIT + 4096) throw new Error("Oversized restore");
          const batch = normalizeInvestigationRestoreBatch(parseInvestigationJson(raw));
          if (!batch || batch.id !== key.slice(INVESTIGATION_RESTORE_PREFIX.length)) throw new Error("Invalid restore");
          batch.backup.records.forEach((item) => restored.push({ key, item }));
          continue;
        }
        if (raw.length > INVESTIGATION_RECORD_LIMIT) throw new Error("Oversized record");
        // Duplicate decoded source fields are ambiguous in native records as
        // well as backups. Preserve their bytes for recovery, never pick one.
        const value: unknown = parseInvestigationJson(raw);
        const draft = key.startsWith(INVESTIGATION_DRAFT_PREFIX);
        const id = key.slice((draft ? INVESTIGATION_DRAFT_PREFIX : INVESTIGATION_VERSION_PREFIX).length);
        if (!validInvestigationId(id)) throw new Error("Invalid record identity");
        if (draft && value && typeof value === "object" && "deleted" in value && value.deleted === true
          && "id" in value && value.id === id && "schemaVersion" in value && (value.schemaVersion === 1 || value.schemaVersion === 2)
          && Object.keys(value).every((field) => ["schemaVersion", "id", "deleted"].includes(field))) {
          result.deletedDrafts.add(id); continue;
        }
        if (draft) {
          const record = normalizeInvestigationDraft(value);
          if (!record || record.id !== id) throw new Error("Invalid draft");
          result.drafts[id] = freeze(record);
        } else {
          const record = normalizeInvestigationVersion(value);
          if (!record || record.id !== id) throw new Error("Invalid update");
          result.versions[id] = freeze(record);
        }
      } catch { result.invalid.add(key); }
    }
    // Restores append one immutable batch under a new UUID. They never write
    // another editor's draft/update key. Colliding payloads remain in their
    // original storage records; a fresh reader refuses to pick either as true.
    const conflicts = new Set<string>();
    for (const { key, item } of restored) {
      const { record, kind } = item, id = record.id;
      const destination = kind === "draft" ? result.drafts : result.versions;
      const other = kind === "draft" ? result.versions : result.drafts;
      const nativeKey = (kind === "draft" ? INVESTIGATION_DRAFT_PREFIX : INVESTIGATION_VERSION_PREFIX) + id;
      const otherNativeKey = (kind === "draft" ? INVESTIGATION_VERSION_PREFIX : INVESTIGATION_DRAFT_PREFIX) + id;
      if (conflicts.has(id) || result.invalid.has(nativeKey) || result.invalid.has(otherNativeKey) || result.deletedDrafts.has(id) || other[id]
        || destination[id] && !sameInvestigationJson(destination[id], record)) {
        conflicts.add(id); result.invalid.add(key); result.invalid.add(nativeKey);
        // Omit the ambiguous identity from the readable index; both original
        // payloads stay intact in storage and their original recovery files.
        delete result.drafts[id]; delete result.versions[id]; continue;
      }
      if (kind === "draft") result.drafts[id] = freeze(record as InvestigationDraft);
      else result.versions[id] = freeze(record as InvestigationVersion);
    }
  } catch { result.readable = false; }
  return result;
}

/** Append-only updates and editor-owned drafts need no shared mutable head key.
 * A race can create two explicit heads, but cannot overwrite either update. */
export function createInvestigationStore(storage: () => Storage = () => localStorage) {
  return create<InvestigationState>()((set, get) => {
    let snapshot = readSnapshot(storage);
    const ownedDrafts = new Set<string>();
    const resumedDrafts = new Map<string, { signature: string; draftId: string }>();
    const pendingDrafts = new Map<string, DraftRecord>();
    const pendingVersions = new Map<string, PendingVersion>();
    const problems = new Map<string, string>();
    const restoreReviews = new WeakMap<InvestigationRestorePreview, { signature: string; batch: InvestigationRestoreBatch; attempted: boolean }>();
    const sourceSaveReviews = new WeakMap<InvestigationSourceSavePreview, { signature: string }>();
    if (!snapshot.readable) problems.set("read", storageWarning);
    else if (snapshot.invalid.size) problems.set("read", recoveryWarning);
    const publish = (patch: Partial<InvestigationState> = {}) => set({ ...patch, issues: [...new Set(problems.values())] });
    const fail = (key: string, message: string) => { problems.set(key, message); publish(); return false; };
    const confirmedVersions = () => Object.fromEntries(Object.entries(get().versions).filter(([id]) => get().persistence[id] === "saved"));
    const currentView = (investigationId: string) => investigationViews({}, confirmedVersions()).find((view) => view.id === investigationId);
    const historyAvailable = (investigationId: string) => {
      const all = investigationViews(get().drafts, get().versions).find((view) => view.id === investigationId);
      return !all?.hasIncompleteHistory && !(all?.versions.some((version) => get().persistence[version.id] === "unconfirmed"));
    };
    const mark = (id: string, status: InvestigationPersistence) => publish({ persistence: { ...get().persistence, [id]: status } });

    const persistDraft = (id: string): boolean => {
      const record = pendingDrafts.get(id);
      if (!record) return get().persistence[id] === "saved";
      const key = INVESTIGATION_DRAFT_PREFIX + id;
      try {
        const saved = storage(), existing = saved.getItem(key), expected = snapshot.raw.get(key) ?? null;
        const raw = JSON.stringify(record);
        if (existing !== null && existing !== expected && existing !== raw) {
          problems.set(id, "This draft changed outside this editor. Your local draft remains available; reopen the other draft separately.");
          mark(id, "unsaved"); return false;
        }
        if (snapshot.invalid.has(key)) { problems.set(id, recoveryWarning); mark(id, "unconfirmed"); return false; }
        saved.setItem(key, raw);
        if (saved.getItem(key) !== raw) throw new Error("Write not confirmed");
        snapshot.raw.set(key, raw); pendingDrafts.delete(id); problems.delete(id);
        if ("deleted" in record) {
          const drafts = { ...get().drafts }; delete drafts[id]; ownedDrafts.delete(id); publish({ drafts });
        }
        mark(id, "saved"); return true;
      } catch { problems.set(id, storageWarning); mark(id, "unsaved"); return false; }
    };
    const storeDraft = (candidate: InvestigationDraft): boolean => {
      const draft = normalizeInvestigationDraft({ ...candidate, schemaVersion: investigationSchemaVersion(candidate.content) });
      if (!draft) return fail(candidate.id, "This draft is incomplete or exceeds the visible field or attachment limits. No text was truncated.");
      const kept = freeze(draft);
      pendingDrafts.set(draft.id, kept);
      publish({ drafts: { ...get().drafts, [draft.id]: kept }, persistence: { ...get().persistence, [draft.id]: "unsaved" } });
      persistDraft(draft.id); return true;
    };
    const newDraft = (candidate: Omit<InvestigationDraft, "schemaVersion" | "id" | "updatedAt">): string | null => {
      const id = uuid("draft"); ownedDrafts.add(id);
      return storeDraft({ schemaVersion: 2, id, updatedAt: new Date().toISOString(), ...candidate }) ? id : null;
    };

    const hydrate = () => {
      const incoming = readSnapshot(storage);
      if (!incoming.readable) {
        problems.set("read", storageWarning);
        publish({ persistence: Object.fromEntries(Object.entries(get().persistence).map(([id, status]) => [id, status === "unsaved" ? status : "unconfirmed"])) }); return;
      }
      if (incoming.invalid.size) problems.set("read", recoveryWarning); else problems.delete("read");
      const drafts = { ...incoming.drafts }, versions = { ...incoming.versions };
      const protectedDraftRaw = new Map<string, string | null>();
      const persistence: Record<string, InvestigationPersistence> = {};
      for (const id of [...Object.keys(drafts), ...Object.keys(versions)]) persistence[id] = "saved";
      for (const [id, version] of Object.entries(get().versions)) {
        if (pendingVersions.has(id)) { versions[id] = version; persistence[id] = "unsaved"; continue; }
        if (!incoming.versions[id] || JSON.stringify(incoming.versions[id]) !== JSON.stringify(version)) {
          // A previously confirmed immutable update is never replaced by a
          // changed record or silently forgotten after a failed re-read.
          versions[id] = version; persistence[id] = "unconfirmed"; problems.set(id, recoveryWarning);
        } else problems.delete(id);
      }
      for (const [id, draft] of Object.entries(get().drafts)) {
        if (pendingDrafts.has(id)) {
          const key = INVESTIGATION_DRAFT_PREFIX + id;
          const previous = snapshot.raw.get(key) ?? null, current = incoming.raw.get(key) ?? null;
          if (ownedDrafts.has(id) && current !== previous && current !== JSON.stringify(pendingDrafts.get(id))) protectedDraftRaw.set(key, previous);
          drafts[id] = draft; persistence[id] = "unsaved"; continue;
        }
        if (incoming.deletedDrafts.has(id)) continue;
        if (!incoming.drafts[id]) { drafts[id] = draft; persistence[id] = "unconfirmed"; problems.set(id, recoveryWarning); }
        else if (ownedDrafts.has(id) && JSON.stringify(incoming.drafts[id]) !== JSON.stringify(draft)) {
          protectedDraftRaw.set(INVESTIGATION_DRAFT_PREFIX + id, snapshot.raw.get(INVESTIGATION_DRAFT_PREFIX + id) ?? null);
          drafts[id] = draft; persistence[id] = "unconfirmed"; problems.set(id, "This editor's draft changed elsewhere. Both the local content and external stored record are retained.");
        } else problems.delete(id);
      }
      // Keep the old comparison boundary for a conflicted editor key.
      // Adopting the external raw bytes here would authorize a later overwrite.
      for (const [key, raw] of protectedDraftRaw) incoming.raw.set(key, raw);
      snapshot = incoming;
      for (const view of investigationViews(drafts, versions)) {
        if (view.hasIncompleteHistory) {
          problems.set("history:" + view.id, "This investigation has incomplete or conflicting version ancestry. Its readable content is retained; save and combine are unavailable until its history can be confirmed.");
          for (const version of view.versions) if (persistence[version.id] === "saved") persistence[version.id] = "unconfirmed";
        } else problems.delete("history:" + view.id);
        if (view.hasConcurrentUpdates) problems.set("heads:" + view.id, conflictWarning); else problems.delete("heads:" + view.id);
      }
      publish({ drafts, versions, persistence });
    };

    const transferRecords = (): InvestigationBackupRecord[] => [
      ...Object.values(get().drafts).map((record) => ({ kind: "draft" as const, record, persistenceAtExport: get().persistence[record.id] ?? "unconfirmed" as const })),
      ...Object.values(get().versions).map((record) => ({ kind: "version" as const, record, persistenceAtExport: get().persistence[record.id] ?? "unconfirmed" as const })),
    ];
    const restoreSignature = (ids: string[]) => JSON.stringify({
      records: transferRecords().filter((item) => ids.includes(item.record.investigationId)).sort((left, right) => left.record.id.localeCompare(right.record.id)),
      invalid: [...snapshot.invalid].sort(), deleted: [...snapshot.deletedDrafts].sort(), readable: snapshot.readable,
    });
    const blockedRestoreIds = () => {
      const blocked = new Set([...snapshot.deletedDrafts, ...pendingDrafts.keys(), ...pendingVersions.keys()]);
      for (const key of snapshot.invalid) {
        if (key.startsWith(INVESTIGATION_DRAFT_PREFIX)) blocked.add(key.slice(INVESTIGATION_DRAFT_PREFIX.length));
        if (key.startsWith(INVESTIGATION_VERSION_PREFIX)) blocked.add(key.slice(INVESTIGATION_VERSION_PREFIX.length));
      }
      for (const { kind, record } of transferRecords()) {
        const incoming = kind === "draft" ? snapshot.drafts[record.id] : snapshot.versions[record.id];
        if (incoming && !sameInvestigationJson(incoming, record)) blocked.add(record.id);
      }
      return blocked;
    };
    const sourceSaveTarget = (id: string) => {
      hydrate();
      const record = get().drafts[id] ?? get().versions[id] ?? null;
      const resumed = resumedDrafts.get(id), editor = resumed && get().drafts[resumed.draftId];
      // A source action must expose later edits in an already resumed editor,
      // without writing an empty clone simply to discover those edits.
      return { record, ...(editor && record && !sameInvestigationJson(editor.content, record.content) ? { reviewDraft: editor } : {}) };
    };
    const sourceSaveSignature = (investigationId: string) => { hydrate(); return restoreSignature([investigationId]); };
    const sourceReviewSignature = (candidate: InvestigationDraft) => {
      const value = JSON.parse(restoreSignature([candidate.investigationId]));
      value.records = value.records.filter((item: InvestigationBackupRecord) => item.record.id !== candidate.id);
      return JSON.stringify(value);
    };
    const previewSourceSave = (value: InvestigationDraft, target: InvestigationDraft | InvestigationVersion | null): InvestigationSourceSavePreview => {
      hydrate();
      const candidate = normalizeInvestigationDraft(value);
      if (!candidate || !sameInvestigationJson(candidate, value)) throw new Error("The complete proposed draft is invalid. No research was changed.");
      const currentTarget = target ? get().drafts[target.id] ?? get().versions[target.id] ?? null : null;
      const existing = get().drafts[candidate.id], blocked = blockedRestoreIds();
      const alreadySaved = !!snapshot.drafts[candidate.id] && sameInvestigationJson(snapshot.drafts[candidate.id], candidate)
        && get().persistence[candidate.id] === "saved" && !blocked.has(candidate.id);
      const parents = candidate.baseVersionIds.every((id) => get().versions[id]?.investigationId === candidate.investigationId
        && get().versions[id]?.ticker === candidate.ticker && get().persistence[id] === "saved");
      const validTarget = target ? !!currentTarget && currentTarget.investigationId === candidate.investigationId
        && currentTarget.ticker === candidate.ticker && get().persistence[target.id] === "saved" && !blocked.has(target.id)
        : !transferRecords().some((item) => item.record.investigationId === candidate.investigationId && item.record.id !== candidate.id);
      const canCommit = snapshot.readable && !blocked.has(candidate.id) && !get().versions[candidate.id]
        && (!existing || alreadySaved) && validTarget && parents && historyAvailable(candidate.investigationId);
      const preview = freeze({ candidate: structuredClone(candidate), currentTarget: currentTarget ? structuredClone(currentTarget) : null,
        canCommit, alreadySaved, message: canCommit ? alreadySaved ? "This exact complete draft is already saved. Its original files still need a fresh check."
          : "This saves a separate complete draft from the selected starting point. Earlier work stays available."
          : "The destination, result identity or parent history cannot be confirmed. Existing research and the proposed draft remain unchanged." });
      sourceSaveReviews.set(preview, { signature: sourceReviewSignature(candidate) });
      return preview;
    };
    const commitSourceSave = (preview: InvestigationSourceSavePreview): InvestigationSourceSaveResult => {
      const review = sourceSaveReviews.get(preview);
      if (!review || !preview.canCommit) return { status: "invalid", message: "Review a valid complete proposed draft before saving it." };
      hydrate();
      const candidate = preview.candidate, existing = snapshot.drafts[candidate.id];
      // The operation's own result is excluded from the review fingerprint;
      // changes to its starting record, parents or siblings still require a
      // fresh review, including during final source readback after the write.
      if (review.signature !== sourceReviewSignature(candidate)) return { status: "review", message: "Research changed after review. Review the retained proposal and current destination again before saving." };
      if (existing && sameInvestigationJson(existing, candidate) && get().persistence[candidate.id] === "saved") return { status: "saved", draft: existing, message: "The exact complete draft was already saved and has been checked again." };
      try {
        const saved = storage(), key = INVESTIGATION_DRAFT_PREFIX + candidate.id, raw = JSON.stringify(candidate), previous = saved.getItem(key);
        if (previous !== null && previous !== raw) return { status: "invalid", message: "The proposed result identity already has different research. It was left unchanged." };
        // A stable operation-derived identity makes a lost acknowledgement
        // retry idempotent. Never overwrite another editor's mutable key.
        if (previous === null) saved.setItem(key, raw);
        if (saved.getItem(key) !== raw) throw new Error("Source-save readback failed");
        ownedDrafts.add(candidate.id); hydrate();
        if (!sameInvestigationJson(snapshot.drafts[candidate.id], candidate) || get().persistence[candidate.id] !== "saved") throw new Error("Complete result not confirmed");
        return { status: "saved", draft: get().drafts[candidate.id], message: "The complete separate draft was saved and read back. Earlier work is retained." };
      } catch { return { status: "unconfirmed", message: "The browser did not confirm this draft save. The retained proposal keeps the same result identity; review it and retry without creating a duplicate." }; }
    };
    const confirmSourceSave = (preview: InvestigationSourceSavePreview): InvestigationSourceSaveResult => {
      const review = sourceSaveReviews.get(preview);
      if (!review || !preview.canCommit) return { status: "invalid", message: "Review the exact proposed draft before confirming its save." };
      hydrate();
      const candidate = preview.candidate;
      if (review.signature !== sourceReviewSignature(candidate)) return { status: "review", message: "Research changed during source readback. Review the retained proposal and current destination again before confirming this save." };
      const existing = snapshot.drafts[candidate.id];
      // Confirmation never calls the append path. A deleted or altered result
      // stays deleted/altered even if source readback yielded or its view closed.
      if (!snapshot.readable || !existing || !sameInvestigationJson(existing, candidate)
        || get().persistence[candidate.id] !== "saved" || blockedRestoreIds().has(candidate.id)) return { status: "unconfirmed", message: "The exact result draft is missing, changed or unreadable after source checks. It was not recreated. The original save attempt remains available for fresh review." };
      return { status: "saved", draft: existing, message: "The exact complete draft was read back without changing research." };
    };
    const previewRestore = (candidate: InvestigationBackup, investigationIds: string[], suppliedReceipt?: InvestigationSourceReceiptBinding): InvestigationRestorePreview => {
      hydrate();
      const sourceReceipt = suppliedReceipt === undefined ? undefined : normalizeInvestigationSourceReceiptBinding(suppliedReceipt);
      if (sourceReceipt === null) throw new Error("The original-source recovery binding is invalid. Review the recovery file again.");
      const backup = normalizeInvestigationBackup(candidate), ids = [...new Set(investigationIds)].sort();
      if (!backup || !ids.length || ids.some((id) => !validInvestigationId(id) || !backup.records.some((item) => item.record.investigationId === id))) throw new Error("Choose readable investigations from the recovery file before reviewing a restore.");
      const selected = { ...backup, records: backup.records.filter((item) => ids.includes(item.record.investigationId)) };
      const blocked = blockedRestoreIds();
      for (const { kind, record } of selected.records) {
        const retained = kind === "draft" ? get().drafts[record.id] : get().versions[record.id];
        if (retained && !sameInvestigationJson(retained, record)) blocked.add(record.id);
      }
      const rows = restoreRows(selected, { ...get(), drafts: snapshot.drafts, versions: snapshot.versions }, blocked);
      const selectedRecordIds = new Set(selected.records.map((item) => item.record.id));
      const combined = [...transferRecords().filter((item) => !selectedRecordIds.has(item.record.id)), ...selected.records];
      const ancestry = investigationAncestryProblems(combined, new Set(ids));
      const warnings = [...selected.warnings, ...ancestry.invalid];
      if (ancestry.missing.length) warnings.push("Some parent updates are missing. The retained records can be inspected, but incomplete history cannot be continued until those updates are recovered.");
      if (rows.some((row) => row.concurrentUpdates)) warnings.push("Separate current updates will remain separate. Review them before combining their histories.");
      if (!snapshot.readable) warnings.push("Browser storage cannot be read. Restore is unavailable until storage can be checked.");
      if (snapshot.invalid.size) warnings.push("Some existing browser records are unreadable. Their original data will remain untouched.");
      const preview = freeze({ id: uuid("restore-review"), backup: selected, investigationIds: ids, rows, warnings,
        ...(sourceReceipt ? { sourceReceipt } : {}),
        canRestore: snapshot.readable && !ancestry.invalid.length && rows.every((row) => !row.conflicts.length) });
      const records = selected.records.filter((item) => {
        const existing = item.kind === "draft" ? snapshot.drafts[item.record.id] : snapshot.versions[item.record.id];
        return !existing || !sameInvestigationJson(existing, item.record);
      });
      const batch: InvestigationRestoreBatch = sourceReceipt
        ? { schemaVersion: 2, id: sourceReceipt.attemptId, restoredAt: new Date().toISOString(), backup: { ...selected, records }, sourceReceipt }
        : { schemaVersion: 1, id: uuid("restore"), restoredAt: new Date().toISOString(), backup: { ...selected, records } };
      restoreReviews.set(preview, { signature: restoreSignature(ids), attempted: false, batch });
      return preview;
    };
    const restoreBackup = (preview: InvestigationRestorePreview): InvestigationRestoreResult => {
      const review = restoreReviews.get(preview);
      const result = (status: InvestigationRestoreResult["status"], message: string): InvestigationRestoreResult => ({ status, message,
        recordsAdded: status === "restored" || status === "incomplete" ? review?.batch.backup.records.length ?? 0 : 0,
        duplicates: preview.rows.reduce((sum, row) => sum + row.duplicates, 0) });
      if (!review || !preview.canRestore) return result("invalid", "Review a valid restore selection before adding any research.");
      hydrate();
      const complete = () => snapshot.readable && preview.backup.records.every(({ kind, record }) => {
        const stored = kind === "draft" ? snapshot.drafts[record.id] : snapshot.versions[record.id];
        return stored && sameInvestigationJson(stored, record) && !pendingDrafts.has(record.id) && !pendingVersions.has(record.id);
      });
      const confirmed = () => {
        const incomplete = investigationViews(snapshot.drafts, snapshot.versions).some((view) => preview.investigationIds.includes(view.id) && view.hasIncompleteHistory);
        return result(incomplete ? "incomplete" : "restored", incomplete
          ? "The selected records were recovered and read back, but parent history is incomplete. Keep the file and recover the missing updates before continuing this history."
          : "The complete selected records were restored and read back. Earlier sources and dates are preserved. Open a record to inspect it, then explicitly continue a working draft.");
      };
      // A write may have succeeded before its acknowledgement failed. Retry
      // checks the complete reviewed set before making any further write.
      if (review.attempted && complete()) return confirmed();
      if (review.signature !== restoreSignature(preview.investigationIds)) return result("review", "Research or storage changed after this preview. Review the latest restore preview before continuing; the file and existing work are preserved.");
      if (!review.batch.backup.records.length && complete()) return confirmed();
      try {
        const saved = storage(), key = INVESTIGATION_RESTORE_PREFIX + review.batch.id, raw = JSON.stringify(review.batch);
        const existing = saved.getItem(key);
        if (existing !== null && existing !== raw) return result("conflict", "This recovery attempt has different stored data. It was left untouched. Review the file again to prepare a separate recovery attempt.");
        review.attempted = true;
        // A single localStorage write is atomic. The unique immutable batch
        // avoids partial per-record writes and races over another editor's key.
        if (existing === null) saved.setItem(key, raw);
        if (saved.getItem(key) !== raw) throw new Error("Restore readback failed");
        hydrate();
        if (complete()) return confirmed();
        return result("unconfirmed", "The recovery data was written, but the complete selected records cannot be confirmed. Existing work and the recovery data remain intact. Keep the file and review the storage messages before retrying.");
      } catch {
        return result("unconfirmed", "Restore could not be confirmed because browser storage is unavailable or full. Keep this file; retry the reviewed restore when storage is available. No existing record was replaced.");
      }
    };

    const persistVersion = (pending: PendingVersion): SaveResult => {
      const { version, draftId } = pending;
      const key = INVESTIGATION_VERSION_PREFIX + version.id;
      try {
        const saved = storage(), raw = JSON.stringify(version), existing = saved.getItem(key);
        if (existing !== null && existing !== raw) {
          problems.set(version.id, "This update identity already has different or unreadable stored content. Neither version was overwritten; export the retained local update.");
          mark(version.id, "unconfirmed"); return { status: "conflict", versionId: version.id, message: problems.get(version.id) };
        }
        if (existing === null) saved.setItem(key, raw);
        if (saved.getItem(key) !== raw) throw new Error("Update not confirmed");
        pendingVersions.delete(version.id); problems.delete(version.id); snapshot.raw.set(key, raw);
        publish({ versions: { ...get().versions, [version.id]: freeze(version) }, persistence: { ...get().persistence, [version.id]: "saved" } });
        const draft = get().drafts[draftId];
        if (draft && ownedDrafts.has(draftId) && sameIds(draft.baseVersionIds, version.parentVersionIds)) {
          // Later draft edits survive completion of an earlier failed save.
          storeDraft({ ...draft, baseVersionIds: [version.id], updatedAt: new Date().toISOString() });
        }
        hydrate();
        const view = currentView(version.investigationId);
        if (get().persistence[version.id] !== "saved") return { status: "unsaved", versionId: version.id, message: recoveryWarning };
        return view?.hasConcurrentUpdates ? { status: "conflict", versionId: version.id, message: conflictWarning }
          : { status: "saved", versionId: version.id };
      } catch {
        problems.set(version.id, storageWarning); mark(version.id, "unsaved");
        return { status: "unsaved", versionId: version.id, message: storageWarning };
      }
    };

    const initialPersistence: Record<string, InvestigationPersistence> = Object.fromEntries([...Object.keys(snapshot.drafts), ...Object.keys(snapshot.versions)].map((id) => [id, "saved"]));
    for (const view of investigationViews(snapshot.drafts, snapshot.versions)) {
      if (view.hasIncompleteHistory) {
        problems.set("history:" + view.id, "This investigation's saved version ancestry is incomplete or conflicting. Readable content remains available for recovery.");
        view.versions.forEach((version) => { initialPersistence[version.id] = "unconfirmed"; });
      }
      if (view.hasConcurrentUpdates) problems.set("heads:" + view.id, conflictWarning);
    }
    return {
      drafts: snapshot.drafts, versions: snapshot.versions, persistence: initialPersistence, issues: [...new Set(problems.values())],
      sourceSaveTarget, sourceSaveSignature, previewSourceSave, commitSourceSave, confirmSourceSave,
      createInvestigation: (ticker, initial = {}) => {
        if (!validInvestigationTicker(ticker)) { fail("identity", "This company identity cannot be saved."); return null; }
        return newDraft({ investigationId: uuid("investigation"), ticker, baseVersionIds: [], content: { ...emptyInvestigationContent(), ...initial } });
      },
      resumeDraft: (id) => {
        hydrate(); const draft = get().drafts[id];
        if (!draft) { fail(id, "This draft is unavailable. Any unreadable stored record has been left untouched."); return null; }
        if (ownedDrafts.has(id) && !/changed (?:elsewhere|outside)/.test(problems.get(id) ?? "")) return id;
        const signature = JSON.stringify(draft), resumed = resumedDrafts.get(id);
        if (resumed?.signature === signature && get().drafts[resumed.draftId]) return resumed.draftId;
        const resumedId = newDraft({ investigationId: draft.investigationId, ticker: draft.ticker, baseVersionIds: [...draft.baseVersionIds], content: structuredClone(draft.content) });
        if (resumedId) resumedDrafts.set(id, { signature, draftId: resumedId });
        return resumedId;
      },
      reviseVersion: (id) => {
        hydrate(); const version = get().versions[id];
        if (!version || get().persistence[id] !== "saved") { fail(id, "This saved update cannot be confirmed. Its retained content remains available for export."); return null; }
        return newDraft({ investigationId: version.investigationId, ticker: version.ticker, baseVersionIds: [id], content: structuredClone(version.content) });
      },
      updateDraft: (id, patch) => {
        const draft = get().drafts[id];
        if (!draft || !ownedDrafts.has(id)) return fail(id, "Reopen this draft in this editor before changing it; another editor's draft is preserved separately.");
        const content = normalizeInvestigationContent({ ...draft.content, ...patch });
        if (!content) return fail(id, "This edit has incomplete research, missing linked sources or exceeds a field limit. Keep referenced sources or revise the question's links and review first. No research was shortened.");
        // A retained source ID must not acquire a different meaning when a
        // question is reviewed. Notes/classifications are editable separately.
        const changedAttachment = draft.content.attachments.some((previous) => {
          const next = content.attachments.find((item) => item.id === previous.id);
          return next && !sameInvestigationJson(previous.snapshot, next.snapshot);
        });
        const changedCalendar = (draft.content.calendarPreparations ?? []).some((previous) => {
          const next = content.calendarPreparations?.find((item) => item.id === previous.id);
          if (!next) return false;
          return !sameInvestigationJson(previous.event, next.event) || previous.publications.some((publication) => {
            const selected = next.publications.find((item) => item.id === publication.id);
            return selected && (!sameInvestigationJson(publication.snapshot, selected.snapshot) || publication.selectedAt !== selected.selectedAt);
          }) || previous.scheduleObservations.some((observation) => {
            const selected = next.scheduleObservations.find((item) => item.id === observation.id);
            return selected && (!sameInvestigationJson(observation.snapshot, selected.snapshot) || observation.notedAt !== selected.notedAt);
          });
        });
        if (changedAttachment || changedCalendar) return fail(id, "An original source identity cannot be replaced with different content. Add a separate source or schedule observation; earlier snapshots remain intact.");
        return storeDraft({ ...draft, updatedAt: new Date().toISOString(), content });
      },
      attachSnapshot: (id, attachment) => {
        const draft = get().drafts[id];
        if (!draft) return fail(id, "Choose a working draft before attaching research.");
        if (draft.content.attachments.some((item) => item.id === attachment.id)) return fail(id, "This attachment identity is already present. Its original source snapshot was left unchanged.");
        return get().updateDraft(id, { attachments: [...draft.content.attachments, attachment] });
      },
      removeAttachment: (id, attachmentId) => {
        const draft = get().drafts[id];
        return Boolean(draft && get().updateDraft(id, { attachments: draft.content.attachments.filter((item) => item.id !== attachmentId) }));
      },
      saveUpdate: (draftId) => {
        hydrate(); const draft = get().drafts[draftId];
        if (!draft || !ownedDrafts.has(draftId) || !normalizeInvestigationDraft(draft)) return { status: "invalid", message: "Reopen a complete working draft before saving an update." };
        const pending = [...pendingVersions.values()].find((item) => item.draftId === draftId && sameIds(item.version.parentVersionIds, draft.baseVersionIds)
          && JSON.stringify(item.version.content) === JSON.stringify(draft.content));
        if (pending) return persistVersion(pending);
        if (!historyAvailable(draft.investigationId)) return { status: "conflict", message: recoveryWarning };
        const heads = currentView(draft.investigationId)?.headVersionIds ?? [];
        if (!sameIds(heads, draft.baseVersionIds)) { fail("heads:" + draft.investigationId, conflictWarning); return { status: "conflict", message: conflictWarning }; }
        const version = normalizeInvestigationVersion({ schemaVersion: investigationSchemaVersion(draft.content), id: uuid("update"), investigationId: draft.investigationId, ticker: draft.ticker,
          createdAt: new Date().toISOString(), parentVersionIds: [...draft.baseVersionIds], generation: Math.max(0, ...draft.baseVersionIds.map((id) => get().versions[id].generation)) + 1,
          content: structuredClone(draft.content) });
        if (!version) return { status: "invalid", message: "The complete update could not be preserved. No saved version was changed." };
        const record = { version: freeze(version), draftId }; pendingVersions.set(version.id, record);
        publish({ versions: { ...get().versions, [version.id]: record.version }, persistence: { ...get().persistence, [version.id]: "unsaved" } });
        return persistVersion(record);
      },
      combineDraft: (draftId, reviewedHeadIds) => {
        hydrate(); const draft = get().drafts[draftId];
        if (!draft || !ownedDrafts.has(draftId) || !historyAvailable(draft.investigationId)) return fail(draftId, recoveryWarning);
        const heads = currentView(draft.investigationId)?.headVersionIds ?? [];
        if (!reviewedHeadIds.every(validInvestigationId) || new Set(reviewedHeadIds).size !== reviewedHeadIds.length || !sameIds(heads, reviewedHeadIds)) return fail("heads:" + draft.investigationId, "The current saved updates changed again. Review every current update before combining them.");
        return storeDraft({ ...draft, baseVersionIds: [...heads], updatedAt: new Date().toISOString() });
      },
      discardDraft: (id) => {
        if (!get().drafts[id] || !validInvestigationId(id) || !ownedDrafts.has(id)) return fail(id, "Reopen this draft in this editor before discarding it; another editor's draft remains untouched.");
        pendingDrafts.set(id, { schemaVersion: 2, id, deleted: true });
        return persistDraft(id);
      },
      hydrate,
      previewRestore,
      restoreBackup,
      retryPersistence: () => {
        hydrate();
        for (const id of [...pendingDrafts.keys()]) persistDraft(id);
        for (const pending of [...pendingVersions.values()]) persistVersion(pending);
        hydrate();
      },
    };
  });
}

export const useInvestigationStore = createInvestigationStore();
if (typeof window !== "undefined") window.addEventListener("storage", (event) => {
  if (event.key === null || event.key.startsWith(INVESTIGATION_DRAFT_PREFIX) || event.key.startsWith(INVESTIGATION_VERSION_PREFIX) || event.key.startsWith(INVESTIGATION_RESTORE_PREFIX)) useInvestigationStore.getState().hydrate();
});
