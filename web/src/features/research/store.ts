// Notes and source snapshots use separate records, so another tab cannot
// replace unrelated research. The original aggregate stays untouched for recovery.
import { create } from "zustand";
import type { Citation } from "../../api/answers";
import type { EvidenceBundle } from "../../state/evidence";

const LEGACY_KEY = "fa-research-v1";
export const NOTE_PREFIX = "fa-research-note-v2:";
export const PIN_PREFIX = "fa-research-pin-v2:";
export const NOTE_LIMIT = 50_000;
const PIN_LIMIT = 200;
const tickerPattern = /^[A-Z0-9][A-Z0-9.-]{0,11}$/;
const idPattern = /^[A-Za-z0-9:_-]{1,160}$/;
const storageWarning = "Changes are kept in this tab, but browser storage is unavailable or full. Export your affected company memos before closing, then retry saving.";
const recoveryWarning = "Some saved research is unreadable and has been left untouched. Export any visible notes before repairing browser storage.";

type JsonObject = Record<string, unknown>;
const isObject = (value: unknown): value is JsonObject => Boolean(value && typeof value === "object" && !Array.isArray(value));
const optionalText = (value: unknown) => value === undefined || value === null || typeof value === "string";
const optionalNumber = (value: unknown) => value === undefined || value === null || typeof value === "number" && Number.isFinite(value);
const inputIds = (value: unknown) => value === undefined || value === null || Array.isArray(value) && value.length <= 256 && value.every((id) => typeof id === "string" && idPattern.test(id));
const chunkIds = (value: unknown) => value === undefined || value === null || Array.isArray(value) && value.every((id) => Number.isSafeInteger(id) && id > 0);

/** Match the evidence pane's span-first precedence, including a genuine zero. */
export function normalizeCitation(value: unknown): Citation | null {
  if (!isObject(value) || !(typeof value.n === "string" && idPattern.test(value.n) || typeof value.n === "number" && Number.isSafeInteger(value.n) && value.n >= 0)) return null;
  const textFields = ["header", "snippet", "url", "source_url", "ticker", "company", "form", "filed_date", "period", "period_end", "accession", "section", "unit", "metric", "formula", "period_label"];
  if (textFields.some((key) => !optionalText(value[key]))) return null;
  if (value.ticker !== undefined && value.ticker !== null && !tickerPattern.test(value.ticker as string)) return null;
  if (["value", "cik", "tier"].some((key) => !optionalNumber(value[key]))) return null;
  if (["document_id", "chunk_id"].some((key) => value[key] !== undefined && value[key] !== null && !(Number.isSafeInteger(value[key]) && Number(value[key]) > 0))) return null;
  if (value.derived !== undefined && value.derived !== null && typeof value.derived !== "boolean") return null;
  if (!inputIds(value.inputs) || !chunkIds(value.chunk_ids)) return null;
  if (value.evidence_span !== undefined && value.evidence_span !== null && !isObject(value.evidence_span)) return null;
  const span = (value.evidence_span ?? {}) as JsonObject;
  if (["kind", "text", "formula", "unit", "concept", "period_end", "start_date"].some((key) => !optionalText(span[key]))) return null;
  if (["value", "start", "end"].some((key) => !optionalNumber(span[key])) || !inputIds(span.inputs) || !chunkIds(span.chunk_ids)) return null;
  try {
    const citation = structuredClone(value) as Citation;
    for (const key of ["formula", "value", "unit", "inputs"] as const) {
      const effective = span[key] ?? value[key];
      if (effective !== undefined) Object.assign(citation, { [key]: structuredClone(effective) });
    }
    return citation;
  } catch { return null; }
}

