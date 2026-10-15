// Research-account client (D7.1–D7.8): owner endpoints, immutable records,
// server thesis grading and exports under /api/work. Uses the shared fetch
// wrapper and CSRF header from client.ts; the helpers here cover what that
// wrapper does not (204 replies, downloads with headers, raw JSON text).
//
// The recovery key travels only in a POST body and is never stored by this
// module. The owner cookie is HttpOnly; the browser learns its state from
// GET /api/work/owner.

import { api, ApiError, CSRF_HEADERS, postJson } from "./client";
import type { components } from "./types";

type Schemas = components["schemas"];
export type OwnerStatus = Schemas["OwnerStatusOut"];
export type RecordInput = Schemas["RecordIn"];
export type RecordKind = RecordInput["kind"];
export type RecordMeta = Schemas["RecordMetaOut"];
export type StoredRecord = Schemas["RecordOut"];
export type RecordSaved = Schemas["RecordSavedOut"];
export type RecordList = Schemas["RecordListOut"];
export type ThesisGradeRequest = Schemas["ThesisGradeIn"];
export type ThesisGradeResponse = Schemas["ThesisGradeOut"];
export type ThesisResult = Schemas["ThesisResultOut"];

export const DELETE_CONFIRMATION = "delete all my saved research";

const enc = encodeURIComponent;
export const workPaths = {
  owner: "/api/work/owner",
  link: "/api/work/owner/link",
  rotate: "/api/work/owner/rotate",
  unlink: "/api/work/owner/unlink",
  records: "/api/work/records",
  record: (id: string) => `/api/work/records/${enc(id)}`,
  withdraw: (id: string) => `/api/work/records/${enc(id)}/withdraw`,
  exportRecord: (id: string) => `/api/work/records/${enc(id)}/export`,
  investigations: "/api/work/export/investigations",
  grade: "/api/work/thesis/grade",
};

/** Read the app error envelope from a failed response. */
async function failure(response: Response): Promise<ApiError> {
  let code = "http_error", message = response.statusText || "Request failed";
  try {
    const envelope = (await response.json()) as { error?: { code?: string; message?: string } };
    code = envelope.error?.code ?? code; message = envelope.error?.message ?? message;
  } catch { /* a non-JSON failure keeps the status text */ }
  return new ApiError(response.status, code, message);
}

/** A write whose success reply has no body (204). */
async function writeNoContent(path: string, method: "POST" | "DELETE", body?: unknown): Promise<void> {
  const response = await fetch(path, {
    method, credentials: "same-origin",
    headers: { Accept: "application/json", ...CSRF_HEADERS, ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  if (!response.ok) throw await failure(response);
}

// ------------------------------------------------------------------ owner

export const getOwner = () => api<OwnerStatus>(workPaths.owner, { credentials: "same-origin" });
export const createOwner = () => postJson<{ recovery_key: string }>(workPaths.owner, {});
export const linkOwner = (recoveryKey: string) => writeNoContent(workPaths.link, "POST", { recovery_key: recoveryKey });
export const rotateOwnerKey = (signOutOtherDevices: boolean) =>
  postJson<{ recovery_key: string }>(workPaths.rotate, { sign_out_other_devices: signOutOtherDevices });
export const unlinkOwner = () => writeNoContent(workPaths.unlink, "POST");
export async function deleteOwner(confirm: string): Promise<{ deleted_records: number }> {
  return api<{ deleted_records: number }>(workPaths.owner, {
    method: "DELETE", credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...CSRF_HEADERS }, body: JSON.stringify({ confirm }),
  });
}

// ---------------------------------------------------------------- records

export const saveRecord = (input: RecordInput) => postJson<RecordSaved>(workPaths.records, input);
export const getRecord = (id: string) => api<StoredRecord>(workPaths.record(id), { credentials: "same-origin" });
export const withdrawRecord = (id: string) => postJson<RecordSaved>(workPaths.withdraw(id), {});

export interface RecordQuery { kind?: RecordKind; subject?: string; lineage_id?: string; include_withdrawn?: boolean; limit?: number; cursor?: string }
export function listRecords(query: RecordQuery = {}): Promise<RecordList> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) if (value !== undefined && value !== null) params.set(key, String(value));
  const suffix = params.toString();
  return api<RecordList>(suffix ? `${workPaths.records}?${suffix}` : workPaths.records, { credentials: "same-origin" });
}

/** Every record of one listing, following cursors up to `maxPages` pages. */
export async function listAllRecords(query: RecordQuery, maxPages = 25): Promise<RecordMeta[]> {
  const records: RecordMeta[] = [];
  let cursor: string | undefined;
  for (let page = 0; page < maxPages; page += 1) {
    const result = await listRecords({ ...query, limit: 200, ...(cursor ? { cursor } : {}) });
    records.push(...result.records);
    if (!result.next_cursor) break;
    cursor = result.next_cursor;
  }
  return records;
}

/** The version-1 restore envelope as exact text, for `parseInvestigationBackup`. */
export async function fetchInvestigationEnvelope(investigationIds: string[]): Promise<string> {
  const params = new URLSearchParams({ ids: investigationIds.join(",") });
  const response = await fetch(`${workPaths.investigations}?${params}`, { credentials: "same-origin", headers: { Accept: "application/json" } });
  if (!response.ok) throw await failure(response);
  return response.text();
}

// ----------------------------------------------------------------- thesis

export const gradeThesis = (request: ThesisGradeRequest) => postJson<ThesisGradeResponse>(workPaths.grade, request);

// ---------------------------------------------------------------- exports

export type ExportFormat = "md" | "html" | "csv";
export type ExportAudience = "private" | "client";
export interface ExportOptions { format: ExportFormat; audience?: ExportAudience; include?: string[] }
/** `bytes` are the server's exact bytes (a CSV keeps its UTF-8 BOM, which
 * `Response.text()` would strip). */
export interface ExportFile { bytes: ArrayBuffer; filename: string; contentType: string; lint: string | null }

function filenameFrom(disposition: string | null, fallback: string): string {
  const match = disposition?.match(/filename\*?=(?:UTF-8'')?"?([^";]+)"?/i);
  return match ? decodeURIComponent(match[1]) : fallback;
}

export async function fetchExport(recordId: string, options: ExportOptions): Promise<ExportFile> {
  const params = new URLSearchParams({ format: options.format });
  if (options.audience) params.set("audience", options.audience);
  if (options.include?.length) params.set("include", options.include.join(","));
  const response = await fetch(`${workPaths.exportRecord(recordId)}?${params}`, { credentials: "same-origin" });
  if (!response.ok) throw await failure(response);
  return {
    bytes: await response.arrayBuffer(),
    filename: filenameFrom(response.headers.get("Content-Disposition"), `${recordId}.${options.format}`),
    contentType: response.headers.get("Content-Type") ?? "application/octet-stream",
    lint: response.headers.get("X-Export-Lint"),
  };
}

// ----------------------------------------------------------------- digest

/** Lowercase hex SHA-256 of the UTF-8 bytes, matching the server's `sha256`. */
export async function sha256Hex(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** A readable message for a failed account request. */
export function workErrorText(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return "This device is not linked to a research account.";
    if (error.status === 503) return "The research account is not available on this server.";
    if (error.status === 429) return "Too many attempts. Wait a minute, then try again.";
    return error.message || fallback;
  }
  return fallback;
}
