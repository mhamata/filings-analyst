import { parseInvestigationJson } from "./investigationTransfer";
import { normalizeEconomicSourceSaveIntent, verifyEconomicSourceSaveIntent, economicSourceSaveDigest,
  sourceSaveFields, sourceSavePlainJson, validEconomicSourceSaveId, validSourceSaveHash, validSourceSaveClock,
  ECONOMIC_SOURCE_SAVE_INTENT_LIMIT, type EconomicSourceSaveIntent, type EconomicSourceSaveSummary,
  type EconomicSourceSaveCompletionMode } from "./economicSourceSaveIntent";

export class EconomicSourceSaveJournalError extends Error {
  constructor(readonly code: "integrity" | "storage" | "unconfirmed", message: string, options?: ErrorOptions) {
    super(message, options); this.name = "EconomicSourceSaveJournalError";
  }
}
export const ECONOMIC_SOURCE_SAVE_JOURNAL_DATABASE_NAME = "fa-economic-source-save-intents-v1";
const TIMEOUT = 5000, MAX_INTENTS = 256;
const digest = economicSourceSaveDigest, receiptId = validEconomicSourceSaveId, hash = validSourceSaveHash;
const fields = sourceSaveFields;
const invalid = (message = "The source-save intent's integrity could not be confirmed.", cause?: unknown) => new EconomicSourceSaveJournalError("integrity", message, { cause });
const unavailable = (cause?: unknown) => new EconomicSourceSaveJournalError("storage", "Source-save recovery storage is unavailable or full. Existing attempts are retained. Retry, or explicitly keep the readings without a durable recovery attempt.", { cause });
const unconfirmed = (cause?: unknown) => new EconomicSourceSaveJournalError("unconfirmed", "The browser did not confirm this source-save attempt. Retry this same attempt; do not create another result.", { cause });
interface StoredIntent { header: EconomicSourceSaveSummary; headerSha256: string; intentSha256: string; payload: Blob }
const headerFields = ["schemaVersion", "id", "createdAt", "kind", "baselineSha256", "captureIds", "candidateSha256", "assetSetSha256", "status", "completedAt", "completionMode", "ticker", "title", "question", "resultDraftId", "targetId"];
function headerCopy(value: unknown): EconomicSourceSaveSummary {
  if (!sourceSavePlainJson(value) || !fields(value, headerFields) || value.schemaVersion !== 1 || !receiptId(value.id)
    || !validSourceSaveClock(value.createdAt) || !hash(value.baselineSha256) || !hash(value.candidateSha256) || !hash(value.assetSetSha256)
    || value.kind !== "economic_attachment" && value.kind !== "calendar_publication"
    || !Array.isArray(value.captureIds) || value.captureIds.length > 128 || value.captureIds.some((id, index, ids) => !hash(id) || index > 0 && ids[index - 1] >= id)
    || typeof value.ticker !== "string" || value.ticker.length > 20 || typeof value.title !== "string" || value.title.length > 300
    || typeof value.question !== "string" || value.question.length > 50_000 || value.resultDraftId !== `draft-${value.id}`
    || value.targetId !== null && (typeof value.targetId !== "string" || value.targetId.length > 160)
    || value.status !== "pending" && value.status !== "complete") throw invalid();
  if (value.status === "pending" ? value.completedAt !== null || value.completionMode !== null
    : !validSourceSaveClock(value.completedAt) || value.completedAt < value.createdAt || !["originals_checked", "partial_originals_checked", "readings_only"].includes(String(value.completionMode))) throw invalid();
  return JSON.parse(JSON.stringify(value)) as EconomicSourceSaveSummary;
}
function receiptCopy(value: unknown): EconomicSourceSaveIntent {
  const receipt = normalizeEconomicSourceSaveIntent(value); if (!receipt) throw invalid(); return receipt;
}
async function verifyReceipt(value: EconomicSourceSaveIntent): Promise<void> { await verifyEconomicSourceSaveIntent(value); }
function header(value: EconomicSourceSaveIntent): EconomicSourceSaveSummary {
  const { source: _source, target, candidate, ...rest } = value;
  return headerCopy({ ...rest, ticker: candidate.ticker, title: candidate.content.title, question: candidate.content.question, resultDraftId: candidate.id, targetId: target?.id ?? null });
}
function intent(value: EconomicSourceSaveIntent): string {
  return JSON.stringify({ ...value, status: "pending", completedAt: null, completionMode: null });
}
function bounded<T>(work: Promise<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(unavailable()), TIMEOUT);
    work.then((value) => { clearTimeout(timer); resolve(value); }, (error) => { clearTimeout(timer); reject(error); });
  });
}
async function storedReceipt(value: EconomicSourceSaveIntent): Promise<StoredIntent> {
  const summary = header(value), raw = JSON.stringify(value);
  return { header: summary, headerSha256: await digest(JSON.stringify(summary)), intentSha256: await digest(raw), payload: new Blob([raw], { type: "application/json" }) };
}
async function checkedHeader(value: unknown, id?: IDBValidKey): Promise<StoredIntent> {
  if (!fields(value, ["header", "headerSha256", "intentSha256", "payload"]) || !(value.payload instanceof Blob)
    || value.payload.size < 1 || value.payload.size > ECONOMIC_SOURCE_SAVE_INTENT_LIMIT || value.payload.type !== "application/json"
    || !hash(value.headerSha256) || !hash(value.intentSha256)) throw invalid();
  const summary = headerCopy(value.header);
  if (id !== undefined && id !== summary.id || await digest(JSON.stringify(summary)) !== value.headerSha256
    || await digest(JSON.stringify(summary.captureIds)) !== summary.assetSetSha256) throw invalid();
  return { header: summary, headerSha256: value.headerSha256, intentSha256: value.intentSha256, payload: value.payload };
}
async function decodeStored(value: unknown, id: IDBValidKey): Promise<EconomicSourceSaveIntent> {
  const stored = await checkedHeader(value, id);
  try {
    const raw = new TextDecoder("utf-8", { fatal: true }).decode(await stored.payload.arrayBuffer());
    const receipt = receiptCopy(parseInvestigationJson(raw));
    if (JSON.stringify(receipt) !== raw || await digest(raw) !== stored.intentSha256 || JSON.stringify(header(receipt)) !== JSON.stringify(stored.header)) throw invalid();
    await verifyReceipt(receipt); return receipt;
  } catch (error) { throw error instanceof EconomicSourceSaveJournalError ? error : invalid(undefined, error); }
}
// This journal deliberately has its own versioned database. Its immutable full
// proposal survives independently of binary assets and restore-file receipts.
function openDatabase(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    let request: IDBOpenDBRequest, settled = false;
    const fail = (error: EconomicSourceSaveJournalError) => {
      if (settled) return; settled = true; clearTimeout(timer); reject(error);
    };
    const timer = setTimeout(() => fail(unavailable()), TIMEOUT);
    try {
      request = indexedDB.open(ECONOMIC_SOURCE_SAVE_JOURNAL_DATABASE_NAME, 1);
      request.onerror = () => fail(request.error?.name === "VersionError" ? invalid("The source-save intent database has an unsupported version. Existing receipts were kept.") : unavailable(request.error));
      request.onblocked = () => fail(new EconomicSourceSaveJournalError("storage", "Another tab is blocking source-save intent storage. Close that tab and retry the same restore."));
      request.onupgradeneeded = (event) => {
        if (settled || event.oldVersion !== 0 || request.result.objectStoreNames.length) {
          request.transaction?.abort(); fail(invalid()); return;
        }
        request.result.createObjectStore("receipts", { keyPath: "header.id" });
      };
      request.onsuccess = () => {
        const database = request.result;
        if (settled) { database.close(); return; }
        try {
          if (database.version !== 1 || database.objectStoreNames.length !== 1 || !database.objectStoreNames.contains("receipts")) throw invalid();
          const store = database.transaction("receipts", "readonly").objectStore("receipts");
          if (store.keyPath !== "header.id" || store.autoIncrement || store.indexNames.length) throw invalid();
          database.onversionchange = () => database.close();
          settled = true; clearTimeout(timer); resolve(database);
        } catch (error) { database.close(); fail(error instanceof EconomicSourceSaveJournalError ? error : unavailable(error)); }
      };
    } catch (error) { fail(unavailable(error)); }
  });
}
function rawRead(database: IDBDatabase, id: string): Promise<unknown | null> {
  return new Promise((resolve, reject) => {
    let transaction: IDBTransaction | undefined, settled = false, value: unknown, found = false;
    const finish = (error?: unknown) => { if (settled) return; settled = true; clearTimeout(timer); error ? reject(error) : resolve(found ? value : null); };
    const timer = setTimeout(() => { finish(unavailable()); try { transaction?.abort(); } catch { /* Completed reads need no rollback. */ } }, TIMEOUT);
    try {
      transaction = database.transaction("receipts", "readonly");
      const store = transaction.objectStore("receipts"), get = store.get(id), key = store.getKey(id);
      get.onsuccess = () => { value = get.result; }; key.onsuccess = () => { found = key.result !== undefined; };
      transaction.oncomplete = () => finish(); transaction.onabort = () => finish(unavailable(transaction?.error));
      transaction.onerror = () => { /* Final abort reports failure. */ };
    } catch (error) { finish(unavailable(error)); }
  });
}
export async function readEconomicSourceSaveIntent(id: string): Promise<EconomicSourceSaveIntent | null> {
  if (!receiptId(id)) throw invalid("The source-save intent identity is invalid.");
  const database = await openDatabase();
  try { const value = await rawRead(database, id); return value === null ? null : await bounded(decodeStored(value, id)); }
  finally { database.close(); }
}

