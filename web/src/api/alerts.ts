// Server alerts (phase 8, D8.4): the research account's inbox, rules, audit
// trail and watchlists. Every route needs the fa_owner cookie (401 no_owner
// without it, 503 work_store_disabled when the server has no work store);
// writes carry the CSRF header. Contracts: docs/monitoring/S8-SERVER-REPORT.md §3.
import { api, CSRF_HEADERS, postJson } from "./client";
import type { components } from "./types";

type Schemas = components["schemas"];
export type AlertEvent = Schemas["AlertEventOut"];
export type AlertInbox = Schemas["InboxOut"];
export type ServerRule = Schemas["RuleOut"];
export type ServerRuleKind = ServerRule["kind"];
export type RuleChange = Schemas["RuleChangeOut"];
export type ServerWatchlist = Schemas["api__alerts_schemas__WatchlistOut"];
export type OwnerStatus = Schemas["OwnerStatusOut"];
export type InboxStatus = "unseen" | "unread" | "all";
export type RuleAction = "pause" | "resume" | "withdraw";

export interface RuleDraft {
  ticker: string;
  kind: ServerRuleKind;
  params: Record<string, unknown>;
}

const segment = (id: string) => encodeURIComponent(id);

export const alertPaths = {
  owner: "/api/work/owner",
  inbox: (status: InboxStatus, limit: number, cursor?: string | null) =>
    `/api/alerts/inbox?status=${status}&limit=${limit}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`,
  shown: (eventId: string) => `/api/alerts/events/${segment(eventId)}/shown`,
  read: (eventId: string) => `/api/alerts/events/${segment(eventId)}/read`,
  rules: "/api/alerts/rules",
  rule: (ruleId: string) => `/api/alerts/rules/${segment(ruleId)}`,
  ruleAction: (ruleId: string, action: RuleAction) => `/api/alerts/rules/${segment(ruleId)}/${action}`,
  changes: (ruleId: string) => `/api/alerts/rules/${segment(ruleId)}/changes`,
  watchlists: "/api/alerts/watchlists",
  watchlist: (watchlistId: string) => `/api/alerts/watchlists/${segment(watchlistId)}`,
};

/** The research account link as the server sees it. A small read of its own,
 *  so this module does not depend on the phase 7 account client. */
export const fetchOwnerStatus = (signal?: AbortSignal) =>
  api<OwnerStatus>(alertPaths.owner, { credentials: "same-origin", signal });

export const fetchInbox = (status: InboxStatus = "all", limit = 50, cursor?: string | null, signal?: AbortSignal) =>
  api<AlertInbox>(alertPaths.inbox(status, limit, cursor), { credentials: "same-origin", signal });

/** Records the first time the event was shown; the server keeps only the first. */
export const recordShown = (eventId: string, channel: "web" | "os" = "web") =>
  postJson<AlertEvent>(alertPaths.shown(eventId), { channel });

export const markEventRead = (eventId: string) =>
  api<AlertEvent>(alertPaths.read(eventId), { method: "POST", credentials: "same-origin", headers: { ...CSRF_HEADERS } });

export const fetchRules = (signal?: AbortSignal) =>
  api<Schemas["RuleListOut"]>(alertPaths.rules, { credentials: "same-origin", signal });

export const createRule = (draft: RuleDraft) => postJson<ServerRule>(alertPaths.rules, draft);

export const applyRuleAction = (rule: Pick<ServerRule, "rule_id" | "version">, action: RuleAction) =>
  postJson<ServerRule>(alertPaths.ruleAction(rule.rule_id, action), { version: rule.version });

export const fetchRuleChanges = (ruleId: string, signal?: AbortSignal) =>
  api<Schemas["RuleChangesOut"]>(alertPaths.changes(ruleId), { credentials: "same-origin", signal });

export const fetchWatchlists = (signal?: AbortSignal) =>
  api<Schemas["WatchlistListOut"]>(alertPaths.watchlists, { credentials: "same-origin", signal });

/** Create (version null) or replace a watchlist; a stale version is a 409. */
export const putWatchlist = (watchlistId: string, body: { name: string; tickers: string[]; version: number | null }) =>
  api<ServerWatchlist>(alertPaths.watchlist(watchlistId), {
    method: "PUT",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...CSRF_HEADERS },
    body: JSON.stringify(body),
  });
