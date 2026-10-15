// Server alerts for the classic pane and the terminal ALRT window (phase 8,
// D8.5). The server inbox, rules and watchlists exist only for a research
// account (fa_owner) on a server with the work store enabled; without one the
// browser-local rules in store.ts keep working unchanged.
//
// Shown recording: an event counts as shown the first time its row is
// rendered while the page is visible (document.visibilityState "visible").
// A hidden tab never records; a row that was rendered while hidden records
// when the tab becomes visible with the row still on screen. One recorder is
// shared by every inbox on the page, so the classic pane and ALRT never post
// twice for the same event.
import { useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect, useMemo } from "react";

import {
  fetchInbox, fetchOwnerStatus, fetchRuleChanges, fetchRules, fetchWatchlists, recordShown,
  type AlertEvent, type AlertInbox, type OwnerStatus, type RuleDraft, type ServerRule, type ServerRuleKind,
} from "../../api/alerts";
import { ApiError } from "../../api/client";
import { listAllRecords, type RecordMeta } from "../../api/work";
import { ALERT_KINDS, type AlertRule } from "./models";

export const INBOX_POLL_MS = 60_000;
export const INBOX_LIMIT = 50;

export const alertKeys = {
  owner: ["alerts", "owner"] as const,
  inbox: ["alerts", "inbox"] as const,
  rules: ["alerts", "rules"] as const,
  changes: (ruleId: string) => ["alerts", "rules", ruleId, "changes"] as const,
  watchlists: ["alerts", "watchlists"] as const,
  thesisChecklists: ["alerts", "thesis-checklists"] as const,
};

// ------------------------------------------------------------------ owner --

/** True when the server inbox and rules can be used on this device. */
export const serverAlertsReady = (owner: OwnerStatus | undefined): boolean => Boolean(owner?.enabled && owner.linked);

export function useOwnerStatus() {
  // Rechecked every minute while visible, so a link made in the account panel
  // shows the server inbox without a reload.
  return useQuery({ queryKey: alertKeys.owner, queryFn: ({ signal }) => fetchOwnerStatus(signal), staleTime: 30_000, refetchInterval: 60_000, retry: false });
}

// ------------------------------------------------------------------ inbox --

/** Unseen events read per poll at most; the rest load on a later poll, once
 *  these have been shown and leave the unseen set. */
export const UNSEEN_CAP = 1_000;
const UNSEEN_PAGE = 200;

export interface PolledInbox extends AlertInbox {
  /** Unseen events beyond the cap: at least this many were not loaded. */
  unseen_not_loaded: number;
  /** True when the unseen cursor was not exhausted (the count is a lower bound). */
  unseen_more: boolean;
}

type InboxReader = typeof fetchInbox;

/**
 * One poll: every unseen event first (following the cursor up to the cap), so
 * a burst between polls is never hidden behind the newest page, then the
 * newest page of all events for context. Merged by event_id, unseen first.
 */
export async function pollInbox(read: InboxReader = fetchInbox, signal?: AbortSignal, cap = UNSEEN_CAP): Promise<PolledInbox> {
  const unseen: AlertEvent[] = [];
  let cursor: string | null = null;
  do {
    const page: AlertInbox = await read("unseen", UNSEEN_PAGE, cursor, signal);
    unseen.push(...page.events);
    cursor = page.next_cursor ?? null;
  } while (cursor && unseen.length < cap);
  const recent = await read("all", INBOX_LIMIT, null, signal);
  const events: AlertEvent[] = [];
  const ids = new Set<string>();
  for (const event of [...unseen.slice(0, cap), ...recent.events]) {
    if (ids.has(event.event_id)) continue;
    ids.add(event.event_id);
    events.push(event);
  }
  const beyond = Math.max(unseen.length - cap, 0);
  return { events, next_cursor: recent.next_cursor ?? null, durable: recent.durable,
    unseen_not_loaded: beyond || (cursor ? 1 : 0), unseen_more: Boolean(cursor) };
}

export function useServerInbox(enabled: boolean, cap = UNSEEN_CAP) {
  return useQuery({
    queryKey: [...alertKeys.inbox, cap],
    queryFn: ({ signal }) => pollInbox(fetchInbox, signal, cap),
    enabled,
    staleTime: 15_000,
    // Polls every 60 s; TanStack Query skips interval fetches while the
    // document is hidden (refetchIntervalInBackground stays false).
    refetchInterval: INBOX_POLL_MS,
    refetchIntervalInBackground: false,
    retry: false,
  });
}

export interface ServerUnread {
  /** True once the owner is linked and the store is enabled. */
  ready: boolean;
  /** Unread events per ticker among the inbox's loaded events. */
  byTicker: ReadonlyMap<string, number>;
}

