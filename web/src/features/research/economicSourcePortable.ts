import {
  normalizeInvestigationBackup, parseInvestigationJson, INVESTIGATION_BACKUP_LIMIT,
  type InvestigationBackup,
} from "./investigationTransfer";
import { economicSnapshotsInContent, ECONOMIC_RESEARCH_ONLY_WARNING } from "./economicSourceReferences";
import {
  canonicalEconomicSourceJson, normalizeEconomicSourceCapture, normalizeEconomicSourceView, verifyEconomicSourceCapture,
  MAX_ECONOMIC_SOURCE_BODY_BYTES, type EconomicSourceAsset, type EconomicSourceCapture, type EconomicSourceView,
} from "./economicSourceModels";
import { readEconomicSourceAsset, saveEconomicSourceAssets } from "./economicSourceAssets";

export interface EconomicPortableBody { sha256: string; byteLength: number; base64: string }
export interface EconomicPortableView { sha256: string; view: EconomicSourceView }
export interface EconomicPortableBackup extends Omit<InvestigationBackup, "schemaVersion"> {
  schemaVersion: 2;
  originals: { schemaVersion: 1; captures: EconomicSourceCapture[]; bodies: EconomicPortableBody[]; views: EconomicPortableView[] };
}
const MAX_CAPTURES = 5000;
const MAX_INPUT_ASSETS = 10_000;
const encoder = new TextEncoder();
const oldSourceWarning = "Some older economic snapshots have no original-file references. Their exact saved readings and excerpts are included, but this file cannot reconstruct originals that were never recorded.";
const object = (value: unknown): value is Record<string, unknown> => !!value && typeof value === "object" && !Array.isArray(value);
const hash = (value: unknown): value is string => typeof value === "string" && /^[0-9a-f]{64}$/.exec(value)?.[0] === value;
const size = (value: unknown) => encoder.encode(JSON.stringify(value)).byteLength;
const keys = (value: Record<string, unknown>, fields: string[]) => Object.keys(value).length === fields.length && Object.keys(value).every((key) => fields.includes(key));
const failure = (message: string): never => { throw new Error(message); };
function freeze<T>(value: T): T {
  if (value && typeof value === "object" && !Object.isFrozen(value)) { Object.values(value).forEach(freeze); Object.freeze(value); }
  return value;
}
function plainPortableJson(value: unknown, depth = 0): boolean {
  if (depth > 48) return false;
  if (value === null || typeof value === "string" || typeof value === "boolean") return true;
  if (typeof value === "number") return Number.isFinite(value);
  if (Array.isArray(value)) {
    if (value.length > MAX_INPUT_ASSETS || Reflect.ownKeys(value).length !== value.length + 1) return false;
    const fields = Object.getOwnPropertyDescriptors(value);
    return Array.from({ length: value.length }, (_, index) => fields[String(index)])
      .every((field) => field?.enumerable && "value" in field && plainPortableJson(field.value, depth + 1));
  }
  if (!object(value) || ![Object.prototype, null].includes(Object.getPrototypeOf(value))) return false;
  const fields = Object.getOwnPropertyDescriptors(value), names = Reflect.ownKeys(value);
  return names.length <= 256 && names.every((name) => typeof name === "string" && fields[name].enumerable
    && "value" in fields[name] && plainPortableJson(fields[name].value, depth + 1));
}
export async function economicPortableDigest(bytes: Uint8Array): Promise<string> {
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new Uint8Array(bytes))), (byte) => byte.toString(16).padStart(2, "0")).join("");
}
function encodeBody(bytes: Uint8Array): string {
  const chunks: string[] = [];
  for (let index = 0; index < bytes.length; index += 32768) chunks.push(String.fromCharCode(...bytes.subarray(index, index + 32768)));
  return btoa(chunks.join(""));
}
function decodeBody(value: EconomicPortableBody): Uint8Array {
  if (!Number.isSafeInteger(value.byteLength) || value.byteLength < 1 || value.byteLength > MAX_ECONOMIC_SOURCE_BODY_BYTES
    || typeof value.base64 !== "string" || value.base64.length !== 4 * Math.ceil(value.byteLength / 3)
    || !/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(value.base64)) return failure("An original body has invalid size or base64 encoding.");
  const binary = atob(value.base64);
  if (binary.length !== value.byteLength || btoa(binary) !== value.base64) return failure("An original body has noncanonical base64 or changed length.");
  return Uint8Array.from(binary, (character) => character.charCodeAt(0));
}
function metadataCopy(value: InvestigationBackup): InvestigationBackup {
  return normalizeInvestigationBackup(value) ?? failure("The complete research selection is invalid or exceeds its recovery limits.");
}

/** The source closure comes only from the selected immutable records, including
 * every calendar publication and separately sourced comparison. */
