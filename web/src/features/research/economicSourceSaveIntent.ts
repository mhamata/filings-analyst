import { normalizeEconomicSnapshot, type EconomicSnapshot } from "./economicSnapshot";
import { normalizeInvestigationDraft, normalizeInvestigationVersion, investigationSchemaVersion,
  type InvestigationDraft, type InvestigationVersion, type InvestigationContent } from "./investigationModels";
import { sameInvestigationJson } from "./investigationTransfer";
import { verifyEconomicSourceCapture } from "./economicSourceModels";

export type EconomicSourceSaveCompletionMode = "originals_checked" | "partial_originals_checked" | "readings_only";
export interface EconomicSourceSaveIntent {
  schemaVersion: 1; id: string; createdAt: string;
  kind: "economic_attachment" | "calendar_publication";
  source: EconomicSnapshot;
  target: InvestigationDraft | InvestigationVersion | null;
  baselineSha256: string;
  candidate: InvestigationDraft;
  captureIds: string[]; candidateSha256: string; assetSetSha256: string;
  status: "pending" | "complete"; completedAt: string | null;
  completionMode: EconomicSourceSaveCompletionMode | null;
}
export interface EconomicSourceSaveIntentInput {
  kind: EconomicSourceSaveIntent["kind"]; source: EconomicSnapshot;
  target: EconomicSourceSaveIntent["target"]; content: InvestigationContent;
  ticker: string; investigationId: string; baselineSignature: string;
}
export interface EconomicSourceSaveSummary extends Omit<EconomicSourceSaveIntent, "source" | "target" | "candidate"> {
  ticker: string; title: string; question: string; resultDraftId: string; targetId: string | null;
}
export const ECONOMIC_SOURCE_SAVE_INTENT_LIMIT = 12_000_000;
export const validEconomicSourceSaveId = (value: unknown): value is string => typeof value === "string"
  && /^source-save-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.exec(value)?.[0] === value;
export const validSourceSaveHash = (value: unknown): value is string => typeof value === "string" && value.length === 64 && /^[a-f0-9]+$/.test(value);
export const validSourceSaveClock = (value: unknown): value is string => typeof value === "string" && Number.isFinite(Date.parse(value)) && new Date(value).toISOString() === value;
const encoder = new TextEncoder();
export function sourceSavePlainJson(value: unknown, depth = 0): boolean {
  if (depth > 48) return false;
  if (value === null || typeof value === "string" || typeof value === "boolean") return true;
  if (typeof value === "number") return Number.isFinite(value);
  if (!value || typeof value !== "object") return false;
  const fields = Object.getOwnPropertyDescriptors(value), keys = Reflect.ownKeys(value);
  if (Array.isArray(value)) return value.length <= 10_000 && keys.length === value.length + 1
    && Array.from({ length: value.length }, (_, index) => fields[String(index)])
      .every((field) => field?.enumerable && "value" in field && sourceSavePlainJson(field.value, depth + 1));
  return [Object.prototype, null].includes(Object.getPrototypeOf(value)) && keys.every((key) => typeof key === "string"
    && fields[key].enumerable && "value" in fields[key] && sourceSavePlainJson(fields[key].value, depth + 1));
}
export function sourceSaveFields(value: unknown, names: string[]): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value) && Reflect.ownKeys(value).length === names.length
    && names.every((name) => { const field = Object.getOwnPropertyDescriptor(value, name); return field?.enumerable && "value" in field; });
}
export async function economicSourceSaveDigest(value: string): Promise<string> {
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", encoder.encode(value))), (byte) => byte.toString(16).padStart(2, "0")).join("");
}
function record(value: unknown): InvestigationDraft | InvestigationVersion | null {
  if (!value || typeof value !== "object") return null;
  const parsed = "baseVersionIds" in value ? normalizeInvestigationDraft(value) : normalizeInvestigationVersion(value);
  return parsed && sameInvestigationJson(parsed, value) ? parsed : null;
}
/** A save proposal adds exactly one new source meaning. It cannot replace an
 * earlier attachment, publication, preparation, question or source identity. */
