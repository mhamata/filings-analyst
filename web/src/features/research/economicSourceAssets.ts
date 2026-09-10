import {
  canonicalEconomicSourceJson, normalizeEconomicSourceCapture, normalizeEconomicSourceView,
  verifyEconomicSourceAsset, verifyEconomicSourceCapture,
  MAX_ECONOMIC_SOURCE_BODY_BYTES, MAX_ECONOMIC_SOURCE_MANIFEST_BYTES, MAX_ECONOMIC_SOURCE_VIEW_BYTES,
  type EconomicSourceAsset, type EconomicSourceCapture, type EconomicSourceView,
} from "./economicSourceModels";

export type EconomicSourceAssetErrorCode = "integrity" | "storage" | "network" | "unconfirmed";
export class EconomicSourceAssetError extends Error {
  constructor(readonly code: EconomicSourceAssetErrorCode, message: string, options?: ErrorOptions) {
    super(message, options); this.name = "EconomicSourceAssetError";
  }
}

export const ECONOMIC_SOURCE_DATABASE_NAME = "fa-economic-source-assets-v1";
export const MAX_ECONOMIC_SOURCE_OPERATION_BYTES = 25_000_000;
export const MAX_ECONOMIC_SOURCE_OPERATION_CAPTURES = 128;
const MAX_LOCAL_CAPTURES = 5000;
const MAX_IMPORT_ENTRIES = 10_000;
const DATABASE_VERSION = 1;
const STORE_NAMES = ["bodies", "views", "captures"] as const;
type StoreName = typeof STORE_NAMES[number];
const STORAGE_TIMEOUT_MS = 5000;
const FETCH_TIMEOUT_MS = 15_000;
const MAX_API_JSON_BYTES = MAX_ECONOMIC_SOURCE_VIEW_BYTES + MAX_ECONOMIC_SOURCE_MANIFEST_BYTES + 64;
const encoder = new TextEncoder();
const integrity = (message = "The original source's integrity could not be confirmed.", cause?: unknown) =>
  new EconomicSourceAssetError("integrity", message, { cause });
const storage = (cause?: unknown) => new EconomicSourceAssetError("storage",
  cause instanceof DOMException && cause.name === "QuotaExceededError"
    ? "Browser storage is full. Existing originals were kept; this source set was not saved."
    : "Browser original-source storage is unavailable. Keep your research and retry the same files.", { cause });
const byteLength = (text: string) => encoder.encode(text).byteLength;

/** Reject decoded duplicate keys before parsing the complete bounded response.
 * This parser is independent of personal investigation data and its graph. */
export function parseEconomicSourceApiJson(text: string, maximumBytes = MAX_API_JSON_BYTES): unknown {
  if (typeof text !== "string" || !Number.isSafeInteger(maximumBytes) || maximumBytes < 0
    || maximumBytes > MAX_API_JSON_BYTES || text.length > maximumBytes || byteLength(text) > maximumBytes) {
    throw integrity("The original-source response exceeds its supported size.");
  }
  try {
    const stack: Array<{ keys: Set<string> | null; expectingKey: boolean }> = [];
    for (const match of text.matchAll(/"(?:\\[\s\S]|[^"\\])*"|[{}\[\],:]/g)) {
      const token = match[0];
      if (token === "{" || token === "[") {
        stack.push({ keys: token === "{" ? new Set() : null, expectingKey: token === "{" });
        if (stack.length > 32) throw integrity("The original-source response exceeds its supported nesting.");
        continue;
      }
      if (token === "}" || token === "]") { stack.pop(); continue; }
      const parent = stack.at(-1);
      if (!parent?.keys) continue;
      if (token === ",") { parent.expectingKey = true; continue; }
      if (token.startsWith('"') && parent.expectingKey) {
        const key = JSON.parse(token) as string;
        if (parent.keys.has(key)) throw integrity("The original-source response repeats an object field.");
        parent.keys.add(key); parent.expectingKey = false;
      }
    }
    return JSON.parse(text) as unknown;
  } catch (error) {
    if (error instanceof EconomicSourceAssetError) throw error;
    throw integrity("The original-source response is not valid JSON.", error);
  }
}

