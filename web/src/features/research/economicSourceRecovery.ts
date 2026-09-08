import { useInvestigationStore, type InvestigationState } from "./investigationStore";
import { normalizeInvestigationBackup, sameInvestigationJson,
  type InvestigationBackup, type InvestigationRestorePreview, type InvestigationRestoreResult,
  type InvestigationSourceReceiptBinding } from "./investigationTransfer";
import { economicPortableAssets, economicPortableMetadata, economicPortableSourceCaptures,
  type EconomicPortableBackup } from "./economicSourcePortable";
import { importEconomicSourceAssets, readEconomicSourceAsset } from "./economicSourceAssets";
import { canonicalEconomicSourceJson, type EconomicSourceAsset } from "./economicSourceModels";
import { createEconomicSourceRestoreReceipt, saveEconomicSourceRestoreReceipt, readEconomicSourceRestoreReceipt,
  completeEconomicSourceRestoreReceipt, type EconomicSourceRestoreReceipt } from "./economicSourceRestoreReceipts";

export interface EconomicSourceRestorePlan {
  receipt: EconomicSourceRestoreReceipt;
  preview: InvestigationRestorePreview;
}
type ResearchStore = Pick<InvestigationState, "previewRestore" | "restoreBackup">;
const plans = new WeakMap<EconomicSourceRestorePlan, { assets: EconomicSourceAsset[]; store: ResearchStore; running: boolean }>();
const confirmed = (result: InvestigationRestoreResult) => result.status === "restored" || result.status === "incomplete";
const unresolved = (status: InvestigationRestoreResult["status"], message: string): InvestigationRestoreResult =>
  ({ status, message, recordsAdded: 0, duplicates: 0 });
function frozenData<T>(value: T): T {
  if (value && typeof value === "object") { Object.values(value).forEach(frozenData); Object.freeze(value); }
  return value;
}

function selectedMetadata(metadata: InvestigationBackup, investigationIds: string[]): InvestigationBackup {
  const ids = new Set(investigationIds);
  if (!ids.size || [...ids].some((id) => !metadata.records.some((item) => item.record.investigationId === id))) throw new Error("Choose investigations from this exact recovery file.");
  const selected = normalizeInvestigationBackup({ ...metadata, records: metadata.records.filter((item) => ids.has(item.record.investigationId)) });
  if (!selected) throw new Error("The complete recovery selection could not be preserved. Review the original file again.");
  return selected;
}
function receiptBinding(receipt: EconomicSourceRestoreReceipt): InvestigationSourceReceiptBinding {
  return { schemaVersion: 1, attemptId: receipt.id, metadataSha256: receipt.metadataSha256, assetSetSha256: receipt.assetSetSha256 };
}
function makePlan(receipt: EconomicSourceRestoreReceipt, assets: EconomicSourceAsset[], store: ResearchStore): EconomicSourceRestorePlan {
  const boundReceipt = frozenData(JSON.parse(JSON.stringify(receipt)) as EconomicSourceRestoreReceipt);
  const ids = [...new Set(boundReceipt.metadata.records.map((item) => item.record.investigationId))];
  const preview = store.previewRestore(boundReceipt.metadata, ids, receiptBinding(boundReceipt));
  const plan = Object.freeze({ receipt: boundReceipt, preview });
  plans.set(plan, { assets, store, running: false });
  return plan;
}

/** Review is read-only. The complete supplied file is verified first, then its
 * exact selected records determine which files may enter this recovery. */
export async function prepareEconomicSourceRestore(bundle: EconomicPortableBackup, investigationIds: string[],
  store: ResearchStore = useInvestigationStore.getState()): Promise<EconomicSourceRestorePlan> {
  // Copy the selection before the first crypto await as well as the complete
  // bundle. Neither a caller edit nor another selected file can retarget it.
  const ids = [...investigationIds], metadata = economicPortableMetadata(bundle);
  const assets = await economicPortableAssets(bundle);
  const selected = selectedMetadata(metadata, ids);
  const receipt = await createEconomicSourceRestoreReceipt(selected);
  const required = new Set(receipt.captureIds);
  return makePlan(receipt, assets.filter((asset) => required.has(asset.capture.capture_id)), store);
}

/** A resumed attempt always gets a fresh destination review. Its durable
 * selection stays exact; missing files need the matching original backup. */
