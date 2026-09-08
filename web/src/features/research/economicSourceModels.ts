import type { EconomicRelease, ReleaseFamily } from "../economic-releases/models";

export const MAX_ECONOMIC_SOURCE_BODY_BYTES = 2_000_000;
export const MAX_ECONOMIC_SOURCE_VIEW_BYTES = 4_000_000;
export const MAX_ECONOMIC_SOURCE_MANIFEST_BYTES = 64_000;
export interface EconomicSourceRequirement {
  source_url: string; role: "primary" | "comparison"; bindings: string[];
}
export interface EconomicSourceCapture extends EconomicSourceRequirement {
  schema_version: 1; capture_id: string; family: ReleaseFamily; release_id: string;
  body_sha256: string; byte_length: number; source_content_type: string | null;
  media_type: "pdf" | "html" | "feed"; retrieved_at: string; source_updated_at: string | null;
  parser_id: string; parsed_source_sha256: string | null; view_sha256: string;
}
export interface EconomicSourceView { kind: "pdf_pages" | "text"; pages: string[] }
export interface EconomicSourceAsset { capture: EconomicSourceCapture; view: EconomicSourceView; body: Uint8Array }
export interface EconomicSourcePreservation {
  status: "retained" | "partial" | "unavailable"; required: EconomicSourceRequirement[];
  captures: EconomicSourceCapture[]; reason: string | null;
}

const families = ["gdp", "personal_income", "cpi", "ppi", "jobless_claims", "employment", "retail_sales", "fomc", "housing_starts", "durable_goods", "michigan_sentiment"];
const comparisonFields = ["prior_period", "prior_estimate", "prior_period_unrevised", "prior_year"] as const;
const captureKeys = ["schema_version", "capture_id", "family", "release_id", "role", "bindings", "source_url", "body_sha256", "byte_length", "source_content_type", "media_type", "retrieved_at", "source_updated_at", "parser_id", "parsed_source_sha256", "view_sha256"];
const encoder = new TextEncoder();
const matches = (value: unknown, pattern: RegExp): value is string => typeof value === "string" && value.match(pattern)?.[0] === value;
const hash = (value: unknown): value is string => matches(value, /^[0-9a-f]{64}$/);
const identifier = (value: unknown): value is string => matches(value, /^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$/);
const unicode = (value: string) => !/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/u.test(value);
const characters = (value: string) => Array.from(value).length;
const object = (value: unknown): value is Record<string, unknown> => !!value && typeof value === "object" && !Array.isArray(value);

/** Check descriptors before reading values: source identity must not evaluate
 * getters, drop hidden properties, repair Unicode or serialize a cyclic graph. */
function plainJson(value: unknown, depth = 0): boolean {
  if (depth > 24) return false;
  if (value === null || typeof value === "boolean") return true;
  if (typeof value === "string") return unicode(value);
  if (typeof value === "number") return Number.isFinite(value);
  if (Array.isArray(value)) {
    if (value.length > 4096 || Reflect.ownKeys(value).length !== value.length + 1) return false;
    const fields = Object.getOwnPropertyDescriptors(value);
    return Array.from({ length: value.length }, (_, index) => fields[String(index)])
      .every((field) => !!field && field.enumerable && "value" in field && plainJson(field.value, depth + 1));
  }
  if (!object(value) || ![Object.prototype, null].includes(Object.getPrototypeOf(value))) return false;
  const fields = Object.getOwnPropertyDescriptors(value), keys = Reflect.ownKeys(value);
  return keys.length <= 256 && keys.every((key) => typeof key === "string" && unicode(key)
    && fields[key].enumerable && "value" in fields[key] && plainJson(fields[key].value, depth + 1));
}
function exactKeys(value: Record<string, unknown>, allowed: string[]): boolean {
  const keys = Object.keys(value);
  return keys.length === allowed.length && keys.every((key) => allowed.includes(key));
}
function codePointOrder(left: string, right: string): number {
  const a = Array.from(left), b = Array.from(right);
  for (let index = 0; index < Math.min(a.length, b.length); index++) {
    const difference = a[index].codePointAt(0)! - b[index].codePointAt(0)!;
    if (difference) return difference;
  }
  return a.length - b.length;
}
/** Same UTF-8, sorted object keys and literal Unicode as the Python archive.
 * Source manifests contain integers only; no floating point normalization is used. */