function captureCopy(value: unknown): EconomicSourceCapture {
  const capture = normalizeEconomicSourceCapture(value);
  if (!capture) throw integrity("The original-source reference is invalid.");
  // The normalizer returns a detached plain copy before the first await.
  Object.freeze(capture.bindings); Object.freeze(capture);
  return capture;
}

function capturesCopy(values: EconomicSourceCapture[]): EconomicSourceCapture[] {
  if (!Array.isArray(values) || values.length > MAX_LOCAL_CAPTURES
    || Reflect.ownKeys(values).length !== values.length + 1) throw storage();
  const descriptors = Object.getOwnPropertyDescriptors(values), distinct = new Map<string, EconomicSourceCapture>();
  for (let index = 0; index < values.length; index++) {
    const field = descriptors[String(index)];
    if (!field?.enumerable || !("value" in field)) throw integrity("The requested source set contains unsupported data.");
    const capture = captureCopy(field.value), previous = distinct.get(capture.capture_id);
    if (previous && canonicalEconomicSourceJson(previous) !== canonicalEconomicSourceJson(capture)) throw integrity();
    distinct.set(capture.capture_id, capture);
    if (distinct.size > MAX_ECONOMIC_SOURCE_OPERATION_CAPTURES) throw new EconomicSourceAssetError("storage",
      "This requested source set exceeds the 128-original copy limit. Select a smaller set.");
  }
  return [...distinct.values()];
}

/** Portable input is copied as one bounded set before any digest can yield.
 * Inspect wrappers before reading them, and use native typed-array operations
 * so caller-supplied getters/iterators cannot change the bytes being copied. */
function importedAssetsCopy(values: EconomicSourceAsset[]): EconomicSourceAsset[] {
  if (!Array.isArray(values) || values.length > MAX_IMPORT_ENTRIES
    || Reflect.ownKeys(values).length !== values.length + 1) throw storage();
  const fields = Object.getOwnPropertyDescriptors(values), assets = new Map<string, EconomicSourceAsset>();
  const bodies = new Map<string, Uint8Array>(), views = new Map<string, { view: EconomicSourceView; canonical: string }>();
  const nativeLength = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(Uint8Array.prototype), "byteLength")!.get!;
  let payloadBytes = 0;
  for (let index = 0; index < values.length; index++) {
    const field = fields[String(index)];
    if (!field?.enumerable || !("value" in field)) throw integrity("The imported source set contains unsupported data.");
    const value: unknown = field.value;
    if (!value || typeof value !== "object" || ![Object.prototype, null].includes(Object.getPrototypeOf(value))) throw integrity();
    const descriptors = Object.getOwnPropertyDescriptors(value), keys = Reflect.ownKeys(value);
    if (keys.length !== 3 || !["capture", "view", "body"].every((key) => descriptors[key]?.enumerable && "value" in descriptors[key])
      || keys.some((key) => typeof key !== "string" || !["capture", "view", "body"].includes(key))) throw integrity();
    const capture = captureCopy(descriptors.capture.value), view = normalizeEconomicSourceView(descriptors.view.value);
    if (!view) throw integrity("An imported extracted view is invalid.");
    const candidate: unknown = descriptors.body.value;
    let length: number;
    try {
      if (!(candidate instanceof Uint8Array)) throw integrity();
      length = nativeLength.call(candidate) as number;
    } catch (error) { throw integrity("An imported original does not contain a supported byte array.", error); }
    if (length !== capture.byte_length) throw integrity("An imported original has the wrong byte length.");
    const canonicalView = canonicalEconomicSourceJson(view), previousView = views.get(capture.view_sha256);
    const previousBody = bodies.get(capture.body_sha256), previous = assets.get(capture.capture_id);
    if (previous && canonicalEconomicSourceJson(previous.capture) !== canonicalEconomicSourceJson(capture)
      || previousView && previousView.canonical !== canonicalView
      || previousBody && (previousBody.byteLength !== length
        || !Uint8Array.prototype.every.call(candidate, (byte: number, offset: number) => previousBody[offset] === byte))) throw integrity();
    if (!previous && assets.size >= MAX_LOCAL_CAPTURES) throw new EconomicSourceAssetError("storage",
      "This imported set exceeds the 5,000-original capture limit. Select a smaller set.");
    payloadBytes += (previous ? 0 : byteLength(canonicalEconomicSourceJson(capture)))
      + (previousView ? 0 : byteLength(canonicalView)) + (previousBody ? 0 : length);
    if (payloadBytes > MAX_ECONOMIC_SOURCE_OPERATION_BYTES) throw new EconomicSourceAssetError("storage",
      "This imported source set exceeds the 25 MB asset limit. No originals were discarded.");
    const body = previousBody ?? new Uint8Array(length);
    if (!previousBody) Uint8Array.prototype.set.call(body, candidate as Uint8Array);
    bodies.set(capture.body_sha256, body);
    views.set(capture.view_sha256, previousView ?? { view, canonical: canonicalView });
    assets.set(capture.capture_id, { capture, body, view: previousView?.view ?? view });
  }
  return [...assets.values()];
}

