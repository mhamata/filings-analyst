// Team spaces client (phase 9, D9.8): spaces, members, invites, shared items,
// the review trail and space alert rules under /api/work/spaces and
// /api/alerts/spaces. Contracts: docs/collaboration/S9-SERVER-REPORT.md.
//
// Every route needs the fa_owner cookie; writes carry the CSRF header. A
// failure becomes a SpaceApiError (an ApiError) with the envelope's code and
// any extra envelope fields (for example `latest_seq` on `409 stale_review`).
//
// Invite codes travel only in POST bodies (join) or in the one reply that
// creates them. This module never logs, stores or puts a code in a URL.
import { ApiError, CSRF_HEADERS } from "./client";
import type { components } from "./types";

type Schemas = components["schemas"];
export type SpaceSummary = Schemas["SpaceSummaryOut"];
export type SpaceList = Schemas["SpaceListOut"];
export type Space = Schemas["SpaceOut"];
export type SpaceMember = Schemas["MemberOut"];
export type MemberRef = Schemas["MemberRef"];
export type SpaceRole = SpaceMember["role"];
export type Capability = Space["capabilities"][number];
export type Invite = Schemas["InviteOut"];
export type InviteCreated = Schemas["InviteCreatedOut"];
export type SpaceItem = Schemas["ItemOut"];
export type SpaceItemWithBody = Schemas["ItemWithBodyOut"];
export type ItemList = Schemas["ItemListOut"];
export type ReviewState = Schemas["ReviewOut"];
export type ReviewStatus = ReviewState["status"];
export type SpaceEvent = Schemas["SpaceEventOut"];
export type SpaceEventList = Schemas["SpaceEventListOut"];
export type SpaceRuleInput = Schemas["SpaceRuleIn"];
export type SpaceRuleKind = SpaceRuleInput["kind"];
export type SpaceRule = Schemas["RuleOut"];
export type Decision = Schemas["DecisionIn"]["decision"];
export type SpaceRuleAction = "pause" | "resume" | "withdraw";

export const SPACE_ROLES: readonly SpaceRole[] = ["viewer", "author", "reviewer", "admin"];
/** D9.8: the phrase DELETE /api/work/spaces/{id} requires. */
export const DELETE_SPACE_CONFIRMATION = "delete this space and its shared research";
/** D9.3: kinds a member may share (never a workspace layout or a tombstone). */
export const SHAREABLE_KINDS = ["investigation_version", "note_version", "thesis_version", "thesis_grade", "answer_snapshot", "pin_snapshot"] as const;

const seg = encodeURIComponent;
export const spacePaths = {
  spaces: "/api/work/spaces",
  join: "/api/work/spaces/join",
  space: (spaceId: string) => `/api/work/spaces/${seg(spaceId)}`,
  invites: (spaceId: string) => `/api/work/spaces/${seg(spaceId)}/invites`,
  revokeInvite: (spaceId: string, inviteId: string) => `/api/work/spaces/${seg(spaceId)}/invites/${seg(inviteId)}/revoke`,
  role: (spaceId: string, memberId: string) => `/api/work/spaces/${seg(spaceId)}/members/${seg(memberId)}/role`,
  revokeMember: (spaceId: string, memberId: string) => `/api/work/spaces/${seg(spaceId)}/members/${seg(memberId)}/revoke`,
  leave: (spaceId: string) => `/api/work/spaces/${seg(spaceId)}/leave`,
  items: (spaceId: string) => `/api/work/spaces/${seg(spaceId)}/items`,
  item: (spaceId: string, itemId: string) => `/api/work/spaces/${seg(spaceId)}/items/${seg(itemId)}`,
  retract: (spaceId: string, itemId: string) => `/api/work/spaces/${seg(spaceId)}/items/${seg(itemId)}/retract`,
  reviewRequests: (spaceId: string, itemId: string) => `/api/work/spaces/${seg(spaceId)}/items/${seg(itemId)}/review-requests`,
  comments: (spaceId: string, itemId: string) => `/api/work/spaces/${seg(spaceId)}/items/${seg(itemId)}/comments`,
  decisions: (spaceId: string, itemId: string) => `/api/work/spaces/${seg(spaceId)}/items/${seg(itemId)}/decisions`,
  events: (spaceId: string) => `/api/work/spaces/${seg(spaceId)}/events`,
  exportItem: (spaceId: string, itemId: string) => `/api/work/spaces/${seg(spaceId)}/items/${seg(itemId)}/export`,
  rules: (spaceId: string) => `/api/alerts/spaces/${seg(spaceId)}/rules`,
  ruleAction: (spaceId: string, ruleId: string, action: SpaceRuleAction) => `/api/alerts/spaces/${seg(spaceId)}/rules/${seg(ruleId)}/${action}`,
};

/** An ApiError that keeps the envelope's extra fields. */
export class SpaceApiError extends ApiError {
  details: Record<string, unknown>;

  constructor(status: number, code: string, message: string, details: Record<string, unknown> = {}) {
    super(status, code, message);
    this.name = "SpaceApiError";
    this.details = details;
  }