export function canonicalEconomicSourceJson(value: unknown): string {
  if (!plainJson(value)) throw new Error("The retained source contains unsupported data.");
  const render = (item: unknown): string => Array.isArray(item) ? `[${item.map(render).join(",")}]`
    : object(item) ? `{${Object.keys(item).sort(codePointOrder).map((key) => `${JSON.stringify(key)}:${render(item[key])}`).join(",")}}`
      : JSON.stringify(item);
  return render(value);
}
function sourceUrl(value: unknown): value is string {
  if (typeof value !== "string" || characters(value) > 2048 || !value.startsWith("https://")
    || /[\s\u0000-\u0020\u007f\u0085#\\]/u.test(value) || value.slice(8).split(/[/?]/, 1)[0].includes("@")) return false;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && !!url.hostname && !url.username && !url.password && url.port !== "0";
  } catch { return false; }
}
function bindings(value: unknown): value is string[] {
  return Array.isArray(value) && value.length >= 1 && value.length <= 128
    && value.every((path, index) => matches(path, /^readings\.[a-z][a-z0-9_]{0,159}(?:\.(?:prior_period|prior_estimate|prior_period_unrevised|prior_year))?$/)
      && (index === 0 || value[index - 1] < path));
}
function requirement(value: unknown): value is EconomicSourceRequirement {
  return object(value) && exactKeys(value, ["source_url", "role", "bindings"]) && sourceUrl(value.source_url)
    && ["primary", "comparison"].includes(String(value.role)) && bindings(value.bindings);
}
function header(value: unknown): value is string | null {
  return value === null || typeof value === "string" && characters(value) <= 200 && !/[\u0000-\u001f\u007f-\u009f]/u.test(value);
}
function date(value: string): boolean {
  return value.slice(0, 4) !== "0000" && Number.isFinite(Date.parse(`${value}T00:00:00Z`))
    && new Date(`${value}T00:00:00Z`).toISOString().slice(0, 10) === value;
}
function instantMicroseconds(value: unknown): bigint | null {
  if (!matches(value, /^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/)
    || !date(value.slice(0, 10)) || !Number.isFinite(Date.parse(value))) return null;
  const fraction = value.match(/\.(\d+)/)?.[1] ?? "";
  return BigInt(Date.parse(value)) * 1000n + BigInt(fraction.padEnd(6, "0").slice(3));
}
function canonicalClock(value: unknown): value is string {
  return matches(value, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{6})?Z$/)
    && !value.endsWith(".000000Z") && instantMicroseconds(value) !== null;
}

/** Synchronous validation establishes reference structure, not stored-file
 * availability. Digest verification is required before retaining or using assets. */
export function normalizeEconomicSourceCapture(value: unknown): EconomicSourceCapture | null {
  try {
    if (!plainJson(value) || !object(value) || !exactKeys(value, captureKeys) || value.schema_version !== 1
      || !hash(value.capture_id) || !families.includes(String(value.family)) || !identifier(value.release_id)
      || !["primary", "comparison"].includes(String(value.role)) || !bindings(value.bindings) || !sourceUrl(value.source_url)
      || !hash(value.body_sha256) || !Number.isSafeInteger(value.byte_length) || Number(value.byte_length) < 1 || Number(value.byte_length) > MAX_ECONOMIC_SOURCE_BODY_BYTES
      || !header(value.source_content_type) || !["pdf", "html", "feed"].includes(String(value.media_type))
      || !canonicalClock(value.retrieved_at) || !header(value.source_updated_at) || !identifier(value.parser_id)
      || !(value.parsed_source_sha256 === null || hash(value.parsed_source_sha256)) || !hash(value.view_sha256)
      || value.media_type === "pdf" && value.source_content_type !== null && value.source_content_type.split(";")[0].trim().toLowerCase() !== "application/pdf"
      || encoder.encode(canonicalEconomicSourceJson(value)).length > MAX_ECONOMIC_SOURCE_MANIFEST_BYTES) return null;
    return JSON.parse(JSON.stringify(value)) as EconomicSourceCapture;
  } catch { return null; }
}
export function normalizeEconomicSourceView(value: unknown): EconomicSourceView | null {
  try {
    if (!plainJson(value) || !object(value) || !exactKeys(value, ["kind", "pages"]) || !["pdf_pages", "text"].includes(String(value.kind))
      || !Array.isArray(value.pages) || value.pages.length < 1 || value.pages.length > (value.kind === "text" ? 1 : 45)
      || !value.pages.every((page) => typeof page === "string")
      || value.pages.reduce((sum, page: string) => sum + characters(page), 0) > (value.kind === "text" ? 2_000_000 : 400_000)
      || encoder.encode(canonicalEconomicSourceJson(value)).length > MAX_ECONOMIC_SOURCE_VIEW_BYTES) return null;
    return JSON.parse(JSON.stringify(value)) as EconomicSourceView;
  } catch { return null; }
}
const requirementKey = (value: EconomicSourceRequirement) => JSON.stringify([value.source_url, value.role, value.bindings]);

/** Every separately sourced comparison must keep its own original dependency.
 * A current document's reported prior values remain bindings to that document. */