function validAddition(intent: EconomicSourceSaveIntent): boolean {
  const content = intent.candidate.content, before = intent.target?.content;
  if (intent.kind === "economic_attachment") {
    const last = content.attachments.at(-1);
    if (!last || last.snapshot.kind !== "economic" || !sameInvestigationJson(last.snapshot.economic, intent.source)) return false;
    if (before) return content.attachments.length === before.attachments.length + 1
      && !before.attachments.some((entry) => entry.id === last.id)
      && sameInvestigationJson({ ...content, attachments: content.attachments.slice(0, -1) }, before);
    return content.attachments.length === 1 && !content.calendarPreparations?.length;
  }
  if (!before || !content.calendarPreparations || !before.calendarPreparations
    || content.calendarPreparations.length !== before.calendarPreparations.length) return false;
  let added = 0;
  const restored = content.calendarPreparations.map((preparation, index) => {
    const old = before.calendarPreparations![index];
    if (sameInvestigationJson(preparation, old)) return preparation;
    const last = preparation.publications.at(-1);
    if (last?.snapshot.kind !== "economic" || !sameInvestigationJson(last.snapshot.economic, intent.source)
      || preparation.publications.length !== old.publications.length + 1 || old.publications.some((entry) => entry.id === last.id)) return null;
    added++; return { ...preparation, publications: preparation.publications.slice(0, -1) };
  });
  return added === 1 && sameInvestigationJson({ ...content, calendarPreparations: restored }, before);
}
export function normalizeEconomicSourceSaveIntent(value: unknown): EconomicSourceSaveIntent | null {
  try {
    if (!sourceSavePlainJson(value) || !sourceSaveFields(value, ["schemaVersion", "id", "createdAt", "kind", "source", "target", "baselineSha256", "candidate", "captureIds", "candidateSha256", "assetSetSha256", "status", "completedAt", "completionMode"])
      || value.schemaVersion !== 1 || !validEconomicSourceSaveId(value.id) || !validSourceSaveClock(value.createdAt)
      || value.kind !== "economic_attachment" && value.kind !== "calendar_publication"
      || !validSourceSaveHash(value.baselineSha256) || !validSourceSaveHash(value.candidateSha256) || !validSourceSaveHash(value.assetSetSha256)) return null;
    const source = normalizeEconomicSnapshot(value.source), candidate = normalizeInvestigationDraft(value.candidate), target = value.target === null ? null : record(value.target);
    if (!source || !sameInvestigationJson(source, value.source) || !candidate || !sameInvestigationJson(candidate, value.candidate)
      || value.target !== null && !target || candidate.id !== `draft-${value.id}` || candidate.updatedAt !== value.createdAt
      || target && (target.id === candidate.id || target.investigationId !== candidate.investigationId || target.ticker !== candidate.ticker)
      || !sameInvestigationJson(candidate.baseVersionIds, target ? "baseVersionIds" in target ? target.baseVersionIds : [target.id] : [])) return null;
    const captures = source.release.original_sources?.captures ?? [], ids = [...new Set(captures.map((capture) => capture.capture_id))].sort();
    if (!Array.isArray(value.captureIds) || !sameInvestigationJson(ids, value.captureIds)
      || value.status !== "pending" && value.status !== "complete") return null;
    const mode = value.completionMode;
    if (value.status === "pending" ? value.completedAt !== null || mode !== null
      : !validSourceSaveClock(value.completedAt) || value.completedAt < value.createdAt
        || !["originals_checked", "partial_originals_checked", "readings_only"].includes(String(mode))
        || mode === "originals_checked" && source.release.original_sources?.status !== "retained"
        || mode === "partial_originals_checked" && (!captures.length || source.release.original_sources?.status === "retained")) return null;
    const intent = { ...value, source, candidate, target } as unknown as EconomicSourceSaveIntent;
    if (!validAddition(intent)) return null;
    const raw = JSON.stringify(intent);
    return encoder.encode(raw).byteLength <= ECONOMIC_SOURCE_SAVE_INTENT_LIMIT ? JSON.parse(raw) as EconomicSourceSaveIntent : null;
  } catch { return null; }
}
export async function verifyEconomicSourceSaveIntent(value: unknown): Promise<EconomicSourceSaveIntent> {
  const intent = normalizeEconomicSourceSaveIntent(value);
  if (!intent) throw new Error("The complete source-save intent is invalid or exceeds its recovery limits.");
  for (const capture of intent.source.release.original_sources?.captures ?? []) await verifyEconomicSourceCapture(capture);
  if (await economicSourceSaveDigest(JSON.stringify(intent.candidate)) !== intent.candidateSha256
    || await economicSourceSaveDigest(JSON.stringify(intent.captureIds)) !== intent.assetSetSha256) throw new Error("The saved source proposal or source-set identity changed.");
  return intent;
}
export async function createEconomicSourceSaveIntent(value: EconomicSourceSaveIntentInput): Promise<EconomicSourceSaveIntent> {
  if (!sourceSavePlainJson(value) || !sourceSaveFields(value, ["kind", "source", "target", "content", "ticker", "investigationId", "baselineSignature"])
    || typeof value.baselineSignature !== "string" || value.baselineSignature.length > 25_000_000) throw new Error("The source-save proposal contains unsupported fields.");
  const input = JSON.parse(JSON.stringify(value)) as EconomicSourceSaveIntentInput;
  const id = `source-save-${crypto.randomUUID()}`, createdAt = new Date().toISOString();
  const candidate: InvestigationDraft = { schemaVersion: investigationSchemaVersion(input.content), id: `draft-${id}`, investigationId: input.investigationId,
    ticker: input.ticker, updatedAt: createdAt, baseVersionIds: input.target ? "baseVersionIds" in input.target ? [...input.target.baseVersionIds] : [input.target.id] : [], content: input.content };
  const captureIds = [...new Set((input.source.release.original_sources?.captures ?? []).map((capture) => capture.capture_id))].sort();
  return verifyEconomicSourceSaveIntent({ schemaVersion: 1, id, createdAt, kind: input.kind, source: input.source, target: input.target,
    baselineSha256: await economicSourceSaveDigest(input.baselineSignature), candidate, captureIds,
    candidateSha256: await economicSourceSaveDigest(JSON.stringify(candidate)), assetSetSha256: await economicSourceSaveDigest(JSON.stringify(captureIds)),
    status: "pending", completedAt: null, completionMode: null });
}
