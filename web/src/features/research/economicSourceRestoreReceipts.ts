import {
  normalizeInvestigationBackup, parseInvestigationJson, INVESTIGATION_BACKUP_LIMIT,
  type InvestigationBackup,
} from "./investigationTransfer";
import { economicPortableSourceCaptures } from "./economicSourcePortable";
import { verifyEconomicSourceCapture } from "./economicSourceModels";

export interface EconomicSourceRestoreReceipt {
  schemaVersion: 1;
  id: string;
  createdAt: string;
  metadata: InvestigationBackup;
  captureIds: string[];
  metadataSha256: string;
  assetSetSha256: string;
  status: "pending" | "complete";
  completedAt: string | null;
}
export type EconomicSourceRestoreReceiptSummary = Omit<EconomicSourceRestoreReceipt, "metadata">;
export class EconomicSourceRestoreReceiptError extends Error {
  constructor(readonly code: "integrity" | "storage" | "unconfirmed", message: string, options?: ErrorOptions) {
    super(message, options); this.name = "EconomicSourceRestoreReceiptError";
  }
}
export const ECONOMIC_SOURCE_RESTORE_RECEIPT_DATABASE_NAME = "fa-economic-source-restore-receipts-v1";
const TIMEOUT = 5000;
const MAX_RECEIPTS = 256;
const encoder = new TextEncoder();
const headerFields = ["schemaVersion", "id", "createdAt", "captureIds", "metadataSha256", "assetSetSha256", "status", "completedAt"];
interface StoredReceipt { header: EconomicSourceRestoreReceiptSummary; headerSha256: string; metadata: Blob }
const invalid = (message = "The restore receipt's integrity could not be confirmed.", cause?: unknown) =>
  new EconomicSourceRestoreReceiptError("integrity", message, { cause });
const unavailable = (cause?: unknown) => new EconomicSourceRestoreReceiptError("storage",
  cause instanceof DOMException && cause.name === "QuotaExceededError"
    ? "Browser storage is full. Existing restore receipts were kept; retry the same restore after making space."
    : "Restore receipt storage is unavailable. Keep the recovery file and retry the same restore.", { cause });
const unconfirmed = (cause?: unknown) => new EconomicSourceRestoreReceiptError("unconfirmed",
  "The browser did not confirm this restore receipt. Keep the recovery file and retry this exact restore.", { cause });
const receiptId = (value: unknown): value is string => typeof value === "string"
  && /^source-restore-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.exec(value)?.[0] === value;
const hash = (value: unknown): value is string => typeof value === "string" && value.length === 64 && /^[0-9a-f]{64}$/.test(value);
const clock = (value: unknown): value is string => typeof value === "string" && Number.isFinite(Date.parse(value))
  && new Date(value).toISOString() === value;
function fields(value: unknown, expected: string[]): value is Record<string, unknown> {
  if (!value || typeof value !== "object" || ![Object.prototype, null].includes(Object.getPrototypeOf(value))) return false;
  const descriptors = Object.getOwnPropertyDescriptors(value), names = Reflect.ownKeys(value);
  return names.length === expected.length && names.every((name) => typeof name === "string" && expected.includes(name)
    && descriptors[name].enumerable && "value" in descriptors[name]);
}
function headerCopy(value: unknown): EconomicSourceRestoreReceiptSummary {
  if (!fields(value, headerFields) || value.schemaVersion !== 1 || !receiptId(value.id) || !clock(value.createdAt)
    || !hash(value.metadataSha256) || !hash(value.assetSetSha256) || !Array.isArray(value.captureIds)
    || value.captureIds.length > 5000 || Reflect.ownKeys(value.captureIds).length !== value.captureIds.length + 1
    || value.status !== "pending" && value.status !== "complete") throw invalid();
  const descriptors = Object.getOwnPropertyDescriptors(value.captureIds), ids: string[] = [];
  for (let index = 0; index < value.captureIds.length; index++) {
    const entry = descriptors[String(index)];
    if (!entry?.enumerable || !("value" in entry) || !hash(entry.value) || index > 0 && ids[index - 1] >= entry.value) throw invalid();
    ids.push(entry.value);
  }
  if (value.status === "pending" ? value.completedAt !== null
    : !clock(value.completedAt) || value.completedAt < value.createdAt) throw invalid();
  return { schemaVersion: 1, id: value.id, createdAt: value.createdAt, captureIds: ids,
    metadataSha256: value.metadataSha256, assetSetSha256: value.assetSetSha256,
    status: value.status as "pending" | "complete", completedAt: value.completedAt as string | null };
}
function metadataCopy(value: unknown): InvestigationBackup {
  const metadata = normalizeInvestigationBackup(value);
  if (!metadata) throw invalid("The restore receipt contains invalid or oversized research metadata.");
  return metadata;
}
function receiptCopy(value: unknown): EconomicSourceRestoreReceipt {
  if (!fields(value, [...headerFields, "metadata"])) throw invalid();
  const { metadata, ...header } = value;
  return { ...headerCopy(header), metadata: metadataCopy(metadata) };
}
async function digest(value: string): Promise<string> {
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", encoder.encode(value))),
    (byte) => byte.toString(16).padStart(2, "0")).join("");
}
async function sourceIds(metadata: InvestigationBackup): Promise<string[]> {
  const captures = economicPortableSourceCaptures(metadata);
  for (const capture of captures) await verifyEconomicSourceCapture(capture);
  return captures.map((capture) => capture.capture_id).sort();
}
async function verifyReceipt(receipt: EconomicSourceRestoreReceipt): Promise<void> {
  try {
    const ids = await sourceIds(receipt.metadata);
    if (JSON.stringify(ids) !== JSON.stringify(receipt.captureIds)
      || await digest(JSON.stringify(receipt.metadata)) !== receipt.metadataSha256
      || await digest(JSON.stringify(ids)) !== receipt.assetSetSha256) throw invalid();
  } catch (error) { throw error instanceof EconomicSourceRestoreReceiptError ? error : invalid(undefined, error); }
}
function header(receipt: EconomicSourceRestoreReceipt): EconomicSourceRestoreReceiptSummary {
  const { metadata: _metadata, ...value } = receipt;
  return headerCopy(value);
}
function intent(receipt: EconomicSourceRestoreReceipt): string {
  return JSON.stringify({ ...header(receipt), status: "pending", completedAt: null, metadata: receipt.metadata });
}
function bounded<T>(work: Promise<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(unavailable()), TIMEOUT);
    work.then((value) => { clearTimeout(timer); resolve(value); }, (error) => { clearTimeout(timer); reject(error); });
  });
}