export function validEconomicSourcePreservation(value: unknown, release: EconomicRelease): boolean {
  if (value == null) return true;
  try {
    if (!plainJson(value) || !object(value) || !exactKeys(value, ["status", "required", "captures", "reason"])
      || !Array.isArray(value.required) || value.required.length < 1 || value.required.length > 16 || !value.required.every(requirement)
      || !Array.isArray(value.captures) || value.captures.length > 16
      || !(value.reason === null || typeof value.reason === "string" && characters(value.reason) <= 1000)) return false;
    const captures = value.captures.map(normalizeEconomicSourceCapture);
    if (captures.some((capture) => capture === null)) return false;
    const expected = new Map<string, EconomicSourceRequirement>();
    const add = (url: string, role: "primary" | "comparison", path: string) => {
      const key = JSON.stringify([url, role]);
      const group = expected.get(key) ?? { source_url: url, role, bindings: [] };
      group.bindings.push(path); expected.set(key, group);
    };
    for (const reading of release.readings) {
      const path = `readings.${reading.id}`;
      add(release.source_url, "primary", path);
      for (const field of comparisonFields) {
        const comparison = reading[field];
        if (!comparison) continue;
        const url = comparison.source_url || release.source_url;
        add(url, url === release.source_url ? "primary" : "comparison", `${path}.${field}`);
      }
    }
    const expectedKeys = new Set([...expected.values()].map((group) => requirementKey({ ...group, bindings: group.bindings.sort() })));
    const requiredKeys = new Set(value.required.map(requirementKey));
    if (requiredKeys.size !== value.required.length || requiredKeys.size !== expectedKeys.size || [...expectedKeys].some((key) => !requiredKeys.has(key))) return false;
    const capturedKeys = new Set<string>(), ids = new Set<string>();
    for (const capture of captures) {
      if (!capture || capture.release_id !== release.id || capture.family !== release.family || ids.has(capture.capture_id)) return false;
      const key = requirementKey(capture);
      if (!requiredKeys.has(key) || capturedKeys.has(key)) return false;
      if (capture.role === "primary" && (instantMicroseconds(capture.retrieved_at) !== instantMicroseconds(release.retrieved_at)
        || capture.parsed_source_sha256 !== (release.source_sha256 ?? null) || capture.source_updated_at !== release.source_updated_at)) return false;
      capturedKeys.add(key); ids.add(capture.capture_id);
    }
    const status = capturedKeys.size === requiredKeys.size ? "retained" : capturedKeys.size ? "partial" : "unavailable";
    return value.status === status && (status === "retained" || typeof value.reason === "string" && value.reason.length > 0);
  } catch { return false; }
}
async function digest(bytes: Uint8Array): Promise<string> {
  const copy = new Uint8Array(bytes);
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", copy)), (byte) => byte.toString(16).padStart(2, "0")).join("");
}
export async function verifyEconomicSourceCapture(value: unknown): Promise<EconomicSourceCapture> {
  const capture = normalizeEconomicSourceCapture(value);
  if (!capture) throw new Error("The retained source manifest is invalid.");
  const { capture_id, ...unsigned } = capture;
  if (await digest(encoder.encode(canonicalEconomicSourceJson(unsigned))) !== capture_id) throw new Error("The retained source manifest identity could not be confirmed.");
  return capture;
}
export async function verifyEconomicSourceAsset(value: EconomicSourceAsset): Promise<EconomicSourceAsset> {
  // Copy all caller-owned inputs before yielding, so a later edit cannot change
  // the file or manifest that was actually checked and returned.
  if (!object(value) || ![Object.prototype, null].includes(Object.getPrototypeOf(value))
    || Reflect.ownKeys(value).length !== 3 || !["capture", "view", "body"].every((key) => {
      const field = Object.getOwnPropertyDescriptor(value, key);
      return field?.enumerable && "value" in field;
    })) throw new Error("The retained original has unsupported fields.");
  const capture = normalizeEconomicSourceCapture(value.capture), view = normalizeEconomicSourceView(value.view);
  if (!capture || !view || !(value.body instanceof Uint8Array) || value.body.byteLength !== capture.byte_length) throw new Error("The retained original is incomplete or invalid.");
  const body = new Uint8Array(value.body);
  if ((capture.media_type === "pdf") !== (view.kind === "pdf_pages")
    || capture.media_type === "pdf" && ![37, 80, 68, 70, 45].every((byte, index) => body[index] === byte)) throw new Error("The retained original does not match its source format.");
  await verifyEconomicSourceCapture(capture);
  if (await digest(body) !== capture.body_sha256 || await digest(encoder.encode(canonicalEconomicSourceJson(view))) !== capture.view_sha256) throw new Error("The retained original file or text integrity could not be confirmed.");
  return { capture, view, body };
}
