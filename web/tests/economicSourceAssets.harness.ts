/** Test-only browser exports. This module is never imported by the product. */
import {
  ECONOMIC_SOURCE_DATABASE_NAME, readEconomicSourceAsset, saveEconomicSourceAssets, importEconomicSourceAssets,
  EconomicSourceAssetError,
} from "../src/features/research/economicSourceAssets";
import { canonicalEconomicSourceJson, type EconomicSourceAsset, type EconomicSourceCapture, type EconomicSourceView } from "../src/features/research/economicSourceModels";
export * from "../src/features/research/economicSourceAssets";
export { canonicalEconomicSourceJson } from "../src/features/research/economicSourceModels";

export async function attemptSave(captures: unknown[]) {
  try { await saveEconomicSourceAssets(captures as EconomicSourceCapture[]); return { status: "saved" }; }
  catch (error) { return { status: "error", code: error instanceof EconomicSourceAssetError ? error.code : "unexpected",
    message: error instanceof Error ? error.message : String(error) }; }
}
export async function attemptImport(assets: unknown[]) {
  try { await importEconomicSourceAssets(assets as EconomicSourceAsset[]); return { status: "saved" }; }
  catch (error) { return { status: "error", code: error instanceof EconomicSourceAssetError ? error.code : "unexpected",
    message: error instanceof Error ? error.message : String(error) }; }
}
export function fixtureAssets(values: Array<{ capture: EconomicSourceCapture; view: EconomicSourceView; body_base64: string }>): EconomicSourceAsset[] {
  return values.map((value) => ({ capture: structuredClone(value.capture), view: structuredClone(value.view),
    body: Uint8Array.from(atob(value.body_base64), (character) => character.charCodeAt(0)) }));
}
export async function attemptRead(capture: unknown) {
  try {
    const value = await readEconomicSourceAsset(capture as EconomicSourceCapture);
    if (!value) return { status: "missing" };
    let text = "";
    for (const byte of value.body) text += String.fromCharCode(byte);
    return { status: "read", capture: value.capture, view: value.view, body_base64: btoa(text) };
  } catch (error) { return { status: "error", code: error instanceof EconomicSourceAssetError ? error.code : "unexpected",
    message: error instanceof Error ? error.message : String(error) }; }
}
async function database() {
  return await new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open(ECONOMIC_SOURCE_DATABASE_NAME, 1);
    request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error);
  });
}
export async function counts() {
  const db = await database();
  try {
    const output: Record<string, number> = {};
    await new Promise<void>((resolve, reject) => {
      const transaction = db.transaction(["bodies", "views", "captures"], "readonly");
      for (const name of ["bodies", "views", "captures"]) {
        const request = transaction.objectStore(name).count(); request.onsuccess = () => { output[name] = request.result; };
      }
      transaction.oncomplete = () => resolve(); transaction.onabort = () => reject(transaction.error);
    });
    return output;
  } finally { db.close(); }
}
export async function tamper(store: string, key: string, value: unknown, remove = false) {
  const db = await database();
  try {
    await new Promise<void>((resolve, reject) => {
      const transaction = db.transaction([store], "readwrite");
      if (remove) transaction.objectStore(store).delete(key); else transaction.objectStore(store).put(value, key);
      transaction.oncomplete = () => resolve(); transaction.onabort = () => reject(transaction.error);
    });
  } finally { db.close(); }
}
export async function raw(store: string, key: string) {
  const db = await database();
  try {
    return await new Promise<unknown>((resolve, reject) => {
      const request = db.transaction([store], "readonly").objectStore(store).get(key);
      request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error);
    });
  } finally { db.close(); }
}
export async function differentCapture(capture: EconomicSourceCapture, index: number, large = false) {
  const unsigned = { ...capture, release_id: `explicit-test-release-${index}`, ...(large ? { byte_length: 2_000_000,
    body_sha256: index.toString(16).padStart(64, "0") } : {}) } as Partial<EconomicSourceCapture>;
  delete unsigned.capture_id;
  const bytes = new TextEncoder().encode(canonicalEconomicSourceJson(unsigned));
  const hash = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)), (value) => value.toString(16).padStart(2, "0")).join("");
  return { ...unsigned, capture_id: hash } as EconomicSourceCapture;
}