function openDatabase(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    let request: IDBOpenDBRequest, settled = false;
    const fail = (error: EconomicSourceAssetError) => {
      if (settled) return;
      settled = true; clearTimeout(timer); reject(error);
    };
    const timer = setTimeout(() => fail(storage()), STORAGE_TIMEOUT_MS);
    try {
      if (typeof indexedDB === "undefined") throw new Error("IndexedDB is unavailable");
      request = indexedDB.open(ECONOMIC_SOURCE_DATABASE_NAME, DATABASE_VERSION);
      request.onblocked = () => fail(new EconomicSourceAssetError("storage",
        "Another tab is blocking original-source storage. Close its source view and retry the same files."));
      request.onerror = () => fail(request.error?.name === "VersionError"
        ? integrity("This browser has an unsupported original-source storage version. Existing files were kept.") : storage(request.error));
      request.onupgradeneeded = (event) => {
        if (settled || event.oldVersion !== 0 || request.result.objectStoreNames.length !== 0) {
          request.transaction?.abort(); fail(integrity("The browser original-source storage schema is incompatible.")); return;
        }
        for (const name of STORE_NAMES) request.result.createObjectStore(name);
      };
      request.onsuccess = () => {
        const database = request.result;
        if (settled) { database.close(); return; }
        try {
          if (database.version !== DATABASE_VERSION || database.objectStoreNames.length !== STORE_NAMES.length
            || STORE_NAMES.some((name) => !database.objectStoreNames.contains(name))) throw integrity();
          const transaction = database.transaction([...STORE_NAMES], "readonly");
          for (const name of STORE_NAMES) {
            const store = transaction.objectStore(name);
            if (store.keyPath !== null || store.autoIncrement || store.indexNames.length) throw integrity();
          }
          database.onversionchange = () => database.close();
          settled = true; clearTimeout(timer); resolve(database);
        } catch (error) { database.close(); fail(error instanceof EconomicSourceAssetError ? error : storage(error)); }
      };
    } catch (error) { fail(storage(error)); }
  });
}

