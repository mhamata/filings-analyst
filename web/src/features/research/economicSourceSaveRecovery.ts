import { useInvestigationStore, type InvestigationState, type InvestigationSourceSavePreview, type InvestigationSourceSaveResult } from "./investigationStore";
import { readEconomicSourceSaveIntent, completeEconomicSourceSaveIntent } from "./economicSourceSaveJournal";
import { verifyEconomicSourceSaveIntent, economicSourceSaveDigest, type EconomicSourceSaveIntent } from "./economicSourceSaveIntent";
import { readEconomicSourceAsset, saveEconomicSourceAssets } from "./economicSourceAssets";
import { sameInvestigationJson } from "./investigationTransfer";

export interface EconomicSourceSaveReview {
  intent: EconomicSourceSaveIntent; canCommit: boolean; alreadySaved: boolean;
  destinationChanged: boolean; message: string;
  currentTarget: InvestigationSourceSavePreview["currentTarget"];
  missingCaptureIds: string[]; unreadableCaptureIds: string[]; sourceCompleteness: "complete" | "partial" | "legacy";
}
export type EconomicSourceSaveResult = InvestigationSourceSaveResult;
export interface EconomicSourceSaveCommitOptions { mode: "with_originals" | "readings_only"; allowArchive: boolean; isCurrent?: () => boolean }
const reviews = new WeakMap<EconomicSourceSaveReview, { store: InvestigationState; preview: InvestigationSourceSavePreview }>();
function freeze<T>(value: T): T {
  if (value && typeof value === "object" && !Object.isFrozen(value)) { Object.values(value).forEach(freeze); Object.freeze(value); }
  return value;
}
const stopped = (): EconomicSourceSaveResult => ({ status: "review", message: "The source or destination changed, or this view closed. The exact attempt and any copied files are retained. Review the saved attempt before continuing." });
const identity = (intent: EconomicSourceSaveIntent) => ({ ...intent, status: "pending", completedAt: null, completionMode: null });
export async function reviewEconomicSourceSave(id: string, store = useInvestigationStore.getState()): Promise<EconomicSourceSaveReview> {
  // The journal read comes first. An unjournaled proposal cannot initiate even
  // a local binary read through this recovery API.
  const retained = await readEconomicSourceSaveIntent(id);
  if (!retained) throw new Error("This durable source-save attempt was not found. No source files or research were changed.");
  const intent = await verifyEconomicSourceSaveIntent(retained);
  const signature = store.sourceSaveSignature(intent.candidate.investigationId);
  const preview = store.previewSourceSave(intent.candidate, intent.target);
  const destinationChanged = !preview.alreadySaved && await economicSourceSaveDigest(signature) !== intent.baselineSha256;
  const sources = intent.source.release.original_sources;
  const missingCaptureIds: string[] = [], unreadableCaptureIds: string[] = [];
  for (const capture of sources?.captures ?? []) {
    try { if (!await readEconomicSourceAsset(capture)) missingCaptureIds.push(capture.capture_id); }
    catch {
      // An unreadable binary does not invalidate the independently verified
      // journal proposal. Keep its identity separate from missing files: it
      // must not become permission to overwrite corrupt storage or refetch.
      unreadableCaptureIds.push(capture.capture_id);
    }
  }
  const sourceCompleteness = !sources ? "legacy" : sources.status === "retained" ? "complete" : "partial";
  const review: EconomicSourceSaveReview = freeze({ intent, canCommit: preview.canCommit, alreadySaved: preview.alreadySaved, destinationChanged,
    message: !preview.canCommit ? preview.message : destinationChanged
      ? "The starting record or investigation history changed since this attempt began. Review the original proposal and current destination. Saving creates the retained separate draft; it does not overwrite the newer work."
      : preview.message, currentTarget: preview.currentTarget, missingCaptureIds: missingCaptureIds.sort(), unreadableCaptureIds: unreadableCaptureIds.sort(), sourceCompleteness });
  reviews.set(review, { store, preview }); return review;
}
export async function commitEconomicSourceSave(review: EconomicSourceSaveReview, options: EconomicSourceSaveCommitOptions): Promise<EconomicSourceSaveResult> {
  const capability = reviews.get(review);
  const fields: Record<string, PropertyDescriptor> = options && typeof options === "object" ? Object.getOwnPropertyDescriptors(options) : {};
  const mode = fields.mode?.value, allowArchive = fields.allowArchive?.value, isCurrent = fields.isCurrent?.value;
  if (!capability || !review.canCommit || Reflect.ownKeys(options ?? {}).some((key) => typeof key !== "string" || !["mode", "allowArchive", "isCurrent"].includes(key) || !("value" in fields[key]))
    || !["with_originals", "readings_only"].includes(mode) || typeof allowArchive !== "boolean" || isCurrent !== undefined && typeof isCurrent !== "function") return { status: "invalid", message: "Review a valid saved source attempt before continuing." };
  // Execution options are captured before the first await; changing a caller's
  // object cannot convert a readings-only action into an originals claim.
  const current = () => !isCurrent || isCurrent();
  if (!current()) return stopped();
  let savedDraft: EconomicSourceSaveResult["draft"];
  try {
    const retained = await readEconomicSourceSaveIntent(review.intent.id);
    if (!retained || !sameInvestigationJson(identity(await verifyEconomicSourceSaveIntent(retained)), identity(review.intent))) return { status: "invalid", message: "The durable attempt changed or is missing. Review it again before saving research." };
    if (!current()) return stopped();
    const captures = review.intent.source.release.original_sources?.captures ?? [];
    if (mode === "with_originals") {
      const missing = [];
      for (const capture of captures) if (!await readEconomicSourceAsset(capture)) missing.push(capture);
      if (missing.length && !allowArchive) return { status: "review", message: "Some exact originals are missing locally. Explicitly retrieve the recorded archive files, or choose readings only." };
      if (missing.length) { if (!current()) return stopped(); await saveEconomicSourceAssets(captures); }
      // Completed receipts and successful copy acknowledgements never replace
      // a current full read of every declared available source asset.
      for (const capture of captures) if (!await readEconomicSourceAsset(capture)) throw new Error("A required available original could not be read back.");
    }
    if (!current()) return stopped();
    const result = capability.store.commitSourceSave(capability.preview);
    if (result.status !== "saved") return result;
    savedDraft = result.draft;
    if (mode === "with_originals") for (const capture of captures) if (!await readEconomicSourceAsset(capture)) throw new Error("An original disappeared after the draft save. The draft remains retained; original-file completion is unconfirmed.");
    // The authorized metadata write itself changes the picker destination
    // fingerprint. Finish its readback/acknowledgement even if that successful
    // write rerenders or closes the picker; no further research is written.
    const confirmed = capability.store.confirmSourceSave(capability.preview);
    if (confirmed.status !== "saved") return { ...confirmed, draft: savedDraft };
    const completionMode = mode === "readings_only" || !captures.length ? "readings_only"
      : review.sourceCompleteness === "complete" ? "originals_checked" : "partial_originals_checked";
    try { await completeEconomicSourceSaveIntent(review.intent, completionMode); }
    catch (error) { return { status: "unconfirmed", draft: result.draft, message: `The exact draft is saved, but its recovery acknowledgement was not confirmed. Retry this same attempt. ${error instanceof Error ? error.message : ""}` }; }
    return { ...result, message: result.message + (completionMode === "originals_checked" ? " All declared originals were checked in this browser."
      : completionMode === "partial_originals_checked" ? " Available originals were checked, but the required source set is incomplete."
        : " Readings are retained; this action does not confirm original files in this browser.") };
  } catch (error) { return { status: "unconfirmed", ...(savedDraft ? { draft: savedDraft } : {}), message: `The save could not be confirmed. Its durable proposal remains available for the same retry. ${error instanceof Error ? error.message : ""}` }; }
}
/** An explicit fallback remains useful when the journal itself is unavailable.
 * It performs no source I/O and grants only a freshly checked append-only save. */
export async function keepEconomicSourceSaveReadings(value: EconomicSourceSaveIntent, store = useInvestigationStore.getState(), isCurrent?: () => boolean): Promise<EconomicSourceSaveResult> {
  const intent = await verifyEconomicSourceSaveIntent(value);
  if (isCurrent && !isCurrent()) return stopped();
  const signature = store.sourceSaveSignature(intent.candidate.investigationId), preview = store.previewSourceSave(intent.candidate, intent.target);
  if (!preview.alreadySaved && await economicSourceSaveDigest(signature) !== intent.baselineSha256) return stopped();
  if (isCurrent && !isCurrent()) return stopped();
  const result = store.commitSourceSave(preview);
  return { ...result, message: result.message + " No durable source-save recovery attempt was confirmed. Original files were not checked; keep a backup of the useful retained readings." };
}