/**
 * Unread server-inbox events per ticker, read from the same inbox query (and
 * key) as the inbox views, so a mounted inbox and this count share one poll.
 * It never records "shown": only rendered inbox rows do that.
 */
export function useServerUnread(): ServerUnread {
  const owner = useOwnerStatus();
  const ready = serverAlertsReady(owner.data);
  const inbox = useServerInbox(ready);
  const byTicker = useMemo(() => {
    const counts = new Map<string, number>();
    if (!ready) return counts;
    for (const event of inbox.data?.events ?? []) {
      if (event.read_at) continue;
      const ticker = event.ticker.toUpperCase();
      counts.set(ticker, (counts.get(ticker) ?? 0) + 1);
    }
    return counts;
  }, [ready, inbox.data]);
  return { ready, byTicker };
}

/** Replace one event in every cached inbox with the server's copy. */
export function storeEvent(client: QueryClient, event: AlertEvent): void {
  client.setQueriesData<PolledInbox>({ queryKey: alertKeys.inbox }, (inbox) => inbox && {
    ...inbox, events: inbox.events.map((entry) => entry.event_id === event.event_id ? event : entry),
  });
}

type Visibility = () => DocumentVisibilityState;
type Post = (eventId: string) => Promise<AlertEvent>;

export interface ShownRecorder {
  /** Posts shown for each event not yet shown or posted; returns the ids posted. */
  offer: (events: readonly AlertEvent[], onRecorded?: (event: AlertEvent) => void) => string[];
  reset: () => void;
}

export function createShownRecorder(
  post: Post = (eventId) => recordShown(eventId, "web"),
  visibility: Visibility = () => document.visibilityState,
): ShownRecorder {
  const sent = new Set<string>();
  return {
    offer(events, onRecorded) {
      if (visibility() !== "visible") return [];
      const fresh = events.filter((event) => !event.shown_at && !sent.has(event.event_id));
      for (const event of fresh) {
        sent.add(event.event_id);
        // A failed post may be retried on a later render; the server keeps
        // only the first shown time in any case.
        post(event.event_id).then((saved) => onRecorded?.(saved), () => sent.delete(event.event_id));
      }
      return fresh.map((event) => event.event_id);
    },
    reset: () => sent.clear(),
  };
}

export const shownRecorder = createShownRecorder();

/** Record shown for the rendered rows now, and again when the tab becomes visible. */
export function useRecordShown(events: readonly AlertEvent[] | undefined, recorder: ShownRecorder = shownRecorder): void {
  const client = useQueryClient();
  useEffect(() => {
    if (!events?.length) return;
    const offer = () => { recorder.offer(events, (saved) => storeEvent(client, saved)); };
    offer();
    document.addEventListener("visibilitychange", offer);
    return () => document.removeEventListener("visibilitychange", offer);
  }, [events, recorder, client]);
}

// ------------------------------------------------------------------ rules --

export function useServerRules(enabled: boolean) {
  return useQuery({ queryKey: alertKeys.rules, queryFn: ({ signal }) => fetchRules(signal), enabled, staleTime: 15_000, retry: false });
}

export function useRuleChanges(ruleId: string, enabled: boolean) {
  return useQuery({ queryKey: alertKeys.changes(ruleId), queryFn: ({ signal }) => fetchRuleChanges(ruleId, signal), enabled, retry: false });
}

export function useServerWatchlists(enabled: boolean) {
  return useQuery({ queryKey: alertKeys.watchlists, queryFn: ({ signal }) => fetchWatchlists(signal), enabled, staleTime: 15_000, retry: false });
}

export const SERVER_RULE_KINDS: Readonly<Record<ServerRuleKind, string>> = {
  filing: "New filing (8-K, 10-Q, 10-K)",
  "8k_items": "8-K with chosen items",
  guidance_disclosure: "8-K that may contain guidance (Item 2.02 or 7.01)",
  figure_revised: "Reported figure revised in a later filing",
  thesis_check_changed: "Saved thesis check changes its verdict",
};

export const FILING_FORMS = ["8-K", "10-Q", "10-K"] as const;