function sourceClosure(metadata: InvestigationBackup): { captures: EconomicSourceCapture[]; olderSnapshots: boolean } {
  const byId = new Map<string, EconomicSourceCapture>(); let olderSnapshots = false;
  for (const { record } of metadata.records) for (const snapshot of economicSnapshotsInContent(record.content)) {
    const originals = snapshot.release.original_sources;
    if (!originals) { olderSnapshots = true; continue; }
    if (originals.status !== "retained") return failure("The selection has missing required original sources. Choose a research-only backup or a smaller complete selection; no files were dropped.");
    for (const capture of originals.captures) {
      const previous = byId.get(capture.capture_id);
      if (previous && canonicalEconomicSourceJson(previous) !== canonicalEconomicSourceJson(capture)) return failure("One source identity has conflicting manifests in the selected research.");
      byId.set(capture.capture_id, capture);
      if (byId.size > MAX_CAPTURES) return failure("The selection exceeds the 5,000-original recovery limit. Choose fewer investigations.");
    }
  }
  return { captures: [...byId.values()].sort((a, b) => a.capture_id.localeCompare(b.capture_id)), olderSnapshots };
}
export function economicPortableSourceCaptures(metadata: InvestigationBackup): EconomicSourceCapture[] {
  return sourceClosure(metadataCopy(metadata)).captures;
}
function boundedBundle(value: EconomicPortableBackup): EconomicPortableBackup {
  if (size(value) > INVESTIGATION_BACKUP_LIMIT) return failure("The backup with original files exceeds the 25 MB encoded recovery limit. Select fewer investigations or explicitly prepare a research-only backup.");
  return value;
}

/** A metadata-only projection is the sole input to the existing restore store.
 * Binary tables can never enter its localStorage restore batch. */
export function economicPortableMetadata(bundle: EconomicPortableBackup): InvestigationBackup {
  // Projection is deliberately explicit, but must not silently discard an
  // unknown field or evaluate a supplied getter at this public boundary.
  if (!plainPortableJson(bundle) || !keys(bundle as unknown as Record<string, unknown>, ["format", "schemaVersion", "id", "createdAt", "scope", "records", "warnings", "originals"])
    || bundle.schemaVersion !== 2 || !object(bundle.originals) || !keys(bundle.originals, ["schemaVersion", "captures", "bodies", "views"])
    || bundle.originals.schemaVersion !== 1 || ![bundle.originals.captures, bundle.originals.bodies, bundle.originals.views].every(Array.isArray)) return failure("The supplied portable backup has unsupported fields. Verify the complete file before recovering research.");
  return metadataCopy({ format: bundle.format, schemaVersion: 1, id: bundle.id, createdAt: bundle.createdAt,
    scope: bundle.scope, records: bundle.records, warnings: bundle.warnings });
}

async function verifyBundle(bundle: EconomicPortableBackup): Promise<EconomicSourceAsset[]> {
  boundedBundle(bundle);
  const metadata = economicPortableMetadata(bundle), expected = sourceClosure(metadata).captures;
  if (bundle.originals.captures.length > MAX_CAPTURES || bundle.originals.bodies.length > MAX_CAPTURES || bundle.originals.views.length > MAX_CAPTURES) return failure("The portable original-source tables exceed their supported count.");
  const captures = new Map<string, EconomicSourceCapture>(), bodies = new Map<string, Uint8Array>(), views = new Map<string, EconomicSourceView>();
  for (const value of bundle.originals.captures) {
    const capture = await verifyEconomicSourceCapture(value);
    if (captures.has(capture.capture_id)) return failure("The portable file repeats a capture identity.");
    captures.set(capture.capture_id, capture);
  }
  if (captures.size !== expected.length || expected.some((capture) => !captures.has(capture.capture_id)
    || canonicalEconomicSourceJson(captures.get(capture.capture_id)) !== canonicalEconomicSourceJson(capture))) return failure("The portable originals do not match the exact selected research source set.");
  for (const value of bundle.originals.bodies) {
    if (!object(value) || !keys(value, ["sha256", "byteLength", "base64"]) || !hash(value.sha256) || bodies.has(value.sha256)) return failure("The portable file has invalid or repeated original bodies.");
    const body = decodeBody(value);
    if (await economicPortableDigest(body) !== value.sha256) return failure("An original body's integrity could not be confirmed.");
    bodies.set(value.sha256, body);
  }
  for (const value of bundle.originals.views) {
    if (!object(value) || !keys(value, ["sha256", "view"]) || !hash(value.sha256) || views.has(value.sha256)) return failure("The portable file has invalid or repeated text views.");
    const view = normalizeEconomicSourceView(value.view);
    if (!view || await economicPortableDigest(encoder.encode(canonicalEconomicSourceJson(view))) !== value.sha256) return failure("An extracted source view's integrity could not be confirmed.");
    views.set(value.sha256, view);
  }
  const usedBodies = new Set<string>(), usedViews = new Set<string>();
  const assets: EconomicSourceAsset[] = [];
  for (const capture of captures.values()) {
    const body = bodies.get(capture.body_sha256), view = views.get(capture.view_sha256);
    if (!body || !view || body.byteLength !== capture.byte_length || (capture.media_type === "pdf") !== (view.kind === "pdf_pages")
      || capture.media_type === "pdf" && ![37, 80, 68, 70, 45].every((byte, index) => body[index] === byte)) return failure("An original file or view is missing or does not match its capture.");
    usedBodies.add(capture.body_sha256); usedViews.add(capture.view_sha256);
    assets.push({ capture, body, view });
  }
  if (usedBodies.size !== bodies.size || usedViews.size !== views.size) return failure("The portable file contains originals outside the selected research source set.");
  return assets;
}