export interface ResearchPin {
  id: string; ticker: string; savedAt: string; rootId: string; bundle: EvidenceBundle;
}
interface ResearchData { notes: Record<string, string>; pins: ResearchPin[] }
export interface NoteConflict { localText: string; savedText: string }
interface ResearchState extends ResearchData {
  noteSavedAt: Record<string, string | null>;
  unsavedNotes: Record<string, boolean>;
  unconfirmedNotes: Record<string, boolean>;
  storageError: string | null;
  noteConflicts: Record<string, NoteConflict>;
  setNote: (ticker: string, text: string) => void;
  addPin: (pin: ResearchPin) => void;
  removePin: (id: string) => void;
  hydrate: () => void;
  retryPersistence: () => void;
  resolveNoteConflict: (ticker: string, action: "keep-local" | "use-saved") => void;
}

function normalizePin(value: unknown): ResearchPin | null {
  if (!isObject(value) || typeof value.id !== "string" || !idPattern.test(value.id) || typeof value.ticker !== "string" || !tickerPattern.test(value.ticker) || typeof value.rootId !== "string" || !idPattern.test(value.rootId) || typeof value.savedAt !== "string" || !Number.isFinite(Date.parse(value.savedAt))) return null;
  const bundle = value.bundle;
  if (!isObject(bundle) || bundle.id !== value.id || bundle.ticker !== value.ticker || typeof bundle.title !== "string" || typeof bundle.is_synthetic !== "boolean" || !Array.isArray(bundle.citations) || !bundle.citations.length || bundle.citations.length > 256) return null;
  const citations = bundle.citations.map(normalizeCitation);
  if (citations.some((citation) => citation === null)) return null;
  const valid = citations as Citation[];
  const byId = new Map(valid.map((citation) => [String(citation.n), citation]));
  if (byId.size !== valid.length || byId.get(value.rootId)?.ticker !== value.ticker) return null;
  if (valid.some((citation) => (citation.inputs ?? []).some((id) => !byId.has(id)))) return null;
  // Reject dependency cycles instead of presenting a formula as its own source.
  const visited = new Set<string>();
  const visiting = new Set<string>();
  const visit = (id: string): boolean => {
    if (visiting.has(id)) return false;
    if (visited.has(id)) return true;
    visiting.add(id);
    if (!(byId.get(id)?.inputs ?? []).every(visit)) return false;
    visiting.delete(id); visited.add(id); return true;
  };
  if (!visit(value.rootId) || visited.size !== valid.length) return null;
  return { id: value.id, ticker: value.ticker, savedAt: value.savedAt, rootId: value.rootId,
    bundle: { id: value.id, ticker: value.ticker, title: bundle.title, is_synthetic: bundle.is_synthetic, citations: valid } };
}

// The optional timestamp keeps existing v2/legacy records readable. It becomes
// current only after the complete note record was successfully written.
type NoteRecord = { version: 2; ticker: string; text: string; revision: string; savedAt?: string };
type PinRecord = { version: 2; id: string; pin: ResearchPin } | { version: 2; id: string; deleted: true };
interface Snapshot extends ResearchData { noteSavedAt: Record<string, string | null>; rawNotes: Map<string, string | null>; invalidKeys: Set<string>; error: string | null; readable: boolean }

function parseNote(raw: string | null, ticker: string): NoteRecord | null {
  if (raw === null) return null;
  const value: unknown = JSON.parse(raw);
  if (!isObject(value) || value.version !== 2 || value.ticker !== ticker || typeof value.text !== "string" || value.text.length > NOTE_LIMIT || typeof value.revision !== "string") throw new Error("Invalid saved note");
  if (value.savedAt !== undefined && (typeof value.savedAt !== "string" || !Number.isFinite(Date.parse(value.savedAt)))) throw new Error("Invalid saved note timestamp");
  return value as NoteRecord;
}
function parsePin(raw: string | null, id: string): PinRecord | null {
  if (raw === null) return null;
  const value: unknown = JSON.parse(raw);
  if (!isObject(value) || value.version !== 2 || value.id !== id) throw new Error("Invalid saved pin");
  if (value.deleted === true) return { version: 2, id, deleted: true };
  const pin = normalizePin(value.pin);
  if (!pin || pin.id !== id) throw new Error("Invalid saved pin");
  return { version: 2, id, pin };
}

