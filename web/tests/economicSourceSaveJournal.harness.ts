/** Test-only entry point: real model/journal/IDB, no production imports. */
import * as journal from "../src/features/research/economicSourceSaveJournal";
import { createEconomicSourceSaveIntent, economicSourceSaveDigest, type EconomicSourceSaveIntent } from "../src/features/research/economicSourceSaveIntent";
import { emptyInvestigationContent } from "../src/features/research/investigationModels";
import { createInvestigationStore } from "../src/features/research/investigationStore";
import type { EconomicSnapshot } from "../src/features/research/economicSnapshot";
import golden from "../src/features/research/__fixtures__/economic-sources/cross-language-golden.json";
export * from "../src/features/research/economicSourceSaveJournal";
export * from "../src/features/research/economicSourceSaveIntent";
export async function fixtureIntent() {
  const source = structuredClone(golden.snapshots.find((entry) => entry.name === "generated-fomc")!.retained) as unknown as EconomicSnapshot;
  const investigationId = `investigation-${crypto.randomUUID()}`, store = createInvestigationStore();
  return createEconomicSourceSaveIntent({ kind: "economic_attachment", source, target: null, ticker: "MSFT", investigationId,
    baselineSignature: store.getState().sourceSaveSignature(investigationId), content: { ...emptyInvestigationContent(), title: "Private recovery question",
      question: "PRIVATE_SAVE_QUESTION", attachments: [{ id: `attachment-${crypto.randomUUID()}`, stance: "context", note: "Private explanation", snapshot: { kind: "economic", economic: source } }] } });
}
export async function changedIntent(original: EconomicSourceSaveIntent) {
  const value = structuredClone(original); value.candidate.content.question = "Different private question";
  value.candidateSha256 = await economicSourceSaveDigest(JSON.stringify(value.candidate)); return value;
}
export async function attempt(operation: "save" | "complete" | "read" | "list", value?: unknown) {
  try {
    if (operation === "save") await journal.saveEconomicSourceSaveIntent(value as EconomicSourceSaveIntent);
    if (operation === "complete") await journal.completeEconomicSourceSaveIntent(value as EconomicSourceSaveIntent, "originals_checked");
    if (operation === "read") return { status: "read", intent: await journal.readEconomicSourceSaveIntent(value as string) };
    if (operation === "list") return { status: "listed", summaries: await journal.listEconomicSourceSaveIntents() };
    return { status: "saved" };
  } catch (error) { return { status: "error", code: error instanceof journal.EconomicSourceSaveJournalError ? error.code : "unexpected", message: error instanceof Error ? error.message : String(error) }; }
}
export async function database(): Promise<IDBDatabase> { return new Promise((resolve, reject) => {
  const request = indexedDB.open(journal.ECONOMIC_SOURCE_SAVE_JOURNAL_DATABASE_NAME, 1);
  request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error);
}); }
export async function raw(id: string) {
  const db = await database(); try { return await new Promise<{ header: Record<string, unknown>; headerSha256: string; intentSha256: string; payload: Blob }>((resolve, reject) => {
    const request = db.transaction("receipts", "readonly").objectStore("receipts").get(id);
    request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error);
  }); } finally { db.close(); }
}
export async function put(value: unknown) {
  const db = await database(); try { await new Promise<void>((resolve, reject) => {
    const transaction = db.transaction("receipts", "readwrite"); transaction.objectStore("receipts").put(value);
    transaction.oncomplete = () => resolve(); transaction.onabort = () => reject(transaction.error);
  }); } finally { db.close(); }
}