/** Parsing validates the complete file before any preview, source retrieval or
 * storage write. Duplicate decoded keys are never silently selected. */
export async function parseEconomicPortableBackup(text: string): Promise<EconomicPortableBackup> {
  if (typeof text !== "string" || text.length > INVESTIGATION_BACKUP_LIMIT || encoder.encode(text).length > INVESTIGATION_BACKUP_LIMIT) return failure("This file exceeds the 25 MB recovery limit.");
  const value = parseInvestigationJson(text);
  if (!object(value) || !keys(value, ["format", "schemaVersion", "id", "createdAt", "scope", "records", "warnings", "originals"])
    || value.schemaVersion !== 2 || !object(value.originals) || !keys(value.originals, ["schemaVersion", "captures", "bodies", "views"])
    || value.originals.schemaVersion !== 1 || ![value.originals.captures, value.originals.bodies, value.originals.views].every(Array.isArray)) return failure("This is not a supported complete original-source backup.");
  const bundle = value as unknown as EconomicPortableBackup;
  await verifyBundle(bundle);
  return freeze(bundle);
}
export async function economicPortableAssets(bundle: EconomicPortableBackup): Promise<EconomicSourceAsset[]> {
  // Round-trip through the strict parser freezes a detached selection before
  // any crypto await and rejects accessors or extra fields in supplied data.
  if (!plainPortableJson(bundle)) return failure("The supplied portable backup contains unsupported data.");
  const checked = await parseEconomicPortableBackup(JSON.stringify(bundle));
  return verifyBundle(checked);
}

/** Build from supplied files without network access. All deduplication layers
 * preserve distinct capture ownership and reject unselected or conflicting data. */