function readSnapshot(storage: () => Storage): Snapshot {
  const snapshot: Snapshot = { notes: {}, pins: [], noteSavedAt: {}, rawNotes: new Map(), invalidKeys: new Set(), error: null, readable: true };
  const invalid = (key: string) => { snapshot.invalidKeys.add(key); snapshot.error = recoveryWarning; };
  try {
    const saved = storage();
    const legacyRaw = saved.getItem(LEGACY_KEY);
    if (legacyRaw !== null) {
      try {
        const legacy: unknown = JSON.parse(legacyRaw);
        if (!isObject(legacy) || !isObject(legacy.notes) || !Array.isArray(legacy.pins)) throw new Error("Invalid legacy research");
        for (const [ticker, note] of Object.entries(legacy.notes)) {
          if (tickerPattern.test(ticker) && typeof note === "string" && note.length <= NOTE_LIMIT) {
            snapshot.notes[ticker] = note; snapshot.noteSavedAt[ticker] = null;
          }
          else invalid(LEGACY_KEY);
        }
        for (const candidate of legacy.pins) { const pin = normalizePin(candidate); if (pin) snapshot.pins.push(pin); else invalid(LEGACY_KEY); }
      } catch { invalid(LEGACY_KEY); }
    }
    const pins = new Map(snapshot.pins.map((pin) => [pin.id, pin]));
    for (let index = 0; index < saved.length; index += 1) {
      const key = saved.key(index);
      if (!key) continue;
      if (key.startsWith(NOTE_PREFIX)) {
        const ticker = key.slice(NOTE_PREFIX.length);
        try {
          if (!tickerPattern.test(ticker)) throw new Error("Invalid note identity");
          const raw = saved.getItem(key);
          const record = parseNote(raw, ticker);
          snapshot.rawNotes.set(ticker, raw);
          if (record) { snapshot.notes[ticker] = record.text; snapshot.noteSavedAt[ticker] = record.savedAt ?? null; }
        } catch { invalid(key); }
      } else if (key.startsWith(PIN_PREFIX)) {
        const id = key.slice(PIN_PREFIX.length);
        try { const record = parsePin(saved.getItem(key), id); if (record && "deleted" in record) pins.delete(id); else if (record) pins.set(id, record.pin); }
        catch { invalid(key); pins.delete(id); }
      }
    }
    snapshot.pins = [...pins.values()];
  } catch { snapshot.readable = false; snapshot.error = storageWarning; }
  return snapshot;
}

function unconfirmedNoteRecords(snapshot: Snapshot, knownNotes: Record<string, string>): Record<string, boolean> {
  // A failed confirmation is distinct from an unsaved edit. Unrelated pin
  // errors must not change the save status of a readable company note.
  const tickers = new Set([...Object.keys(knownNotes), ...[...snapshot.invalidKeys]
    .filter((key) => key.startsWith(NOTE_PREFIX)).map((key) => key.slice(NOTE_PREFIX.length))]);
  return Object.fromEntries([...tickers].filter((ticker) => !snapshot.readable
    || snapshot.invalidKeys.has(NOTE_PREFIX + ticker)
    || snapshot.invalidKeys.has(LEGACY_KEY) && !snapshot.rawNotes.has(ticker) && !(ticker in snapshot.notes)).map((ticker) => [ticker, true]));
}

