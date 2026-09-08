/** Test-only entry point; no production component imports this harness. */
import * as receipts from "../src/features/research/economicSourceRestoreReceipts";
import { emptyInvestigationContent } from "../src/features/research/investigationModels";
import { associateCalendarPublication, createCalendarPreparation } from "../src/features/research/calendarPreparation";
import { snapshotCalendarEvent } from "../src/features/research/calendarSnapshot";
import type { InvestigationBackup } from "../src/features/research/investigationTransfer";
import type { EconomicSnapshot } from "../src/features/research/economicSnapshot";
import golden from "../src/features/research/__fixtures__/economic-sources/cross-language-golden.json";
export * from "../src/features/research/economicSourceRestoreReceipts";

export function fixtureMetadata(): InvestigationBackup {
  const snapshot = (name: string) => structuredClone(golden.snapshots.find((value) => value.name === name)!.retained) as unknown as EconomicSnapshot;
  const event = { id: "receipt-fomc-calendar", date: "2026-07-29", time: null, title: "FOMC decision", agency: "Federal Reserve",
    topic: "rates", importance: "high" as const, previous: null, description: "Synthetic receipt acceptance event",
    source_url: "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", exposed_tickers: [] };
  const calendar = snapshotCalendarEvent("economic", event, { earnings: [], economic: [event], source: "Synthetic receipt acceptance",
    availability: "healthy", is_synthetic: true, as_of: "2026-07-01", timezone: "America/New_York", message: "Test only" })!;
  const preparation = associateCalendarPublication(createCalendarPreparation(calendar, "My private policy question"),
    { kind: "economic", economic: snapshot("generated-fomc") }, "My explicit association")!;
  return { format: "filings-analyst-investigations", schemaVersion: 1, id: "receipt-backup-fixture", createdAt: "2026-09-08T01:00:00.000Z",
    scope: "single-record", warnings: [], records: [{ kind: "version", persistenceAtExport: "saved", record: {
      schemaVersion: 3, id: "receipt-version", investigationId: "receipt-investigation", ticker: "MSFT", createdAt: "2026-09-08T01:00:00.000Z",
      parentVersionIds: [], generation: 1, content: { ...emptyInvestigationContent(), title: "PRIVATE_RESTORE_INTENT",
        attachments: [{ id: "receipt-michigan", stance: "context", note: "Private interpretation", snapshot: { kind: "economic", economic: snapshot("retained-michigan") } }],
        calendarPreparations: [preparation] },
    } }] };
}
export async function attempt(operation: "save" | "complete" | "read" | "list", value?: unknown) {
  try {
    if (operation === "save") await receipts.saveEconomicSourceRestoreReceipt(value as receipts.EconomicSourceRestoreReceipt);
    if (operation === "complete") await receipts.completeEconomicSourceRestoreReceipt(value as receipts.EconomicSourceRestoreReceipt);
    if (operation === "read") return { status: "read", receipt: await receipts.readEconomicSourceRestoreReceipt(value as string) };
    if (operation === "list") return { status: "listed", summaries: await receipts.listEconomicSourceRestoreReceipts() };
    return { status: "saved" };
  } catch (error) { return { status: "error", code: error instanceof receipts.EconomicSourceRestoreReceiptError ? error.code : "unexpected",
    message: error instanceof Error ? error.message : String(error) }; }
}
export async function database(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(receipts.ECONOMIC_SOURCE_RESTORE_RECEIPT_DATABASE_NAME, 1);
    request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error);
  });
}
export async function raw(id: string) {
  const db = await database();
  try {
    return await new Promise<{ header: receipts.EconomicSourceRestoreReceiptSummary; headerSha256: string; metadata: Blob }>((resolve, reject) => {
      const request = db.transaction("receipts", "readonly").objectStore("receipts").get(id);
      request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error);
    });
  } finally { db.close(); }
}
export async function put(value: unknown): Promise<void> {
  const db = await database();
  try {
    await new Promise<void>((resolve, reject) => {
      const transaction = db.transaction("receipts", "readwrite");
      transaction.objectStore("receipts").put(value);
      transaction.oncomplete = () => resolve(); transaction.onabort = () => reject(transaction.error);
    });
  } finally { db.close(); }
}
