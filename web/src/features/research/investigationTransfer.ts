import {
  investigationViews, normalizeInvestigationDraft, normalizeInvestigationVersion, validInvestigationId,
  INVESTIGATION_RECORD_LIMIT, type InvestigationDraft, type InvestigationVersion, type InvestigationPersistence,
} from "./investigationModels";
import { ECONOMIC_RESEARCH_ONLY_WARNING, hasEconomicOriginalReferences } from "./economicSourceReferences";

export type InvestigationRecord = InvestigationDraft | InvestigationVersion;
export interface InvestigationBackupRecord {
  kind: "draft" | "version";
  record: InvestigationRecord;
  persistenceAtExport: InvestigationPersistence;
}
export interface InvestigationBackup {
  format: "filings-analyst-investigations";
  schemaVersion: 1;
  id: string;
  createdAt: string;
  scope: "selected-investigations" | "single-record";
  records: InvestigationBackupRecord[];
  warnings: string[];
}
export interface InvestigationTransferSource {
  drafts: Record<string, InvestigationDraft>;
  versions: Record<string, InvestigationVersion>;
  persistence: Record<string, InvestigationPersistence>;
  issues: string[];
}
export interface InvestigationRestoreRow {
  id: string;
  ticker: string;
  title: string;
  drafts: number;
  updates: number;
  attachments: number;
  newRecords: number;
  duplicates: number;
  conflicts: string[];
  missingParents: string[];
  concurrentUpdates: boolean;
}
export interface InvestigationRestorePreview {
  id: string;
  backup: InvestigationBackup;
  investigationIds: string[];
  rows: InvestigationRestoreRow[];
  warnings: string[];
  canRestore: boolean;
  sourceReceipt?: InvestigationSourceReceiptBinding;
}
export interface InvestigationSourceReceiptBinding {
  schemaVersion: 1;
  attemptId: string;
  metadataSha256: string;
  assetSetSha256: string;
}
export interface InvestigationRestoreResult {
  status: "restored" | "incomplete" | "review" | "conflict" | "unconfirmed" | "invalid";
  message: string;
  recordsAdded: number;
  duplicates: number;
}
export const INVESTIGATION_BACKUP_LIMIT = 25_000_000;
export const INVESTIGATION_BACKUP_RECORD_LIMIT = 10_000;
export const INVESTIGATION_RESTORE_PREFIX = "fa-investigation-restore-v1:";
export type InvestigationRestoreBatch = {
  id: string;
  restoredAt: string;
  backup: InvestigationBackup;
} & ({ schemaVersion: 1 } | { schemaVersion: 2; sourceReceipt: InvestigationSourceReceiptBinding });
const object = (value: unknown): value is Record<string, unknown> => Boolean(value && typeof value === "object" && !Array.isArray(value));
const keys = (value: Record<string, unknown>, allowed: string[]) => Object.keys(value).every((key) => allowed.includes(key));
const clock = (value: unknown): value is string => typeof value === "string" && /^\d{4}-\d{2}-\d{2}T/.test(value) && Number.isFinite(Date.parse(value));
const saveStatus = (value: unknown): value is InvestigationPersistence => ["saved", "unsaved", "unconfirmed"].includes(String(value));

/** JSON.parse validates grammar but silently keeps the last duplicate key.
 * A recovery file must not choose between two supplied values or owners. */
export function parseInvestigationJson(text: string): unknown {
  const value: unknown = JSON.parse(text);
  const stack: Array<{ keys: Set<string> | null; expectingKey: boolean }> = [];
  for (const match of text.matchAll(/"(?:\\[\s\S]|[^"\\])*"|[{}\[\],:]/g)) {
    const token = match[0];
    if (token === "{" || token === "[") {
      stack.push({ keys: token === "{" ? new Set() : null, expectingKey: token === "{" });
      if (stack.length > 64) throw new Error("This recovery file is nested beyond the supported source format.");
      continue;
    }
    if (token === "}" || token === "]") { stack.pop(); continue; }
    const parent = stack.at(-1);
    if (!parent?.keys) continue;
    if (token === ",") { parent.expectingKey = true; continue; }
    if (token.startsWith('"') && parent.expectingKey) {
      const key: string = JSON.parse(token);
      if (parent.keys.has(key)) throw new Error("This recovery file repeats an object field. Conflicting or duplicate values cannot be selected silently; keep the original file.");
      parent.keys.add(key); parent.expectingKey = false;
    }
  }
  return value;
}