/** Pure construction captures detached V1 metadata before the first await.
 * Its closure includes every direct and calendar publication dependency. */
export async function createEconomicSourceRestoreReceipt(value: InvestigationBackup): Promise<EconomicSourceRestoreReceipt> {
  const metadata = metadataCopy(value), id = `source-restore-${crypto.randomUUID()}`, createdAt = new Date().toISOString();
  const captureIds = await sourceIds(metadata);
  return { schemaVersion: 1, id, createdAt, metadata, captureIds,
    metadataSha256: await digest(JSON.stringify(metadata)), assetSetSha256: await digest(JSON.stringify(captureIds)),
    status: "pending", completedAt: null };
}
async function storedReceipt(receipt: EconomicSourceRestoreReceipt): Promise<StoredReceipt> {
  const summary = header(receipt);
  return { header: summary, headerSha256: await digest(JSON.stringify(summary)),
    metadata: new Blob([JSON.stringify(receipt.metadata)], { type: "application/json" }) };
}
async function checkedHeader(value: unknown, id?: IDBValidKey): Promise<StoredReceipt> {
  if (!fields(value, ["header", "headerSha256", "metadata"]) || !(value.metadata instanceof Blob)
    || value.metadata.size < 1 || value.metadata.size > INVESTIGATION_BACKUP_LIMIT || value.metadata.type !== "application/json"
    || !hash(value.headerSha256)) throw invalid();
  const summary = headerCopy(value.header);
  if (id !== undefined && id !== summary.id || await digest(JSON.stringify(summary)) !== value.headerSha256
    || await digest(JSON.stringify(summary.captureIds)) !== summary.assetSetSha256) throw invalid();
  return { header: summary, headerSha256: value.headerSha256, metadata: value.metadata };
}
async function decodeStored(value: unknown, id: IDBValidKey): Promise<EconomicSourceRestoreReceipt> {
  const stored = await checkedHeader(value, id);
  try {
    const raw = new TextDecoder("utf-8", { fatal: true }).decode(await stored.metadata.arrayBuffer());
    const metadata = metadataCopy(parseInvestigationJson(raw));
    if (JSON.stringify(metadata) !== raw) throw invalid();
    const receipt = { ...stored.header, metadata };
    await verifyReceipt(receipt);
    return receipt;
  } catch (error) { throw error instanceof EconomicSourceRestoreReceiptError ? error : invalid(undefined, error); }
}
function openDatabase(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    let request: IDBOpenDBRequest, settled = false;
    const fail = (error: EconomicSourceRestoreReceiptError) => {
      if (settled) return; settled = true; clearTimeout(timer); reject(error);
    };
    const timer = setTimeout(() => fail(unavailable()), TIMEOUT);
    try {
      request = indexedDB.open(ECONOMIC_SOURCE_RESTORE_RECEIPT_DATABASE_NAME, 1);
      request.onerror = () => fail(request.error?.name === "VersionError" ? invalid("The restore receipt database has an unsupported version. Existing receipts were kept.") : unavailable(request.error));
      request.onblocked = () => fail(new EconomicSourceRestoreReceiptError("storage", "Another tab is blocking restore receipt storage. Close that tab and retry the same restore."));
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
        } catch (error) { database.close(); fail(error instanceof EconomicSourceRestoreReceiptError ? error : unavailable(error)); }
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
export async function readEconomicSourceRestoreReceipt(id: string): Promise<EconomicSourceRestoreReceipt | null> {
  if (!receiptId(id)) throw invalid("The restore receipt identity is invalid.");
  const database = await openDatabase();
  try { const value = await rawRead(database, id); return value === null ? null : await bounded(decodeStored(value, id)); }
  finally { database.close(); }
}

/** Listing is discovery, not full-source proof: it checks header identities but
 * leaves each private metadata Blob undecoded until an explicit read/retry. */
export async function listEconomicSourceRestoreReceipts(): Promise<EconomicSourceRestoreReceiptSummary[]> {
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
          if (values.length >= MAX_RECEIPTS) { fail(invalid("The restore receipt database exceeds its supported count. Existing receipts were kept.")); transaction!.abort(); return; }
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
function writeReceipt(database: IDBDatabase, receipt: EconomicSourceRestoreReceipt, incoming: StoredReceipt, complete: boolean): Promise<void> {
  return new Promise((resolve, reject) => {
    let transaction: IDBTransaction | undefined, settled = false, failure: EconomicSourceRestoreReceiptError | undefined;
    const fail = (error: EconomicSourceRestoreReceiptError) => { if (!settled) { settled = true; clearTimeout(timer); reject(error); } };
    const timer = setTimeout(() => { fail(unconfirmed()); try { transaction?.abort(); } catch { /* A lost acknowledgement may follow a successful immutable write. */ } }, TIMEOUT);
    try {
      transaction = database.transaction("receipts", "readwrite", { durability: "strict" });
      transaction.oncomplete = () => { if (!settled) { settled = true; clearTimeout(timer); resolve(); } };
      transaction.onabort = () => fail(failure ?? unavailable(transaction?.error)); transaction.onerror = () => { /* Abort reports quota and request errors. */ };
      const store = transaction.objectStore("receipts"), get = store.get(receipt.id), key = store.getKey(receipt.id), count = store.count();
      let previous: unknown, found = false, total = 0, pending = 3, ready = false, replacement: StoredReceipt | null = null;
      const abort = (error: unknown) => { failure = error instanceof EconomicSourceRestoreReceiptError ? error : invalid(undefined, error); try { transaction!.abort(); } catch { fail(failure); } };
      const prepare = async () => {
        if (!found) {
          if (complete || receipt.status === "complete") throw invalid("The pending restore receipt is missing. The acknowledgement was not created.");
          if (total >= MAX_RECEIPTS) throw new EconomicSourceRestoreReceiptError("storage", "This browser has reached its 256 restore-receipt limit. Existing receipts were kept.");
          replacement = incoming; ready = true; return;
        }
        const current = await decodeStored(previous, receipt.id);
        if (intent(current) !== intent(receipt)) throw invalid("This restore identity already belongs to different research. Existing intent was kept unchanged.");
        if (!complete && receipt.status === "complete" && current.status !== "complete") throw invalid("A saved pending receipt requires its separate completion acknowledgement.");
        if (complete && current.status === "pending") {
          const completedAt = new Date(Math.max(Date.now(), Date.parse(current.createdAt))).toISOString();
          replacement = await storedReceipt({ ...current, status: "complete", completedAt });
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
async function persist(receipt: EconomicSourceRestoreReceipt, complete: boolean): Promise<void> {
  await bounded(verifyReceipt(receipt));
  const incoming = await storedReceipt(receipt), database = await openDatabase();
  try {
    await writeReceipt(database, receipt, incoming, complete);
    try {
      const raw = await rawRead(database, receipt.id);
      if (raw === null) throw unconfirmed();
      const saved = await bounded(decodeStored(raw, receipt.id));
      if (intent(saved) !== intent(receipt) || complete && saved.status !== "complete") throw invalid();
    } catch (error) { throw error instanceof EconomicSourceRestoreReceiptError && error.code === "integrity" ? error : unconfirmed(error); }
  } finally { database.close(); }
}
export async function saveEconomicSourceRestoreReceipt(value: EconomicSourceRestoreReceipt): Promise<void> {
  const receipt = receiptCopy(value);
  // A resumed completed receipt can retry its existing immutable intent. The
  // transaction forbids creating or upgrading completion through this API.
  await persist(receipt, false);
}
export async function completeEconomicSourceRestoreReceipt(value: EconomicSourceRestoreReceipt): Promise<void> {
  const receipt = receiptCopy(value);
  await persist(receipt, true);
}