/** Form 8-K items the server accepts (fa/alerts/items.py ITEM_TITLES). */
export const EIGHT_K_ITEMS: Readonly<Record<string, string>> = {
  "1.01": "Entry into a Material Definitive Agreement",
  "1.02": "Termination of a Material Definitive Agreement",
  "1.03": "Bankruptcy or Receivership",
  "1.04": "Mine Safety",
  "1.05": "Material Cybersecurity Incidents",
  "2.01": "Completion of Acquisition or Disposition of Assets",
  "2.02": "Results of Operations and Financial Condition",
  "2.03": "Creation of a Direct Financial Obligation",
  "2.04": "Triggering Events That Accelerate a Financial Obligation",
  "2.05": "Costs Associated with Exit or Disposal Activities",
  "2.06": "Material Impairments",
  "3.01": "Notice of Delisting or Failure to Satisfy a Listing Rule",
  "3.02": "Unregistered Sales of Equity Securities",
  "3.03": "Material Modification to Rights of Security Holders",
  "4.01": "Changes in Registrant's Certifying Accountant",
  "4.02": "Non-Reliance on Previously Issued Financial Statements",
  "5.01": "Changes in Control of Registrant",
  "5.02": "Departure or Appointment of Directors or Officers",
  "5.03": "Amendments to Articles of Incorporation or Bylaws",
  "5.04": "Temporary Suspension of Trading Under Employee Benefit Plans",
  "5.05": "Amendments to the Code of Ethics",
  "5.06": "Change in Shell Company Status",
  "5.07": "Submission of Matters to a Vote of Security Holders",
  "5.08": "Shareholder Director Nominations",
  "6.01": "ABS Informational and Computational Material",
  "6.02": "Change of Servicer or Trustee",
  "6.03": "Change in Credit Enhancement",
  "6.04": "Failure to Make a Required Distribution",
  "6.05": "Securities Act Updating Disclosure",
  "7.01": "Regulation FD Disclosure",
  "8.01": "Other Events",
  "9.01": "Financial Statements and Exhibits",
};

export interface RuleForm {
  ticker: string;
  kind: ServerRuleKind;
  forms: string[];
  includeAmendments: boolean;
  items: string[];
  concepts: string;
  thesisLineageId: string;
}

export const emptyRuleForm = (ticker = ""): RuleForm => ({
  ticker, kind: "8k_items", forms: ["10-Q", "10-K"], includeAmendments: true, items: ["2.02"], concepts: "", thesisLineageId: "",
});

const TICKER = /^[A-Z][A-Z0-9.-]{0,9}$/;
const CONCEPT = /^[A-Za-z][A-Za-z0-9]{0,199}$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
// The terminal NOTE window saves each issuer's checklist under the lineage
// `thesis-<TICKER>` (a ticker within the record-id pattern, so no ".").
const THESIS_LINEAGE = /^thesis-[A-Z0-9][A-Z0-9-]{0,11}$/;

/** The request body for a rule form, or the first problem to show. */
export function buildRuleDraft(form: RuleForm): { draft: RuleDraft } | { error: string } {
  const ticker = form.ticker.trim().toUpperCase();
  if (!TICKER.test(ticker)) return { error: "Enter one ticker, for example AAPL." };
  if (form.kind === "filing") {
    const forms = FILING_FORMS.filter((value) => form.forms.includes(value));
    if (!forms.length) return { error: "Choose at least one form." };
    return { draft: { ticker, kind: "filing", params: { forms, include_amendments: form.includeAmendments } } };
  }
  if (form.kind === "8k_items") {
    const items = Object.keys(EIGHT_K_ITEMS).filter((item) => form.items.includes(item));
    if (!items.length) return { error: "Choose at least one 8-K item." };
    return { draft: { ticker, kind: "8k_items", params: { items } } };
  }
  if (form.kind === "figure_revised") {
    const concepts = [...new Set(form.concepts.split(/[\s,]+/).filter(Boolean))];
    if (concepts.length > 40) return { error: "Name at most 40 concepts, or leave the list empty for the default set." };
    const bad = concepts.find((concept) => !CONCEPT.test(concept));
    if (bad) return { error: `"${bad}" is not a us-gaap concept name.` };
    return { draft: { ticker, kind: "figure_revised", params: concepts.length ? { concepts } : {} } };
  }
  if (form.kind === "thesis_check_changed") {
    const lineage = form.thesisLineageId.trim();
    if (!UUID.test(lineage) && !THESIS_LINEAGE.test(lineage)) return { error: "Choose a saved thesis checklist, or enter its lineage id (thesis-TICKER or a UUID)." };
    return { draft: { ticker, kind: "thesis_check_changed", params: { thesis_lineage_id: lineage } } };
  }
  return { draft: { ticker, kind: "guidance_disclosure", params: {} } };
}

/** A one-line reading of a rule's parameters. */
export function describeParams(kind: ServerRuleKind, params: Record<string, unknown>): string {
  const list = (value: unknown) => Array.isArray(value) ? value.map(String) : [];
  if (kind === "filing") {
    const forms = list(params.forms);
    return `${forms.length ? forms.join(", ") : "10-Q, 10-K"}${params.include_amendments === false ? "" : " and amendments"}`;
  }
  if (kind === "8k_items") return `Items ${list(params.items).join(", ")}`;
  if (kind === "figure_revised") {
    const concepts = list(params.concepts);
    return concepts.length ? `${concepts.length} named concepts` : "Default concepts (metrics and statement lines)";
  }
  if (kind === "thesis_check_changed") return `Thesis ${String(params.thesis_lineage_id ?? "unknown")}`;
  return "Items 2.02 and 7.01; the guidance itself is not compared";
}