/** Object key order is not source meaning; arrays, absent fields and values are.
 * Reject records whose normalizer would discard or change supplied metadata. */
export function sameInvestigationJson(left: unknown, right: unknown): boolean {
  if (left === right) return true;
  if (Array.isArray(left)) return Array.isArray(right) && left.length === right.length && left.every((item, index) => sameInvestigationJson(item, right[index]));
  if (!object(left) || !object(right)) return false;
  const fields = Object.keys(left);
  return fields.length === Object.keys(right).length && fields.every((key) => Object.prototype.hasOwnProperty.call(right, key) && sameInvestigationJson(left[key], right[key]));
}

function losslessJson(value: unknown, depth = 0): boolean {
  if (depth > 48) return false;
  if (value === null || typeof value === "string" || typeof value === "boolean") return true;
  if (typeof value === "number") return Number.isFinite(value);
  // JSON serialization drops array metadata, holes, symbols and accessors.
  // Inspect descriptors first so no supplied source field is evaluated/lost.
  if (Array.isArray(value)) {
    if (Reflect.ownKeys(value).length !== value.length + 1) return false;
    const descriptors = Object.getOwnPropertyDescriptors(value);
    return Array.from({ length: value.length }, (_, index) => descriptors[String(index)])
      .every((entry) => entry && entry.enumerable && "value" in entry && losslessJson(entry.value, depth + 1));
  }
  if (!object(value) || ![Object.prototype, null].includes(Object.getPrototypeOf(value))) return false;
  const descriptors = Object.getOwnPropertyDescriptors(value);
  return Reflect.ownKeys(value).every((key) => typeof key === "string" && descriptors[key].enumerable
    && "value" in descriptors[key] && losslessJson(descriptors[key].value, depth + 1));
}

export function normalizeInvestigationBackup(value: unknown): InvestigationBackup | null {
  try {
    if (!object(value) || !losslessJson(value) || !keys(value, ["format", "schemaVersion", "id", "createdAt", "scope", "records", "warnings"])
      || value.format !== "filings-analyst-investigations" || value.schemaVersion !== 1 || !validInvestigationId(value.id) || !clock(value.createdAt)
      || !["selected-investigations", "single-record"].includes(String(value.scope)) || !Array.isArray(value.records)
      || !value.records.length || value.records.length > INVESTIGATION_BACKUP_RECORD_LIMIT || value.scope === "single-record" && value.records.length !== 1
      || !Array.isArray(value.warnings) || value.warnings.length > 100 || value.warnings.some((item) => typeof item !== "string" || item.length > 2000)) return null;
    const ids = new Set<string>();
    for (const item of value.records) {
      if (!object(item) || !keys(item, ["kind", "record", "persistenceAtExport"]) || !saveStatus(item.persistenceAtExport)
        || JSON.stringify(item.record).length > INVESTIGATION_RECORD_LIMIT) return null;
      const record = item.kind === "draft" ? normalizeInvestigationDraft(item.record) : item.kind === "version" ? normalizeInvestigationVersion(item.record) : null;
      if (!record || ids.has(record.id) || !sameInvestigationJson(record, item.record)) return null;
      ids.add(record.id);
    }
    const raw = JSON.stringify(value);
    if (raw.length > INVESTIGATION_BACKUP_LIMIT || new TextEncoder().encode(raw).length > INVESTIGATION_BACKUP_LIMIT) return null;
    return JSON.parse(raw) as InvestigationBackup;
  } catch { return null; }
}

