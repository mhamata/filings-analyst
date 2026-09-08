import { create } from "zustand";
import {
  emptyInvestigationContent, investigationViews, normalizeInvestigationDraft,
  normalizeInvestigationVersion, validInvestigationId, validInvestigationTicker, INVESTIGATION_RECORD_LIMIT,
  type InvestigationAttachment, type InvestigationContent, type InvestigationDraft, type InvestigationVersion,
  type InvestigationPersistence, type SaveResult,
} from "./investigationModels";

// Key names remain stable across envelope versions. Reading old records never
// migrates their bytes; new editor drafts and immutable updates use schema 2.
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
      if (key && (key.startsWith(INVESTIGATION_DRAFT_PREFIX) || key.startsWith(INVESTIGATION_VERSION_PREFIX))) keys.push(key);
    }
    for (const key of keys) {
      try {
        const raw = saved.getItem(key); result.raw.set(key, raw);
        if (raw === null) continue;
        if (raw.length > INVESTIGATION_RECORD_LIMIT) throw new Error("Oversized record");
        const value: unknown = JSON.parse(raw);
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
      const draft = normalizeInvestigationDraft({ ...candidate, schemaVersion: 2 });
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
        return storeDraft({ ...draft, updatedAt: new Date().toISOString(), content: { ...draft.content, ...patch } });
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
        const version = normalizeInvestigationVersion({ schemaVersion: 2, id: uuid("update"), investigationId: draft.investigationId, ticker: draft.ticker,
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
  if (event.key === null || event.key.startsWith(INVESTIGATION_DRAFT_PREFIX) || event.key.startsWith(INVESTIGATION_VERSION_PREFIX)) useInvestigationStore.getState().hydrate();
});