/** The factory keeps independent tab state testable without sharing a cache. */
export function createResearchStore(storage: () => Storage = () => localStorage) {
  return create<ResearchState>()((set, get) => {
    let snapshot = readSnapshot(storage);
    const editedNotes = new Set<string>();
    const pendingNotes = new Map<string, string>();
    const pendingPins = new Map<string, PinRecord>();
    const issues = new Map<string, string>();
    if (snapshot.error) issues.set("read", snapshot.error);
    const publish = (patch: Partial<ResearchState> = {}) => {
      const conflicts = patch.noteConflicts ?? get().noteConflicts;
      const conflictText = Object.keys(conflicts).length ? `${Object.keys(conflicts).join(", ")} notes changed in another tab. Your local edits are preserved; choose which version to keep.` : "";
      const messages = [...new Set([...issues.values(), conflictText].filter(Boolean))];
      set({ ...patch, unsavedNotes: Object.fromEntries([...pendingNotes.keys()].map((ticker) => [ticker, true])), storageError: messages.join(" ") || null });
    };
    const saveNote = (ticker: string, force = false) => {
      const text = pendingNotes.get(ticker);
      if (text === undefined || !force && get().noteConflicts[ticker]) return;
      const key = NOTE_PREFIX + ticker;
      let confirmedRecords: Record<string, boolean> | null = null;
      try {
        const saved = storage();
        const currentRaw = saved.getItem(key);
        let current: NoteRecord | null;
        try { current = parseNote(currentRaw, ticker); } catch {
          issues.set(key, recoveryWarning); publish({ unconfirmedNotes: { ...get().unconfirmedNotes, [ticker]: true } }); return;
        }
        confirmedRecords = { ...get().unconfirmedNotes }; delete confirmedRecords[ticker];
        if (!force && currentRaw !== (snapshot.rawNotes.get(ticker) ?? null) && current?.text !== text) {
          publish({ unconfirmedNotes: confirmedRecords, noteConflicts: { ...get().noteConflicts, [ticker]: { localText: text, savedText: current?.text ?? "" } } }); return;
        }
        const savedAt = new Date().toISOString();
        const raw = JSON.stringify({ version: 2, ticker, text, revision: crypto.randomUUID(), savedAt } satisfies NoteRecord);
        saved.setItem(key, raw);
        snapshot.rawNotes.set(ticker, raw); snapshot.notes[ticker] = text;
        snapshot.noteSavedAt[ticker] = savedAt;
        pendingNotes.delete(ticker); issues.delete(key);
        if (snapshot.readable && !snapshot.invalidKeys.size) issues.delete("read");
        publish({ noteSavedAt: { ...get().noteSavedAt, [ticker]: savedAt }, unconfirmedNotes: confirmedRecords });
      } catch {
        issues.set(key, storageWarning);
        publish({ unconfirmedNotes: confirmedRecords ?? { ...get().unconfirmedNotes, [ticker]: true } });
      }
    };
    const savePin = (id: string) => {
      const record = pendingPins.get(id);
      if (!record) return;
      const key = PIN_PREFIX + id;
      try {
        const saved = storage();
        let existing: PinRecord | null;
        try { existing = parsePin(saved.getItem(key), id); } catch { issues.set(key, recoveryWarning); publish(); return; }
        if ("pin" in record && existing && ("deleted" in existing || JSON.stringify(existing.pin) !== JSON.stringify(record.pin))) {
          issues.set(key, "This source identity changed in another tab. Your snapshot remains in this tab for export; the saved record was left untouched."); publish(); return;
        }
        saved.setItem(key, JSON.stringify(record)); pendingPins.delete(id); issues.delete(key); publish();
      } catch { issues.set(key, storageWarning); publish(); }
    };
    const hydrate = () => {
      const incoming = readSnapshot(storage);
      if (incoming.error) issues.set("read", incoming.error); else issues.delete("read");
      if (!incoming.readable) {
        publish({ unconfirmedNotes: unconfirmedNoteRecords(incoming, get().notes) }); return;
      }
      const notes = { ...incoming.notes };
      const noteSavedAt = { ...incoming.noteSavedAt };
      const conflicts = { ...get().noteConflicts };
      for (const ticker of new Set([...editedNotes, ...pendingNotes.keys()])) {
        const local = get().notes[ticker] ?? "";
        const rawChanged = (incoming.rawNotes.get(ticker) ?? null) !== (snapshot.rawNotes.get(ticker) ?? null);
        if (incoming.notes[ticker] === local && !incoming.invalidKeys.has(NOTE_PREFIX + ticker)) {
          // Another successful write may already have saved this exact text.
          // Adopt its actual timestamp without inventing a new save event.
          pendingNotes.delete(ticker); delete conflicts[ticker]; issues.delete(NOTE_PREFIX + ticker);
        } else if (rawChanged && (incoming.notes[ticker] ?? "") !== local && !incoming.invalidKeys.has(NOTE_PREFIX + ticker)) {
          conflicts[ticker] = { localText: local, savedText: incoming.notes[ticker] ?? "" }; pendingNotes.set(ticker, local);
        }
        if (pendingNotes.has(ticker) || conflicts[ticker] || incoming.invalidKeys.has(NOTE_PREFIX + ticker)) {
          notes[ticker] = local; noteSavedAt[ticker] = get().noteSavedAt[ticker] ?? null;
        }
      }
      for (const key of incoming.invalidKeys) if (key.startsWith(NOTE_PREFIX)) {
        const ticker = key.slice(NOTE_PREFIX.length); if (get().notes[ticker] !== undefined) {
          notes[ticker] = get().notes[ticker]; noteSavedAt[ticker] = get().noteSavedAt[ticker] ?? null;
        }
      }
      if (incoming.invalidKeys.has(LEGACY_KEY)) for (const [ticker, note] of Object.entries(get().notes)) if (!(ticker in notes)) {
        notes[ticker] = note; noteSavedAt[ticker] = get().noteSavedAt[ticker] ?? null;
      }
      const pins = new Map(incoming.pins.map((pin) => [pin.id, pin]));
      for (const record of pendingPins.values()) { if ("deleted" in record) pins.delete(record.id); else pins.set(record.id, record.pin); }
      snapshot = incoming;
      publish({ notes, noteSavedAt, pins: [...pins.values()], noteConflicts: conflicts,
        unconfirmedNotes: unconfirmedNoteRecords(incoming, notes) });
    };
    return {
      notes: snapshot.notes, pins: snapshot.pins, noteSavedAt: snapshot.noteSavedAt, unsavedNotes: {},
      unconfirmedNotes: unconfirmedNoteRecords(snapshot, snapshot.notes), storageError: snapshot.error, noteConflicts: {},
      setNote: (ticker, text) => {
        if (!tickerPattern.test(ticker)) { issues.set("identity", "This company identity cannot be saved."); publish(); return; }
        const bounded = text.slice(0, NOTE_LIMIT);
        editedNotes.add(ticker); pendingNotes.set(ticker, bounded);
        const conflicts = { ...get().noteConflicts };
        if (conflicts[ticker]) conflicts[ticker] = { ...conflicts[ticker], localText: bounded };
        publish({ notes: { ...get().notes, [ticker]: bounded }, noteConflicts: conflicts }); saveNote(ticker);
      },
      addPin: (candidate) => {
        const pin = normalizePin(candidate);
        if (!pin) { issues.set("pin", "This source could not be saved because its evidence or formula inputs are incomplete."); publish(); return; }
        hydrate();
        if (get().pins.some((entry) => entry.ticker === pin.ticker && entry.rootId === pin.rootId && entry.bundle.is_synthetic === pin.bundle.is_synthetic && JSON.stringify(entry.bundle.citations) === JSON.stringify(pin.bundle.citations))) return;
        if (get().pins.length >= PIN_LIMIT) { issues.set("pin", "This browser has 200 saved sources. Export a memo and remove a pin before saving another."); publish(); return; }
        issues.delete("pin"); pendingPins.set(pin.id, { version: 2, id: pin.id, pin }); publish({ pins: [pin, ...get().pins] }); savePin(pin.id);
      },
      removePin: (id) => {
        if (!idPattern.test(id)) return;
        // A tombstone records explicit removal without deleting the legacy backup.
        issues.delete("pin");
        pendingPins.set(id, { version: 2, id, deleted: true }); publish({ pins: get().pins.filter((pin) => pin.id !== id) }); savePin(id);
      },
      hydrate,
      retryPersistence: () => { hydrate(); for (const ticker of pendingNotes.keys()) saveNote(ticker); for (const id of pendingPins.keys()) savePin(id); },
      resolveNoteConflict: (ticker, action) => {
        const conflict = get().noteConflicts[ticker]; if (!conflict) return;
        if (action === "use-saved") {
          // Re-read at resolution time so a third edit cannot be mistaken for the shown version.
          const incoming = readSnapshot(storage);
          if (!incoming.readable || incoming.invalidKeys.has(NOTE_PREFIX + ticker) || incoming.invalidKeys.has(LEGACY_KEY) && !incoming.rawNotes.has(ticker)) {
            issues.set("read", incoming.error ?? recoveryWarning);
            publish({ unconfirmedNotes: { ...get().unconfirmedNotes, [ticker]: true } }); return;
          }
          if (incoming.error) issues.set("read", incoming.error); else issues.delete("read");
          snapshot.rawNotes.set(ticker, incoming.rawNotes.get(ticker) ?? null);
          const savedText = incoming.notes[ticker] ?? "";
          snapshot.notes[ticker] = savedText;
          snapshot.noteSavedAt[ticker] = incoming.noteSavedAt[ticker] ?? null;
          pendingNotes.delete(ticker); editedNotes.delete(ticker); issues.delete(NOTE_PREFIX + ticker);
          const conflicts = { ...get().noteConflicts }; delete conflicts[ticker];
          const unconfirmedNotes = { ...get().unconfirmedNotes }; delete unconfirmedNotes[ticker];
          publish({ notes: { ...get().notes, [ticker]: savedText }, noteSavedAt: { ...get().noteSavedAt, [ticker]: incoming.noteSavedAt[ticker] ?? null }, noteConflicts: conflicts, unconfirmedNotes });
        } else {
          const conflicts = { ...get().noteConflicts }; delete conflicts[ticker]; publish({ noteConflicts: conflicts }); saveNote(ticker, true);
        }
      },
    };
  });
}