export function backupRecordMaps(records: InvestigationBackupRecord[]) {
  const drafts: Record<string, InvestigationDraft> = {}, versions: Record<string, InvestigationVersion> = {};
  for (const item of records) {
    if (item.kind === "draft") drafts[item.record.id] = item.record as InvestigationDraft;
    else versions[item.record.id] = item.record as InvestigationVersion;
  }
  return { drafts, versions };
}

/** Missing parents can be recovered later. Contradictory known ancestry must
 * never be made editable by importing it or selecting one head by timestamp. */
export function investigationAncestryProblems(records: InvestigationBackupRecord[], selectedIds?: Set<string>): { invalid: string[]; missing: string[] } {
  const { drafts, versions } = backupRecordMaps(records), owners = new Map<string, string>();
  const invalid = new Set<string>(), missing = new Set<string>();
  for (const { record } of records) {
    if (selectedIds && !selectedIds.has(record.investigationId)) continue;
    const owner = owners.get(record.investigationId);
    if (owner && owner !== record.ticker) invalid.add("One investigation names different companies.");
    owners.set(record.investigationId, record.ticker);
    const parents = "generation" in record ? record.parentVersionIds : record.baseVersionIds;
    for (const id of parents) {
      const parent = versions[id];
      if (!parent) { if (drafts[id]) invalid.add("A working draft is used as a saved parent update."); else missing.add(id); continue; }
      if (parent.investigationId !== record.investigationId || parent.ticker !== record.ticker) invalid.add("A parent update belongs to another company or investigation.");
      if ("generation" in record && parent.generation >= record.generation) invalid.add("Update ancestry is cyclic or its generation order conflicts.");
    }
    if ("generation" in record && parents.every((id) => versions[id])
      && record.generation !== Math.max(0, ...parents.map((id) => versions[id].generation)) + 1) invalid.add("An update's generation disagrees with its original parents.");
  }
  return { invalid: [...invalid], missing: [...missing].sort() };
}

export function createInvestigationBackup(source: InvestigationTransferSource, investigationIds: string[]): InvestigationBackup {
  const selected = new Set(investigationIds);
  if (!selected.size || investigationIds.some((id) => !validInvestigationId(id))) throw new Error("Choose at least one investigation to back up.");
  const records: InvestigationBackupRecord[] = [
    ...Object.values(source.drafts).filter((record) => selected.has(record.investigationId)).map((record) => ({ kind: "draft" as const, record, persistenceAtExport: source.persistence[record.id] ?? "unconfirmed" as const })),
    ...Object.values(source.versions).filter((record) => selected.has(record.investigationId)).map((record) => ({ kind: "version" as const, record, persistenceAtExport: source.persistence[record.id] ?? "unconfirmed" as const })),
  ].sort((left, right) => left.record.id.localeCompare(right.record.id));
  if (selected.size !== new Set(records.map((item) => item.record.investigationId)).size) throw new Error("A selected investigation is no longer available. Review the selection again.");
  const warnings: string[] = [];
  // Version 1 preserves research metadata only. Separate source files must
  // never acquire a complete-backup claim merely because their IDs are present.
  if (records.some((item) => hasEconomicOriginalReferences(item.record.content))) warnings.push(ECONOMIC_RESEARCH_ONLY_WARNING);
  if (records.some((item) => item.persistenceAtExport === "unsaved")) warnings.push("Includes work that had not been confirmed in browser storage when backed up.");
  if (records.some((item) => item.persistenceAtExport === "unconfirmed")) warnings.push("Includes retained records whose original save status could not be confirmed.");
  const history = investigationAncestryProblems(records);
  if (history.missing.length || history.invalid.length) warnings.push("The available history is incomplete or conflicting. The file preserves readable records; it does not invent missing updates.");
  if (source.issues.length) warnings.push("Browser storage reported limitations. Unreadable or unavailable records cannot be included; keep any earlier backup files.");
  const backup = normalizeInvestigationBackup({ format: "filings-analyst-investigations", schemaVersion: 1,
    id: `backup-${crypto.randomUUID()}`, createdAt: new Date().toISOString(), scope: "selected-investigations", records, warnings });
  if (!backup) throw new Error("The complete selected research cannot fit this backup format (25 MB, 10,000 records). Nothing was shortened; choose fewer investigations or export individual records.");
  return backup;
}

