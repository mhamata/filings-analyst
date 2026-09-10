/** Test-only acceptance entry: retained source inputs arrive from local files.
 * The constructed research and provenance envelopes are labelled fixtures. */
import { createInvestigationStore } from "../src/features/research/investigationStore";
import { createInvestigationBackup } from "../src/features/research/investigationTransfer";
import { normalizeEconomicSnapshot } from "../src/features/research/economicSnapshot";
import { importEconomicSourceAssets, readEconomicSourceAsset } from "../src/features/research/economicSourceAssets";
import type { EconomicSourceCapture, EconomicSourceView } from "../src/features/research/economicSourceModels";
export { listEconomicSourceRestoreReceipts, readEconomicSourceRestoreReceipt } from "../src/features/research/economicSourceRestoreReceipts";

export async function seedAllFamilies(input: { snapshots: unknown[]; assets: Array<{ capture: EconomicSourceCapture; view: EconomicSourceView; body_base64: string }> }) {
  const snapshots = input.snapshots.map((value) => {
    const snapshot = normalizeEconomicSnapshot(value);
    if (!snapshot) throw new Error("Retained release fixture was rejected");
    return snapshot;
  });
  await importEconomicSourceAssets(input.assets.map((value) => ({ capture: value.capture, view: value.view,
    body: Uint8Array.from(atob(value.body_base64), (character) => character.charCodeAt(0)) })));
  const store = createInvestigationStore(), state = store.getState();
  const draft = state.createInvestigation("MSFT", { title: "Retained publications: all 11 families",
    question: "PRIVATE_ALL_FAMILY_RECOVERY: do the historical originals change my view?",
    workingView: "Synthetic acceptance research using unchanged retained publication records; no fresh source checks.",
    attachments: snapshots.map((economic, index) => ({ id: `retained-attachment-${index}`, stance: "context", note: "Actual retained source record inside a constructed test envelope.", snapshot: { kind: "economic", economic } })) });
  if (!draft) throw new Error("Could not create fixture investigation");
  const first = state.saveUpdate(draft);
  if (first.status !== "saved") throw new Error("Could not save fixture V1");
  state.updateDraft(draft, { workingView: "Synthetic V2 question review; the original publications, dates, readings and source owners remain unchanged." });
  const second = state.saveUpdate(draft);
  if (second.status !== "saved") throw new Error("Could not save fixture V2");
  const investigationId = store.getState().drafts[draft].investigationId;
  return { draft, first: first.versionId, second: second.versionId, investigationId,
    metadata: createInvestigationBackup(store.getState(), [investigationId]) };
}
export async function inspectAllFamilies(investigationId: string, captures: EconomicSourceCapture[]) {
  const store = createInvestigationStore(); store.getState().hydrate();
  const metadata = createInvestigationBackup(store.getState(), [investigationId]);
  const originals = [];
  for (const capture of captures) {
    const asset = await readEconomicSourceAsset(capture);
    if (!asset) throw new Error(`Missing original ${capture.capture_id}`);
    const bodySha256 = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new Uint8Array(asset.body))), (byte) => byte.toString(16).padStart(2, "0")).join("");
    originals.push({ capture: asset.capture, view: asset.view, bodySha256, byteLength: asset.body.byteLength });
  }
  return { records: metadata.records, originals };
}