export async function resumeEconomicSourceRestore(receiptId: string, suppliedBundle?: EconomicPortableBackup,
  store: ResearchStore = useInvestigationStore.getState()): Promise<EconomicSourceRestorePlan> {
  // Start validation synchronously so the optional supplied file is detached
  // before waiting for IndexedDB. No source API is ever used by this module.
  const supplied = suppliedBundle ? {
    metadata: economicPortableMetadata(suppliedBundle), assets: economicPortableAssets(suppliedBundle),
  } : null;
  // Attach a rejection handler immediately while the receipt read is pending.
  const suppliedResult = supplied?.assets.then((assets) => ({ assets, error: null }), (error: unknown) => ({ assets: null, error }));
  const receipt = await readEconomicSourceRestoreReceipt(receiptId);
  if (!receipt) throw new Error("This saved recovery is unavailable. Keep the original backup and review that file again.");
  const ids = [...new Set(receipt.metadata.records.map((item) => item.record.investigationId))];
  const suppliedAssets = suppliedResult ? await suppliedResult : null;
  if (suppliedAssets?.error) throw suppliedAssets.error;
  if (supplied && !sameInvestigationJson(selectedMetadata(supplied.metadata, ids), receipt.metadata)) throw new Error("The selected file does not match this saved recovery. Choose its original backup or review the file as a separate recovery.");
  const candidates = new Map(suppliedAssets?.assets?.map((asset) => [asset.capture.capture_id, asset]));
  const assets: EconomicSourceAsset[] = [], bodies = new Map<string, Uint8Array>(), views = new Map<string, EconomicSourceAsset["view"]>();
  for (const capture of economicPortableSourceCaptures(receipt.metadata)) {
    const asset = await readEconomicSourceAsset(capture) ?? candidates.get(capture.capture_id);
    if (!asset || canonicalEconomicSourceJson(asset.capture) !== canonicalEconomicSourceJson(capture)) throw new Error("Some files for this saved recovery are missing. Choose its original backup file, then review this same recovery again. Existing research and retained files remain available.");
    const body = bodies.get(capture.body_sha256) ?? asset.body, view = views.get(capture.view_sha256) ?? asset.view;
    bodies.set(capture.body_sha256, body); views.set(capture.view_sha256, view);
    assets.push({ capture, body, view });
  }
  return makePlan(receipt, assets, store);
}

/** The preview receives detached bytes. Inspecting or changing that copy cannot
 * mutate the exact files held privately for a later restore action. */
export function economicSourceRestorePreviewAssets(plan: EconomicSourceRestorePlan): readonly EconomicSourceAsset[] {
  const operation = plans.get(plan);
  if (!operation) throw new Error("Review a valid recovery before inspecting its original files.");
  const bodies = new Map<string, Uint8Array>(), views = new Map<string, EconomicSourceAsset["view"]>();
  return operation.assets.map((asset) => {
    const body = bodies.get(asset.capture.body_sha256) ?? new Uint8Array(asset.body);
    const view = views.get(asset.capture.view_sha256) ?? JSON.parse(JSON.stringify(asset.view)) as EconomicSourceAsset["view"];
    bodies.set(asset.capture.body_sha256, body); views.set(asset.capture.view_sha256, view);
    return { capture: JSON.parse(JSON.stringify(asset.capture)) as EconomicSourceAsset["capture"], body, view };
  });
}

/** Files and research use separate browser stores. A durable intent precedes
 * both writes; each side is read back before recording completion. Retrying
 * never rolls back shared originals or overwrites existing research. */
export async function restoreEconomicSourcePlan(plan: EconomicSourceRestorePlan, isCurrent: () => boolean = () => true): Promise<InvestigationRestoreResult> {
  const operation = plans.get(plan);
  if (!operation || !plan.preview.canRestore) return unresolved("invalid", "Review a valid recovery selection before restoring research and originals.");
  if (operation.running) return unresolved("unconfirmed", "This exact recovery is already running. Wait for its result before retrying.");
  const changed = () => unresolved("review", "The recovery selection changed. Review it again before continuing. Retained files and existing research were preserved.");
  operation.running = true;
  try {
    if (!isCurrent()) return changed();
    await saveEconomicSourceRestoreReceipt(plan.receipt);
    if (!isCurrent()) return changed();
    await importEconomicSourceAssets(operation.assets);
    if (!isCurrent()) return changed();
    const result = operation.store.restoreBackup(plan.preview);
    if (!confirmed(result)) return result;
    // Import already reads back its atomic asset transaction. Check again
    // after metadata recovery so its success cannot hide a missing original.
    for (const capture of economicPortableSourceCaptures(plan.receipt.metadata)) {
      if (!isCurrent()) return changed();
      const asset = await readEconomicSourceAsset(capture);
      if (!asset) return unresolved("unconfirmed", "Research was recovered, but its complete original-file set cannot be confirmed. Keep the backup and retry this exact recovery; no existing work was replaced.");
    }
    if (!isCurrent()) return changed();
    const rechecked = operation.store.restoreBackup(plan.preview);
    if (!confirmed(rechecked)) return rechecked;
    await completeEconomicSourceRestoreReceipt(plan.receipt);
    return { ...result, message: result.status === "incomplete"
      ? "The selected research records and all recorded original files were restored and read back. Parent research history is incomplete; recover its missing updates before continuing that history. Imported authorship and factual accuracy remain unverified."
      : "The selected research and all recorded original files were restored and read back in this browser. Earlier source versions and dates are preserved. Imported authorship and factual accuracy remain unverified." };
  } catch (error) {
    return unresolved("unconfirmed", `${error instanceof Error ? error.message : "This recovery could not be confirmed."} Keep the original backup. Retry this same reviewed recovery, or reopen its saved recovery record after a reload.`);
  } finally { operation.running = false; }
}