  /** `latest_seq` from a `409 stale_review`, when the server sent one. */
  get latestSeq(): number | null {
    return typeof this.details.latest_seq === "number" ? this.details.latest_seq : null;
  }
}

type Envelope = { error?: Record<string, unknown>; detail?: { error?: Record<string, unknown> } | string };

/** The app error envelope of a failed response, as a SpaceApiError. */
export async function spaceFailure(response: Response): Promise<SpaceApiError> {
  let fields: Record<string, unknown> = {};
  try {
    const envelope = (await response.json()) as Envelope;
    fields = envelope.error ?? (typeof envelope.detail === "object" && envelope.detail ? envelope.detail.error ?? {} : {});
  } catch { /* a non-JSON failure keeps the status text */ }
  const { code, message, ...details } = fields;
  return new SpaceApiError(response.status, typeof code === "string" ? code : "http_error",
    typeof message === "string" ? message : response.statusText || "Request failed", details);
}

async function request<T>(path: string, method: "GET" | "POST" | "DELETE" = "GET", body?: unknown, signal?: AbortSignal): Promise<T> {
  const write = method !== "GET";
  const response = await fetch(path, {
    method,
    credentials: "same-origin",
    signal,
    headers: {
      Accept: "application/json",
      ...(write ? CSRF_HEADERS : {}),
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  if (!response.ok) throw await spaceFailure(response);
  return (await response.json()) as T;
}

const query = (values: Record<string, string | number | null | undefined>): string => {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  const text = params.toString();
  return text ? `?${text}` : "";
};

// ----------------------------------------------------------------- spaces

export const listSpaces = (signal?: AbortSignal) => request<SpaceList>(spacePaths.spaces, "GET", undefined, signal);
export const createSpace = (name: string, displayName: string) => request<Space>(spacePaths.spaces, "POST", { name, display_name: displayName });
export const getSpace = (spaceId: string, signal?: AbortSignal) => request<Space>(spacePaths.space(spaceId), "GET", undefined, signal);
export const deleteSpace = (spaceId: string, confirm: string) => request<{ deleted_items: number }>(spacePaths.space(spaceId), "DELETE", { confirm });
/** The code goes in the body only. */
export const joinSpace = (code: string, displayName: string) => request<Space>(spacePaths.join, "POST", { code, display_name: displayName });

// ---------------------------------------------------------------- members

export const createInvite = (spaceId: string, role: SpaceRole, expiresInDays: number) =>
  request<InviteCreated>(spacePaths.invites(spaceId), "POST", { role, expires_in_days: expiresInDays });
export const listInvites = (spaceId: string, signal?: AbortSignal) =>
  request<{ invites: Invite[] }>(spacePaths.invites(spaceId), "GET", undefined, signal);
export const revokeInvite = (spaceId: string, inviteId: string) => request<Invite>(spacePaths.revokeInvite(spaceId, inviteId), "POST", {});
export const changeRole = (spaceId: string, memberId: string, role: SpaceRole) => request<SpaceMember>(spacePaths.role(spaceId, memberId), "POST", { role });
export const revokeMember = (spaceId: string, memberId: string) => request<SpaceMember>(spacePaths.revokeMember(spaceId, memberId), "POST", {});
export const leaveSpace = (spaceId: string) => request<SpaceMember>(spacePaths.leave(spaceId), "POST", {});

// ------------------------------------------------------------------ items

export interface ShareRequest { record_id: string; expected_sha256: string; supersedes_item_id?: string | null }
export const shareItem = (spaceId: string, share: ShareRequest) => request<SpaceItem>(spacePaths.items(spaceId), "POST", share);
export const listItems = (spaceId: string, cursor?: string | null, limit = 200, signal?: AbortSignal) =>
  request<ItemList>(`${spacePaths.items(spaceId)}${query({ limit, cursor })}`, "GET", undefined, signal);
export const getItem = (spaceId: string, itemId: string, signal?: AbortSignal) =>
  request<SpaceItemWithBody>(spacePaths.item(spaceId, itemId), "GET", undefined, signal);
export const retractItem = (spaceId: string, itemId: string) => request<SpaceEvent>(spacePaths.retract(spaceId, itemId), "POST", {});
export const requestReview = (spaceId: string, itemId: string, reviewerMemberId?: string | null, text?: string | null) =>
  request<SpaceEvent>(spacePaths.reviewRequests(spaceId, itemId), "POST", { reviewer_member_id: reviewerMemberId || null, text: text || null });
export const commentOnItem = (spaceId: string, itemId: string, text: string) => request<SpaceEvent>(spacePaths.comments(spaceId, itemId), "POST", { text });
export interface DecisionRequest { decision: Decision; expected_sha256: string; seen_seq: number; text?: string | null }
export const decideItem = (spaceId: string, itemId: string, decision: DecisionRequest) =>
  request<SpaceEvent>(spacePaths.decisions(spaceId, itemId), "POST", { ...decision, text: decision.text || null });

/** Every item of a space, following cursors up to `maxPages` pages. */
export async function listAllItems(spaceId: string, signal?: AbortSignal, maxPages = 25): Promise<SpaceItem[]> {
  const items: SpaceItem[] = [];
  let cursor: string | null | undefined;
  for (let page = 0; page < maxPages; page += 1) {
    const result = await listItems(spaceId, cursor, 200, signal);
    items.push(...result.items);
    if (!result.next_cursor) break;
    cursor = result.next_cursor;
  }
  return items;
}

// ------------------------------------------------------------------ trail

export interface EventQuery { item_id?: string; after_seq?: number | null; limit?: number }
export const listEvents = (spaceId: string, options: EventQuery = {}, signal?: AbortSignal) =>
  request<SpaceEventList>(`${spacePaths.events(spaceId)}${query({ item_id: options.item_id, after_seq: options.after_seq, limit: options.limit ?? 50 })}`, "GET", undefined, signal);

// ---------------------------------------------------------------- exports

export type SpaceExportFormat = "md" | "html" | "csv";
export type SpaceExportAudience = "private" | "client";
export interface SpaceExportFile { bytes: ArrayBuffer; filename: string; contentType: string; audience: string | null }

function filenameFrom(disposition: string | null, fallback: string): string {
  const match = disposition?.match(/filename\*?=(?:UTF-8'')?"?([^";]+)"?/i);
  return match ? decodeURIComponent(match[1]) : fallback;
}

/** The server forces `client` for anyone but the sharer; `audience` reports what it rendered. */
export async function fetchSpaceExport(spaceId: string, itemId: string, format: SpaceExportFormat, audience: SpaceExportAudience = "client"): Promise<SpaceExportFile> {
  const response = await fetch(`${spacePaths.exportItem(spaceId, itemId)}${query({ format, audience })}`, { credentials: "same-origin" });
  if (!response.ok) throw await spaceFailure(response);
  return {
    bytes: await response.arrayBuffer(),
    filename: filenameFrom(response.headers.get("Content-Disposition"), `${itemId}.${format}`),
    contentType: response.headers.get("Content-Type") ?? "application/octet-stream",
    audience: response.headers.get("X-Export-Audience"),
  };
}

// ------------------------------------------------------------ space rules

export const listSpaceRules = (spaceId: string, signal?: AbortSignal) =>
  request<{ rules: SpaceRule[]; durable: boolean }>(spacePaths.rules(spaceId), "GET", undefined, signal);
export const createSpaceRule = (spaceId: string, rule: SpaceRuleInput) => request<SpaceRule>(spacePaths.rules(spaceId), "POST", rule);
export const applySpaceRuleAction = (spaceId: string, rule: Pick<SpaceRule, "rule_id" | "version">, action: SpaceRuleAction) =>
  request<SpaceRule>(spacePaths.ruleAction(spaceId, rule.rule_id, action), "POST", { version: rule.version });

// ---------------------------------------------------------------- helpers

/** True for the answer every space path gives a non-member or a revoked member. */
export const isSpaceGone = (error: unknown): boolean => error instanceof ApiError && error.status === 404 && error.code === "space_not_found";

/** "Ana · 3f9a2c": a name always travels with its short id (names are not verified). */
export const memberLabel = (member: Pick<MemberRef, "display_name" | "short_id"> | null | undefined): string =>
  member ? `${member.display_name} · ${member.short_id}` : "Unknown member";

const SPACE_ERRORS: Record<string, string> = {
  space_not_found: "You no longer have access to this space, or it was deleted.",
  role_forbidden: "Your role in this space does not allow that.",
  self_review: "You cannot approve or request changes on an item you shared.",
  invite_not_found: "That invite code is not valid. It may be mistyped, expired, used or revoked.",
  item_not_found: "That shared item is no longer in this space.",
  member_not_found: "That member is no longer in this space.",
  already_member: "This research account is already a member of that space.",
  name_taken: "Another active member already uses that display name in this space.",
  last_admin: "A space keeps at least one admin while other members remain. Make someone else admin first.",
  delete_space_instead: "You are the only member. Delete the space instead of leaving it.",
  version_mismatch: "The saved version changed since it was listed. Reload and try again.",
  stale_review: "The trail changed since you loaded it.",
  item_retracted: "This item was retracted.",
  record_withdrawn: "A withdrawn record cannot be shared.",
  space_limit: "A team space limit was reached.",
  alert_quota: "This space already has the most rules allowed.",
  confirmation_required: "Type the confirmation phrase exactly.",
  rate_limited: "Too many requests. Wait a minute, then try again.",
  no_owner: "This device is not linked to a research account.",
};

/** A readable message for a failed team-space request. */
export function spaceErrorText(error: unknown, fallback = "The request failed."): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return SPACE_ERRORS.no_owner;
    if (error.status === 503) return "Team spaces are not available on this server.";
    return SPACE_ERRORS[error.code] ?? (error.message || fallback);
  }
  return fallback;
}