interface StoredObject { found: boolean; value: unknown }
type StoredSet = Record<StoreName, StoredObject>;
function readObjects(database: IDBDatabase, capture: EconomicSourceCapture): Promise<StoredSet> {
  return new Promise((resolve, reject) => {
    const values: StoredSet = { bodies: { found: false, value: undefined }, views: { found: false, value: undefined }, captures: { found: false, value: undefined } };
    let transaction: IDBTransaction | undefined, settled = false;
    const fail = (error: unknown) => { if (!settled) { settled = true; clearTimeout(timer); reject(storage(error)); } };
    const timer = setTimeout(() => { fail(new Error("Read timed out")); try { transaction?.abort(); } catch { /* An already finished read needs no rollback. */ } }, STORAGE_TIMEOUT_MS);
    try {
      transaction = database.transaction([...STORE_NAMES], "readonly");
      transaction.onabort = () => fail(transaction?.error);
      transaction.onerror = () => { /* The abort event provides the final transaction outcome. */ };
      transaction.oncomplete = () => { if (!settled) { settled = true; clearTimeout(timer); resolve(values); } };
      for (const [name, key] of [["bodies", capture.body_sha256], ["views", capture.view_sha256], ["captures", capture.capture_id]] as const) {
        const store = transaction.objectStore(name), request = store.get(key), keyRequest = store.getKey(key);
        request.onsuccess = () => { values[name].value = request.result; };
        keyRequest.onsuccess = () => { values[name].found = keyRequest.result !== undefined; };
      }
    } catch (error) { fail(error); }
  });
}

async function digest(bytes: Uint8Array): Promise<string> {
  const result = await crypto.subtle.digest("SHA-256", new Uint8Array(bytes));
  return Array.from(new Uint8Array(result), (value) => value.toString(16).padStart(2, "0")).join("");
}

async function readLocal(database: IDBDatabase, capture: EconomicSourceCapture): Promise<EconomicSourceAsset | null> {
  const stored = await readObjects(database, capture);
  let view: EconomicSourceView | null = null, body: Uint8Array | null = null;
  // Existing partial objects are checked too. Missing files must not cause a
  // corrupted object to be silently repaired or overwritten during a retry.
  if (stored.captures.found && (typeof stored.captures.value !== "string"
    || stored.captures.value !== canonicalEconomicSourceJson(capture))) throw integrity();
  if (stored.views.found) {
    if (typeof stored.views.value !== "string") throw integrity();
    view = normalizeEconomicSourceView(parseEconomicSourceApiJson(stored.views.value, MAX_ECONOMIC_SOURCE_VIEW_BYTES));
    if (!view || canonicalEconomicSourceJson(view) !== stored.views.value
      || await digest(encoder.encode(stored.views.value)) !== capture.view_sha256) throw integrity();
  }
  if (stored.bodies.found) {
    if (!(stored.bodies.value instanceof Uint8Array) || stored.bodies.value.byteLength !== capture.byte_length) throw integrity();
    body = new Uint8Array(stored.bodies.value);
    if (await digest(body) !== capture.body_sha256) throw integrity();
  }
  if (!stored.captures.found || !view || !body) return null;
  try { return await verifyEconomicSourceAsset({ capture, view, body }); }
  catch (error) { throw integrity(undefined, error); }
}

/** Local-only inspection. A reference alone does not establish local availability. */
export async function readEconomicSourceAsset(value: EconomicSourceCapture): Promise<EconomicSourceAsset | null> {
  const capture = captureCopy(value);
  try { await verifyEconomicSourceCapture(capture); } catch (error) { throw integrity(undefined, error); }
  const database = await openDatabase();
  try { return await readLocal(database, capture); }
  finally { database.close(); }
}