/** Only a top-level generated record section is eligible. Matching headings
 * inside a user's note, a source excerpt or another code fence are literal. */
function markdownRecord(text: string): unknown {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  let fence = 0, matches = 0, candidate: unknown;
  for (let index = 0; index < lines.length; index += 1) {
    const marker = /^(`{3,})([^`]*)$/.exec(lines[index]);
    if (fence) { if (marker && marker[1].length >= fence && !marker[2].trim()) fence = 0; continue; }
    if (marker) { fence = marker[1].length; continue; }
    if (lines[index] !== "## Exact investigation record") continue;
    matches += 1;
    while (lines[index + 1] === "") index += 1;
    const start = /^(`{3,})text$/.exec(lines[++index] ?? "");
    if (!start) throw new Error("The Markdown export has no complete exact-record block.");
    const body: string[] = []; let closed = false;
    while (++index < lines.length) {
      if (lines[index] === start[1]) { closed = true; break; }
      body.push(lines[index]);
    }
    if (!closed) throw new Error("The Markdown record was cut off. Keep the original file and choose a complete export.");
    candidate = parseInvestigationJson(body.join("\n"));
  }
  if (matches !== 1) throw new Error("Choose a complete backup or a Markdown export with one unambiguous exact investigation record.");
  return candidate;
}

export function parseInvestigationBackup(text: string): InvestigationBackup {
  if (text.length > INVESTIGATION_BACKUP_LIMIT || new TextEncoder().encode(text).length > INVESTIGATION_BACKUP_LIMIT) throw new Error("This file exceeds the 25 MB recovery limit. The original file was not changed.");
  let value: unknown;
  try {
    if (text.trimStart().startsWith("{")) value = parseInvestigationJson(text);
    else {
      const record = markdownRecord(text);
      value = { format: "filings-analyst-investigations", schemaVersion: 1, id: `backup-${crypto.randomUUID()}`, createdAt: new Date().toISOString(), scope: "single-record",
        records: [{ kind: object(record) && "generation" in record ? "version" : "draft", record, persistenceAtExport: "unconfirmed" }],
        warnings: ["Single-record recovery from a Markdown export. Other drafts, parent updates and concurrent history are not included. Original save status and file authorship are unverified."] };
    }
  } catch (error) { throw new Error(error instanceof SyntaxError ? "This file contains incomplete or invalid JSON. The original file was not changed." : error instanceof Error ? error.message : "This recovery file could not be read."); }
  const backup = normalizeInvestigationBackup(value);
  if (!backup) throw new Error("This file has unsupported, invalid, duplicate or oversized research records. No research was changed; keep the original file.");
  return backup;
}

export function downloadInvestigationBackup(backup: InvestigationBackup): void {
  const checked = normalizeInvestigationBackup(backup);
  if (!checked) throw new Error("The complete backup could not be prepared.");
  // Compact JSON keeps the download within the same byte limit as restore.
  const url = URL.createObjectURL(new Blob([JSON.stringify(checked)], { type: "application/json;charset=utf-8" }));
  const anchor = document.createElement("a"); anchor.href = url;
  anchor.download = `investigations-${checked.createdAt.slice(0, 10)}-${checked.id}.json`; anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function normalizeInvestigationSourceReceiptBinding(value: unknown): InvestigationSourceReceiptBinding | null {
  if (!object(value) || !losslessJson(value) || Object.keys(value).length !== 4
    || !keys(value, ["schemaVersion", "attemptId", "metadataSha256", "assetSetSha256"])
    || value.schemaVersion !== 1 || !validInvestigationId(value.attemptId)
    || typeof value.metadataSha256 !== "string" || value.metadataSha256.length !== 64 || !/^[0-9a-f]{64}$/.test(value.metadataSha256)
    || typeof value.assetSetSha256 !== "string" || value.assetSetSha256.length !== 64 || !/^[0-9a-f]{64}$/.test(value.assetSetSha256)) return null;
  return { schemaVersion: 1, attemptId: value.attemptId, metadataSha256: value.metadataSha256, assetSetSha256: value.assetSetSha256 };
}

export function normalizeInvestigationRestoreBatch(value: unknown): InvestigationRestoreBatch | null {
  if (!object(value) || !losslessJson(value) || !keys(value, value.schemaVersion === 2
    ? ["schemaVersion", "id", "restoredAt", "backup", "sourceReceipt"] : ["schemaVersion", "id", "restoredAt", "backup"])
    || value.schemaVersion !== 1 && value.schemaVersion !== 2 || !validInvestigationId(value.id) || !clock(value.restoredAt)) return null;
  const backup = normalizeInvestigationBackup(value.backup);
  if (!backup) return null;
  if (value.schemaVersion === 1) return { schemaVersion: 1, id: value.id, restoredAt: value.restoredAt, backup };
  const sourceReceipt = normalizeInvestigationSourceReceiptBinding(value.sourceReceipt);
  // The asynchronous recovery service verifies the hashes against its complete
  // frozen selection. A stored binding alone never proves file availability.
  return value.schemaVersion === 2 && sourceReceipt?.attemptId === value.id
    ? { schemaVersion: 2, id: value.id, restoredAt: value.restoredAt, backup, sourceReceipt } : null;
}

export function restoreRows(backup: InvestigationBackup, source: InvestigationTransferSource, blockedIds: Set<string>): InvestigationRestoreRow[] {
  const maps = backupRecordMaps(backup.records);
  const selectedRecordIds = new Set(backup.records.map((item) => item.record.id));
  const combined = [
    ...Object.values(source.drafts).filter((record) => !selectedRecordIds.has(record.id)).map((record) => ({ kind: "draft" as const, record, persistenceAtExport: source.persistence[record.id] ?? "unconfirmed" as const })),
    ...Object.values(source.versions).filter((record) => !selectedRecordIds.has(record.id)).map((record) => ({ kind: "version" as const, record, persistenceAtExport: source.persistence[record.id] ?? "unconfirmed" as const })), ...backup.records,
  ];
  const combinedMaps = backupRecordMaps(combined);
  const combinedViews = new Map(investigationViews(combinedMaps.drafts, combinedMaps.versions).map((view) => [view.id, view]));
  return investigationViews(maps.drafts, maps.versions).map((view) => {
    const records = backup.records.filter((item) => item.record.investigationId === view.id);
    const conflicts: string[] = []; let duplicates = 0, newRecords = 0;
    for (const item of records) {
      const existing = item.kind === "draft" ? source.drafts[item.record.id] : source.versions[item.record.id];
      const other = item.kind === "draft" ? source.versions[item.record.id] : source.drafts[item.record.id];
      if (blockedIds.has(item.record.id) || other || existing && (!sameInvestigationJson(existing, item.record) || source.persistence[item.record.id] === "unsaved")) conflicts.push(item.record.id);
      else if (existing) duplicates += 1;
      else newRecords += 1;
    }
    const selected = combined.filter((item) => item.record.investigationId === view.id);
    const parentIds = new Set(selected.flatMap(({ record }) => "generation" in record ? record.parentVersionIds : record.baseVersionIds));
    const latest = view.drafts[0] ?? view.versions[0];
    return { id: view.id, ticker: view.ticker, title: latest.content.title || latest.content.question || "Untitled investigation",
      drafts: view.drafts.length, updates: view.versions.length, attachments: records.reduce((sum, item) => sum + item.record.content.attachments.length, 0),
      newRecords, duplicates, conflicts, missingParents: [...parentIds].filter((id) => !combinedMaps.versions[id]).sort(), concurrentUpdates: combinedViews.get(view.id)!.hasConcurrentUpdates };
  });
}