export const useResearchStore = createResearchStore();
if (typeof window !== "undefined") window.addEventListener("storage", (event) => {
  if (event.key === null || event.key === LEGACY_KEY || event.key.startsWith(NOTE_PREFIX) || event.key.startsWith(PIN_PREFIX)) useResearchStore.getState().hydrate();
});

export function createResearchPin(root: Citation, resolve: (id: string) => Citation | null | undefined, synthetic: boolean): ResearchPin | null {
  const normalizedRoot = normalizeCitation(root);
  if (!normalizedRoot?.ticker) return null;
  const citations: Citation[] = [];
  const seen = new Set<string>();
  const remaining = [String(normalizedRoot.n)];
  while (remaining.length) {
    const id = remaining.shift()!;
    if (seen.has(id)) continue;
    if (citations.length >= 256) return null;
    seen.add(id);
    const citation = id === String(normalizedRoot.n) ? normalizedRoot : normalizeCitation(resolve(id));
    if (!citation || String(citation.n) !== id) return null;
    citations.push(citation); remaining.push(...(citation.inputs ?? []));
  }
  const id = `pin-${crypto.randomUUID()}`;
  return normalizePin({ id, ticker: normalizedRoot.ticker, savedAt: new Date().toISOString(), rootId: String(normalizedRoot.n),
    bundle: { id, title: `${normalizedRoot.ticker} saved source`, ticker: normalizedRoot.ticker, is_synthetic: synthetic, citations } });
}