async function fetchBytes(path: string, maximum: number, expectedType: string): Promise<Uint8Array> {
  const controller = new AbortController();
  let reader: ReadableStreamDefaultReader<Uint8Array> | undefined, timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<never>((_, reject) => {
    timer = setTimeout(() => { controller.abort(); void reader?.cancel().catch(() => undefined);
      reject(new EconomicSourceAssetError("network", "The exact archived source request timed out. Retry the same file.")); }, FETCH_TIMEOUT_MS);
  });
  const request = (async () => {
    const response = await fetch(path, { method: "GET", credentials: "same-origin", cache: "no-store",
      redirect: "error", referrerPolicy: "no-referrer", signal: controller.signal });
    if (!response.ok) throw new EconomicSourceAssetError("network", "This exact archived source is unavailable. Its publisher's current page was not substituted.");
    if (response.headers.get("content-type")?.split(";")[0].trim().toLowerCase() !== expectedType) throw integrity("The archived source response has an unexpected format.");
    const declared = response.headers.get("content-length");
    if (declared !== null && (!/^\d+$/.test(declared) || Number(declared) > maximum)) throw integrity("The archived source response exceeds its supported size.");
    if (!response.body) throw integrity("The archived source response has no readable body.");
    reader = response.body.getReader();
    const chunks: Uint8Array[] = []; let length = 0;
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) break;
      length += chunk.value.byteLength;
      if (length > maximum) throw integrity("The decoded archived source exceeds its supported size.");
      chunks.push(chunk.value);
    }
    const bytes = new Uint8Array(length); let offset = 0;
    for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.byteLength; }
    return bytes;
  })();
  try { return await Promise.race([request, timeout]); }
  catch (error) { if (error instanceof EconomicSourceAssetError) throw error;
    throw new EconomicSourceAssetError("network", "The exact archived source could not be retrieved. Retry the same file.", { cause: error }); }
  finally { clearTimeout(timer); controller.abort(); void reader?.cancel().catch(() => undefined); }
}

async function fetchAsset(capture: EconomicSourceCapture): Promise<EconomicSourceAsset> {
  const base = `/api/calendar/economic/sources/${capture.capture_id}`;
  const jsonBytes = await fetchBytes(base, MAX_API_JSON_BYTES, "application/json");
  let value: unknown;
  try { value = parseEconomicSourceApiJson(new TextDecoder("utf-8", { fatal: true }).decode(jsonBytes)); }
  catch (error) { throw error instanceof EconomicSourceAssetError ? error : integrity("The archived source JSON has invalid UTF-8.", error); }
  if (!value || typeof value !== "object" || Array.isArray(value) || Object.keys(value).length !== 2
    || !Object.hasOwn(value, "capture") || !Object.hasOwn(value, "view")) throw integrity();
  const response = value as { capture: unknown; view: unknown };
  const owner = normalizeEconomicSourceCapture(response.capture), view = normalizeEconomicSourceView(response.view);
  if (!owner || !view || canonicalEconomicSourceJson(owner) !== canonicalEconomicSourceJson(capture)) throw integrity("The archived file response does not match the requested source owner.");
  const body = await fetchBytes(`${base}/original`, Math.min(capture.byte_length, MAX_ECONOMIC_SOURCE_BODY_BYTES), "application/octet-stream");
  try { return await verifyEconomicSourceAsset({ capture, view, body }); }
  catch (error) { throw integrity(undefined, error); }
}

interface WriteObject { store: StoreName; key: string; value: string | Uint8Array }
function equalObject(left: unknown, right: string | Uint8Array): boolean {
  return typeof right === "string" ? left === right : left instanceof Uint8Array && left.byteLength === right.byteLength
    && left.every((byte, index) => byte === right[index]);
}
function writeObjects(assets: EconomicSourceAsset[]): WriteObject[] {
  const objects = new Map<string, WriteObject>();
  for (const asset of assets) {
    for (const item of [
      { store: "bodies" as const, key: asset.capture.body_sha256, value: asset.body },
      { store: "views" as const, key: asset.capture.view_sha256, value: canonicalEconomicSourceJson(asset.view) },
      { store: "captures" as const, key: asset.capture.capture_id, value: canonicalEconomicSourceJson(asset.capture) },
    ]) {
      const key = `${item.store}:${item.key}`, previous = objects.get(key);
      if (previous && !equalObject(previous.value, item.value)) throw integrity();
      objects.set(key, item);
    }
  }
  return [...objects.values()];
}
function checkOperationSize(objects: WriteObject[]) {
  const total = objects.reduce((sum, item) => sum + (typeof item.value === "string" ? byteLength(item.value) : item.value.byteLength), 0);
  if (total > MAX_ECONOMIC_SOURCE_OPERATION_BYTES) throw new EconomicSourceAssetError("storage",
    "This requested source set exceeds the 25 MB copy limit. Select a smaller set; no files were discarded.");
}