export async function assembleEconomicPortableBackup(metadata: InvestigationBackup, input: EconomicSourceAsset[]): Promise<EconomicPortableBackup> {
  const selected = metadataCopy(metadata), closure = sourceClosure(selected);
  const expected = new Map(closure.captures.map((capture) => [capture.capture_id, capture]));
  const detachedBodies = new Map<string, Uint8Array>(), detachedViews = new Map<string, EconomicSourceView>();
  if (!Array.isArray(input) || input.length > MAX_INPUT_ASSETS || Reflect.ownKeys(input).length !== input.length + 1) return failure("The supplied original-source set is invalid or too large.");
  const assets = new Map<string, EconomicSourceAsset>();
  for (let index = 0; index < input.length; index++) {
    const entry = Object.getOwnPropertyDescriptor(input, String(index));
    if (!entry?.enumerable || !("value" in entry) || !object(entry.value)) return failure("The supplied original-source set has unsupported fields.");
    const value = entry.value as unknown as EconomicSourceAsset;
    const fields = Object.getOwnPropertyDescriptors(value);
    if (Reflect.ownKeys(value).length !== 3 || !["capture", "view", "body"].every((key) => fields[key]?.enumerable && "value" in fields[key])
      || !(fields.body.value instanceof Uint8Array)) return failure("A supplied original asset has unsupported fields.");
    // The pure data normalizers inspect descriptors before reading values.
    const suppliedCapture = normalizeEconomicSourceCapture(fields.capture.value);
    const capture = suppliedCapture && expected.get(suppliedCapture.capture_id);
    const view = normalizeEconomicSourceView(fields.view.value);
    if (!capture || canonicalEconomicSourceJson(capture) !== canonicalEconomicSourceJson(suppliedCapture)
      || !view || fields.body.value.byteLength !== capture.byte_length) return failure("A supplied file is outside the selected research or has invalid content.");
    // Detach each unique payload once. Thousands of capture observations may
    // legitimately share one large file; their metadata must not multiply RAM.
    const suppliedBody = fields.body.value as Uint8Array;
    let body = detachedBodies.get(capture.body_sha256);
    if (body && (body.byteLength !== suppliedBody.byteLength || !body.every((byte, offset) => byte === suppliedBody[offset]))) return failure("Shared original body identities have conflicting supplied bytes.");
    if (!body) { body = new Uint8Array(suppliedBody); detachedBodies.set(capture.body_sha256, body); }
    const detachedView = detachedViews.get(capture.view_sha256);
    if (detachedView && canonicalEconomicSourceJson(detachedView) !== canonicalEconomicSourceJson(view)) return failure("Shared text-view identities have conflicting supplied content.");
    if (!detachedView) detachedViews.set(capture.view_sha256, view);
    const previous = assets.get(capture.capture_id);
    if (previous && (canonicalEconomicSourceJson(previous.view) !== canonicalEconomicSourceJson(view)
      || previous.body.byteLength !== body.byteLength || !body.every((byte, offset) => byte === previous.body[offset]))) return failure("The same source capture has conflicting supplied files.");
    assets.set(capture.capture_id, { capture, view: detachedView ?? view, body });
  }
  const bodies = new Map<string, EconomicPortableBody>(), views = new Map<string, EconomicPortableView>();
  for (const asset of assets.values()) {
    // Conflicting shared payloads were rejected while detaching above. Encode
    // each unique file once even when thousands of observations refer to it.
    if (!bodies.has(asset.capture.body_sha256)) bodies.set(asset.capture.body_sha256,
      { sha256: asset.capture.body_sha256, byteLength: asset.body.byteLength, base64: encodeBody(asset.body) });
    if (!views.has(asset.capture.view_sha256)) views.set(asset.capture.view_sha256, { sha256: asset.capture.view_sha256, view: asset.view });
  }
  const warnings = selected.warnings.filter((warning) => warning !== ECONOMIC_RESEARCH_ONLY_WARNING);
  if (closure.olderSnapshots && !warnings.includes(oldSourceWarning)) warnings.push(oldSourceWarning);
  const bundle: EconomicPortableBackup = { ...selected, schemaVersion: 2, warnings, originals: { schemaVersion: 1,
    captures: closure.captures, bodies: [...bodies.values()].sort((a, b) => a.sha256.localeCompare(b.sha256)),
    views: [...views.values()].sort((a, b) => a.sha256.localeCompare(b.sha256)) } };
  // This complete parser path checks every digest and relationship once all
  // caller-owned values have been copied, before returning a usable backup.
  return parseEconomicPortableBackup(JSON.stringify(boundedBundle(bundle)));
}

export async function prepareEconomicPortableBackup(metadata: InvestigationBackup): Promise<EconomicPortableBackup> {
  const selected = metadataCopy(metadata), captures = sourceClosure(selected).captures;
  for (const capture of captures) await verifyEconomicSourceCapture(capture);
  // Known metadata and original lengths give a lower bound before downloading.
  // Actual view text and all JSON overhead are checked again in the complete file.
  const uniqueBodies = new Map(captures.map((capture) => [capture.body_sha256, capture.byte_length]));
  if (size(selected) + [...uniqueBodies.values()].reduce((sum, length) => sum + 4 * Math.ceil(length / 3), 0) > INVESTIGATION_BACKUP_LIMIT) return failure("The selected originals cannot fit the 25 MB encoded backup. Select fewer investigations or explicitly prepare a research-only backup.");
  const assets: EconomicSourceAsset[] = [], missing: EconomicSourceCapture[] = [];
  const localBodies = new Map<string, Uint8Array>(), localViews = new Map<string, EconomicSourceView>();
  const collect = (asset: EconomicSourceAsset) => {
    const body = localBodies.get(asset.capture.body_sha256) ?? asset.body, view = localViews.get(asset.capture.view_sha256) ?? asset.view;
    localBodies.set(asset.capture.body_sha256, body); localViews.set(asset.capture.view_sha256, view);
    assets.push({ capture: asset.capture, body, view });
  };
  for (const capture of captures) {
    const asset = await readEconomicSourceAsset(capture);
    if (asset) collect(asset); else missing.push(capture);
  }
  // API copy operations stay bounded; no partial set is ever returned as a
  // complete portable backup, and verified cached files are never deleted.
  for (let offset = 0; offset < missing.length; offset += 128) {
    const group = missing.slice(offset, offset + 128);
    await saveEconomicSourceAssets(group);
    for (const capture of group) {
      const asset = await readEconomicSourceAsset(capture);
      if (!asset) return failure("An exact original file could not be confirmed. Retry the same backup or explicitly choose research-only recovery.");
      collect(asset);
    }
  }
  return assembleEconomicPortableBackup(selected, assets);
}