/** Listing is discovery, not full-source proof: it checks header identities but
 * leaves each private metadata Blob undecoded until an explicit read/retry. */
export async function listEconomicSourceSaveIntents(): Promise<EconomicSourceSaveSummary[]> {
  const database = await openDatabase();
  try {
    const rows = await new Promise<Array<{ key: IDBValidKey; value: unknown }>>((resolve, reject) => {
      let transaction: IDBTransaction | undefined, settled = false;
      const values: Array<{ key: IDBValidKey; value: unknown }> = [];
      const fail = (error: unknown) => { if (!settled) { settled = true; clearTimeout(timer); reject(error); } };
      const timer = setTimeout(() => { fail(unavailable()); try { transaction?.abort(); } catch { /* A completed list needs no rollback. */ } }, TIMEOUT);
      try {
        transaction = database.transaction("receipts", "readonly");
        const request = transaction.objectStore("receipts").openCursor();
        request.onsuccess = () => {
          const cursor = request.result; if (!cursor) return;
          if (values.length >= MAX_INTENTS) { fail(invalid("The source-save intent database exceeds its supported count. Existing receipts were kept.")); transaction!.abort(); return; }
          values.push({ key: cursor.primaryKey, value: cursor.value }); cursor.continue();
        };
        transaction.oncomplete = () => { if (!settled) { settled = true; clearTimeout(timer); resolve(values); } };
        transaction.onabort = () => fail(unavailable(transaction?.error)); transaction.onerror = () => { /* Abort reports failure. */ };
      } catch (error) { fail(unavailable(error)); }
    });
    return await bounded(Promise.all(rows.map(async ({ key, value }) => (await checkedHeader(value, key)).header)));
  } finally { database.close(); }
}