function commitObjects(database: IDBDatabase, objects: WriteObject[]): Promise<void> {
  return new Promise((resolve, reject) => {
    let transaction: IDBTransaction | undefined, settled = false, failure: EconomicSourceAssetError | undefined;
    const fail = (error: EconomicSourceAssetError) => { if (!settled) { settled = true; clearTimeout(timer); reject(error); } };
    const timer = setTimeout(() => { fail(new EconomicSourceAssetError("unconfirmed",
      "The browser did not confirm saving every original. Keep your research and retry this exact set."));
      try { transaction?.abort(); } catch { /* A lost acknowledgement can follow a successful commit; keep its files. */ }
    }, STORAGE_TIMEOUT_MS);
    try {
      transaction = database.transaction([...STORE_NAMES], "readwrite", { durability: "strict" });
      transaction.oncomplete = () => { if (!settled) { settled = true; clearTimeout(timer); resolve(); } };
      transaction.onabort = () => fail(failure ?? storage(transaction?.error));
      transaction.onerror = () => { /* Abort reports quota and request failures without a partial commit. */ };
      const stored = objects.map((): StoredObject => ({ found: false, value: undefined }));
      let pending = objects.length * 2 + 1, captureCount = 0;
      const ready = () => {
        if (--pending || settled) return;
        try {
          const missingCaptures = objects.filter((item, index) => item.store === "captures" && !stored[index].found).length;
          if (captureCount + missingCaptures > MAX_LOCAL_CAPTURES) throw new EconomicSourceAssetError("storage",
            "This browser has reached its 5,000-original capture limit. Existing files were kept.");
          for (let index = 0; index < objects.length; index++) {
            const item = objects[index], previous = stored[index];
            if (previous.found && !equalObject(previous.value, item.value)) throw integrity("An existing original is altered. It was kept unchanged for recovery.");
          }
          // Hashing happens before this transaction. Inside its active request
          // callback, exact equality to the verified objects proves safe reuse.
          // Never await crypto here: IndexedDB could commit between awaits.
          for (let index = 0; index < objects.length; index++) if (!stored[index].found) {
            const item = objects[index]; transaction!.objectStore(item.store).add(item.value, item.key);
          }
        } catch (error) { failure = error instanceof EconomicSourceAssetError ? error : storage(error); transaction!.abort(); }
      };
      const count = transaction.objectStore("captures").count();
      count.onsuccess = () => { captureCount = count.result; ready(); };
      objects.forEach((item, index) => {
        const store = transaction!.objectStore(item.store), value = store.get(item.key), key = store.getKey(item.key);
        value.onsuccess = () => { stored[index].value = value.result; ready(); };
        key.onsuccess = () => { stored[index].found = key.result !== undefined; ready(); };
      });
    } catch (error) { try { transaction?.abort(); } catch { /* Keep any already committed immutable objects. */ }
      fail(error instanceof EconomicSourceAssetError ? error : storage(error)); }
  });
}

/** The shared readback compares every unique object to its fully verified input.
 * A single snapshot avoids loading a shared large body once per capture and
 * replaces the former per-capture readback loop without weakening its proof. */
function confirmObjects(database: IDBDatabase, objects: WriteObject[]): Promise<void> {
  return new Promise((resolve, reject) => {
    let transaction: IDBTransaction | undefined, settled = false, failure: EconomicSourceAssetError | undefined;
    const fail = (error: EconomicSourceAssetError) => { if (!settled) { settled = true; clearTimeout(timer); reject(error); } };
    const timer = setTimeout(() => { fail(storage()); try { transaction?.abort(); } catch { /* A completed read needs no rollback. */ } }, STORAGE_TIMEOUT_MS);
    try {
      transaction = database.transaction([...STORE_NAMES], "readonly");
      transaction.oncomplete = () => { if (!settled) { settled = true; clearTimeout(timer); resolve(); } };
      transaction.onabort = () => fail(failure ?? storage(transaction?.error));
      transaction.onerror = () => { /* The abort event reports the final readback outcome. */ };
      for (const item of objects) {
        const request = transaction.objectStore(item.store).get(item.key);
        request.onsuccess = () => {
          if (!equalObject(request.result, item.value)) {
            failure = request.result === undefined ? storage() : integrity();
            transaction!.abort();
          }
        };
      }
    } catch (error) { fail(error instanceof EconomicSourceAssetError ? error : storage(error)); }
  });
}