// ------------------------------------------------------- local → server --

export const MOVED_FORMS = ["8-K", "10-Q", "10-K"] as const;

export interface MovePlan {
  create: { local: AlertRule; draft: RuleDraft }[];
  existing: AlertRule[];
  unsupported: { local: AlertRule; reason: string }[];
}

const sameForms = (rule: ServerRule) => {
  const forms = Array.isArray(rule.params.forms) ? rule.params.forms.map(String).sort() : [];
  return forms.join(",") === [...MOVED_FORMS].sort().join(",");
};

/**
 * Which browser rules can become server rules. Only "Newly observed filings"
 * has a server equivalent (a filing rule on 8-K, 10-Q and 10-K). Keyword,
 * risk-heading and insider rules have none and stay in this browser. Rules
 * from the other data mode, paused rules and rules already in the account
 * are not created again. Local rules are never changed by a move.
 */
export function planMove(local: readonly AlertRule[], server: readonly ServerRule[], synthetic: boolean): MovePlan {
  const plan: MovePlan = { create: [], existing: [], unsupported: [] };
  for (const rule of local.filter((entry) => entry.synthetic === synthetic)) {
    if (rule.kind !== "filing") {
      plan.unsupported.push({ local: rule, reason: `${ALERT_KINDS[rule.kind]} has no server rule; it keeps running in this browser.` });
      continue;
    }
    if (!rule.enabled) {
      plan.unsupported.push({ local: rule, reason: "Paused in this browser; resume it here first to move it." });
      continue;
    }
    const already = server.some((entry) => entry.ticker === rule.ticker && entry.kind === "filing" && entry.status !== "withdrawn" && sameForms(entry));
    if (already) plan.existing.push(rule);
    else plan.create.push({ local: rule, draft: { ticker: rule.ticker, kind: "filing", params: { forms: [...MOVED_FORMS], include_amendments: true } } });
  }
  return plan;
}

export interface MoveResult { created: string[]; failed: { ticker: string; message: string }[] }

/** Creates the planned server rules one by one; one failure does not stop the rest. */
export async function executeMove(plan: MovePlan, create: (draft: RuleDraft) => Promise<ServerRule>): Promise<MoveResult> {
  const result: MoveResult = { created: [], failed: [] };
  for (const { draft } of plan.create) {
    try {
      await create(draft);
      result.created.push(draft.ticker);
    } catch (error) {
      result.failed.push({ ticker: draft.ticker, message: error instanceof Error ? error.message : "The rule could not be created." });
    }
  }
  return result;
}

// ------------------------------------------------------------- messages --

export const isConflict = (error: unknown): boolean => error instanceof ApiError && error.status === 409;

export function alertErrorText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "no_owner") return "This device is not linked to a research account.";
    if (error.code === "work_store_disabled") return "Research accounts are not enabled on this server.";
    if (error.status === 413) return error.message || "The research account reached its alert limit.";
    return error.message || `The server answered ${error.status}.`;
  }
  return error instanceof Error && error.message ? error.message : "The server could not be reached.";
}

/** ISO UTC time shown with its zone, or a dash. */
export function utcText(value: string | null | undefined): string {
  if (!value) return "—";
  const time = Date.parse(value);
  if (!Number.isFinite(time)) return value;
  return `${new Date(time).toISOString().replace("T", " ").slice(0, 19)} UTC`;
}

// ---------------------------------------------------- thesis checklists --

export interface ThesisChecklistChoice {
  lineageId: string;
  subject: string | null;
  /** When the newest saved version reached the account. */
  savedAt: string;
  versions: number;
}

/** One choice per saved checklist lineage, newest saved version first. */
export function thesisChecklistChoices(records: readonly RecordMeta[]): ThesisChecklistChoice[] {
  const choices = new Map<string, ThesisChecklistChoice>();
  for (const meta of records) {
    if (meta.kind !== "thesis_version" || meta.withdrawn || !meta.lineage_id) continue;
    const known = choices.get(meta.lineage_id);
    if (known) { known.versions += 1; if (meta.created_at > known.savedAt) Object.assign(known, { savedAt: meta.created_at, subject: meta.subject }); continue; }
    choices.set(meta.lineage_id, { lineageId: meta.lineage_id, subject: meta.subject, savedAt: meta.created_at, versions: 1 });
  }
  return [...choices.values()].sort((a, b) => b.savedAt.localeCompare(a.savedAt));
}

/** The owner's saved thesis checklists, read only while a thesis rule is being written. */
export function useThesisChecklists(enabled: boolean) {
  return useQuery({
    queryKey: alertKeys.thesisChecklists,
    queryFn: async () => thesisChecklistChoices(await listAllRecords({ kind: "thesis_version" }, 5)),
    enabled, staleTime: 30_000, retry: false,
  });
}