/** The request pump keeps this bounded transaction active while verifying the
 * existing Blob. Mutation runs in its next active callback, so another tab
 * cannot replace an intent between validation and acknowledgement. */
function writeReceipt(database: IDBDatabase, receipt: EconomicSourceSaveIntent, incoming: StoredIntent, complete: EconomicSourceSaveCompletionMode | null): Promise<void> {
  return new Promise((resolve, reject) => {
    let transaction: IDBTransaction | undefined, settled = false, failure: EconomicSourceSaveJournalError | undefined;
    const fail = (error: EconomicSourceSaveJournalError) => { if (!settled) { settled = true; clearTimeout(timer); reject(error); } };
    const timer = setTimeout(() => { fail(unconfirmed()); try { transaction?.abort(); } catch { /* A lost acknowledgement may follow a successful immutable write. */ } }, TIMEOUT);
    try {
      transaction = database.transaction("receipts", "readwrite", { durability: "strict" });
      transaction.oncomplete = () => { if (!settled) { settled = true; clearTimeout(timer); resolve(); } };
      transaction.onabort = () => fail(failure ?? unavailable(transaction?.error)); transaction.onerror = () => { /* Abort reports quota and request errors. */ };
      const store = transaction.objectStore("receipts"), get = store.get(receipt.id), key = store.getKey(receipt.id), count = store.count();
      let previous: unknown, found = false, total = 0, pending = 3, ready = false, replacement: StoredIntent | null = null;
      const abort = (error: unknown) => { failure = error instanceof EconomicSourceSaveJournalError ? error : invalid(undefined, error); try { transaction!.abort(); } catch { fail(failure); } };
      const prepare = async () => {
        if (!found) {
          if (complete || receipt.status === "complete") throw invalid("The pending source-save intent is missing. The acknowledgement was not created.");
          if (total >= MAX_INTENTS) throw new EconomicSourceSaveJournalError("storage", "This browser has reached its 256 source-save intent limit. Existing receipts were kept.");
          replacement = incoming; ready = true; return;
        }
        const current = await decodeStored(previous, receipt.id);
        if (intent(current) !== intent(receipt)) throw invalid("This source-save identity already belongs to different research. Existing intent was kept unchanged.");
        if (!complete && receipt.status === "complete" && current.status !== "complete") throw invalid("A saved pending receipt requires its separate completion acknowledgement.");
        if (complete && current.status === "pending") {
          const completedAt = new Date(Math.max(Date.now(), Date.parse(current.createdAt))).toISOString();
          replacement = await storedReceipt({ ...current, status: "complete", completedAt, completionMode: complete });
        }
        ready = true;
      };
      const pump = () => {
        if (settled) return;
        try {
          if (ready) { if (replacement) found ? store.put(replacement) : store.add(replacement); return; }
          const keepAlive = store.count(); keepAlive.onsuccess = pump;
        } catch (error) { abort(error instanceof DOMException ? unavailable(error) : error); }
      };
      const start = () => { if (--pending) return; void prepare().catch(abort); pump(); };
      get.onsuccess = () => { previous = get.result; start(); }; key.onsuccess = () => { found = key.result !== undefined; start(); };
      count.onsuccess = () => { total = count.result; start(); };
    } catch (error) { try { transaction?.abort(); } catch { /* Keep any completed immutable write. */ } fail(unavailable(error)); }
  });
}
async function persist(receipt: EconomicSourceSaveIntent, complete: EconomicSourceSaveCompletionMode | null): Promise<void> {
  await bounded(verifyReceipt(receipt));
  const incoming = await storedReceipt(receipt), database = await openDatabase();
  try {
    await writeReceipt(database, receipt, incoming, complete);
    try {
      const raw = await rawRead(database, receipt.id);
      if (raw === null) throw unconfirmed();
      const saved = await bounded(decodeStored(raw, receipt.id));
      if (intent(saved) !== intent(receipt) || complete && saved.status !== "complete") throw invalid();
    } catch (error) { throw error instanceof EconomicSourceSaveJournalError && error.code === "integrity" ? error : unconfirmed(error); }
  } finally { database.close(); }
}
export async function saveEconomicSourceSaveIntent(value: EconomicSourceSaveIntent): Promise<void> {
  const receipt = receiptCopy(value);
  // A resumed completed receipt can retry its existing immutable intent. The
  // transaction forbids creating or upgrading completion through this API.
  await persist(receipt, null);
}
export async function completeEconomicSourceSaveIntent(value: EconomicSourceSaveIntent, mode: EconomicSourceSaveCompletionMode): Promise<void> {
  const receipt = receiptCopy(value);
  const completed = normalizeEconomicSourceSaveIntent({ ...receipt, status: "complete", completedAt: new Date(Math.max(Date.now(), Date.parse(receipt.createdAt))).toISOString(), completionMode: mode });
  if (!completed) throw invalid("The requested completion does not match this source set.");
  await persist(receipt, mode);
}