/** Both network copy and offline import share one append-only commit/readback
 * boundary. Keeping this in one place prevents their recovery behavior drifting. */
async function commitVerifiedAssets(database: IDBDatabase, assets: EconomicSourceAsset[]): Promise<void> {
  const objects = writeObjects(assets); checkOperationSize(objects);
  await commitObjects(database, objects);
  try { await confirmObjects(database, objects); }
  catch (error) {
    if (error instanceof EconomicSourceAssetError && error.code === "integrity") throw error;
    throw new EconomicSourceAssetError("unconfirmed", "The files may be saved, but the browser could not confirm every original. Retry this exact set.", { cause: error });
  }
}

/** Copy one explicit complete set. There is no eviction, publisher fallback or
 * localStorage binary payload. Browser quota is the total byte boundary; the
 * transaction also enforces 5,000 captures and each operation stays within 25 MB. */
export async function saveEconomicSourceAssets(values: EconomicSourceCapture[]): Promise<void> {
  const captures = capturesCopy(values);
  if (!captures.length) return;
  try { for (const capture of captures) await verifyEconomicSourceCapture(capture); }
  catch (error) { throw integrity(undefined, error); }
  const minimum = new Map(captures.map((capture) => [capture.body_sha256, capture.byte_length]));
  if ([...minimum.values()].reduce((sum, length) => sum + length, 0) > MAX_ECONOMIC_SOURCE_OPERATION_BYTES) {
    throw new EconomicSourceAssetError("storage", "This requested source set exceeds the 25 MB copy limit. Select a smaller set.");
  }
  const database = await openDatabase();
  try {
    const assets: EconomicSourceAsset[] = [], missing: EconomicSourceCapture[] = [];
    const bodies = new Map<string, Uint8Array>(), views = new Map<string, EconomicSourceView>();
    const collect = (asset: EconomicSourceAsset) => {
      const body = bodies.get(asset.capture.body_sha256) ?? asset.body, view = views.get(asset.capture.view_sha256) ?? asset.view;
      bodies.set(asset.capture.body_sha256, body); views.set(asset.capture.view_sha256, view);
      assets.push({ capture: asset.capture, body, view }); checkOperationSize(writeObjects(assets));
    };
    for (const capture of captures) {
      const asset = await readLocal(database, capture);
      if (asset) collect(asset); else missing.push(capture);
    }
    for (const capture of missing) collect(await fetchAsset(capture));
    await commitVerifiedAssets(database, assets);
  } finally { database.close(); }
}

/** Import an explicit verified portable set without any network request. The
 * 128-ID API copy ceiling does not apply: one bounded 25 MB import may contain
 * up to 5,000 distinct small captures, committed together without chunking. */
export async function importEconomicSourceAssets(values: EconomicSourceAsset[]): Promise<void> {
  const assets = importedAssetsCopy(values);
  if (!assets.length) return;
  try {
    const verifiedData = new Set<string>();
    for (const asset of assets) {
      await verifyEconomicSourceCapture(asset.capture);
      const key = `${asset.capture.body_sha256}:${asset.capture.view_sha256}:${asset.capture.media_type}`;
      // Every manifest is verified. Exact synchronous equality established
      // shared bytes/views before yielding, so their hashes need checking once.
      if (!verifiedData.has(key)) { await verifyEconomicSourceAsset(asset); verifiedData.add(key); }
    }
  } catch (error) { throw integrity(undefined, error); }
  const database = await openDatabase();
  try { await commitVerifiedAssets(database, assets); }
  finally { database.close(); }
}
