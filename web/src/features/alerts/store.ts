import { create } from "zustand";
import { validTicker } from "../charts/models";
import { safeSourceUrl } from "../documents/SourceLink";
import { ALERT_KINDS, NOTICE_LIMIT, RULE_LIMIT, SEEN_LIMIT, normalizedKeyword, ruleIdentity, type AlertKind, type AlertObservation, type AlertRule } from "./models";

const PREFIX = "fa-alert-rule-v1:";
const WRITE_LOCK = "filings-analyst-alert-storage";
const SAVE_ERROR = "Alert changes remain in this tab, but browser storage could not save them. Retry before closing.";
type StoredRule = AlertRule & { enabledRevision?: string };
type RecordValue = StoredRule | { deleted: true; generation?: string };
type Operation =
  | { kind: "create"; id: string; rule: AlertRule; after: string | null }
  | { kind: "remove"; id: string; generation: string }
  | { kind: "enabled"; id: string; generation: string; enabled: boolean; after: string; revision: string }
  | { kind: "read"; id: string; generation: string; keys: string[] }
  | { kind: "observe"; id: string; generation: string; observation: AlertObservation; now: string; notify: boolean }
  | { kind: "fail"; id: string; generation: string; checkedAt: string | null; message: string };
const timestamp = (value: unknown): boolean => typeof value === "string" && Number.isFinite(Date.parse(value));
const recordIdentity = (value: RecordValue | null | undefined): string | null => !value ? null :
  "deleted" in value ? `deleted:${value.generation ?? "legacy"}` : `rule:${value.generation}`;
const enabledRevision = (rule: StoredRule): string => rule.enabledRevision ?? rule.generation;

function parse(raw: string, key: string): RecordValue {
  const value = JSON.parse(raw) as RecordValue | null;
  if (value && "deleted" in value && value.deleted === true) {
    if (value.generation !== undefined && (typeof value.generation !== "string" || !value.generation || value.generation.length > 100)) throw new Error("Invalid alert deletion");
    return value;
  }
  if (!value || !("id" in value)) throw new Error("Invalid alert record");
  if (value.enabledRevision !== undefined && (typeof value.enabledRevision !== "string" || !value.enabledRevision || value.enabledRevision.length > 100)) throw new Error("Invalid alert settings revision");
  if (typeof value.ticker !== "string" || !validTicker(value.ticker) || !Object.hasOwn(ALERT_KINDS, value.kind) ||
    typeof value.keyword !== "string" || value.keyword.length > 120 || typeof value.synthetic !== "boolean" ||
    value.id !== key.slice(PREFIX.length) || value.id !== ruleIdentity(value.ticker, value.kind, value.keyword, value.synthetic) ||
    typeof value.generation !== "string" || value.generation.length > 100 || typeof value.enabled !== "boolean" ||
    !timestamp(value.createdAt) || value.checkedAt !== null && !timestamp(value.checkedAt) || typeof value.baseline !== "boolean" ||
    !Array.isArray(value.seen) || value.seen.length > SEEN_LIMIT || value.seen.some((id) => typeof id !== "string" || id.length > 1000) ||
    !Array.isArray(value.notices) || value.notices.length > NOTICE_LIMIT || typeof value.note !== "string" ||
    value.error !== null && typeof value.error !== "string") throw new Error("Invalid alert rule");
  for (const notice of value.notices) {
    if (!notice || typeof notice.key !== "string" || typeof notice.title !== "string" || typeof notice.detail !== "string" ||
      !timestamp(notice.observedAt) || typeof notice.read !== "boolean" || notice.sourceUrl !== null && !safeSourceUrl(notice.sourceUrl)) throw new Error("Invalid alert notice");
    const target = notice.target;
    if (target !== null && (!target || target.ticker !== value.ticker || typeof target.accession !== "string" || target.accession.length > 80 ||
      [target.documentId, target.chunkId].some((id) => id !== undefined && (!Number.isInteger(id) || id < 0)) ||
      target.item !== undefined && typeof target.item !== "string")) throw new Error("Invalid alert source");
  }
  return value;
}

/** Apply the action to the latest generation, never restore its old snapshot. */
function merge(current: RecordValue | null, operation: Operation): RecordValue | null {
  if (operation.kind === "create") {
    return recordIdentity(current) === operation.after ? operation.rule : current;
  }
  if (!current || "deleted" in current || current.generation !== operation.generation) return current;
  if (operation.kind === "remove") return { deleted: true, generation: current.generation };
  if (operation.kind === "enabled") return enabledRevision(current) === operation.after
    ? { ...current, enabled: operation.enabled, enabledRevision: operation.revision } : current;
  if (operation.kind === "read") {
    const keys = new Set(operation.keys);
    return { ...current, notices: current.notices.map((notice) => keys.has(notice.key) ? { ...notice, read: true } : notice) };
  }
  if (!current.enabled) return current;
  if (operation.kind === "fail") {
    return current.checkedAt === operation.checkedAt ? { ...current, error: operation.message } : current;
  }
  if (current.synthetic !== operation.observation.synthetic) return current;
  const seen = new Set(current.seen);
  const additions = operation.observation.matches.filter((match) => {
    if (seen.has(match.key)) return false;
    seen.add(match.key); return true;
  });
  if (seen.size > SEEN_LIMIT) return { ...current, enabled: false, enabledRevision: `limit:${operation.now}`,
    error: "This rule reached its 4,000 source-identity limit and was paused. Remove and recreate it to establish a fresh baseline." };
  const notices = current.baseline && operation.notify
    ? [...additions.map((match) => ({ ...match, observedAt: operation.now, read: false })), ...current.notices]
      .sort((a, b) => b.observedAt.localeCompare(a.observedAt)).slice(0, NOTICE_LIMIT)
    : current.notices;
  const newer = !current.checkedAt || Date.parse(operation.now) >= Date.parse(current.checkedAt);
  return { ...current, baseline: true, seen: [...seen], notices,
    ...(newer ? { checkedAt: operation.now, note: operation.observation.note, error: null } : {}) };
}

interface AlertState {
  rules: AlertRule[]; storageError: string | null; checking: string[];
  add: (tickers: string[], kind: AlertKind, keyword: string, synthetic: boolean) => string | null;
  toggle: (id: string) => void; remove: (id: string) => void; markRead: (id: string, noticeKey?: string) => void;
  apply: (rule: AlertRule, observation: AlertObservation, now: string) => void;
  fail: (rule: AlertRule, message: string) => void;
  setChecking: (id: string, checking: boolean) => void; hydrate: () => void; retry: () => void;
}

/** Separate saved rules avoid replacing another company's settings when this tab changes one rule. */
export function createAlertStore(storage: () => Storage = () => localStorage) {
  return create<AlertState>()((set, get) => {
    const pending = new Set<Operation>();
    let lastSaved = new Map<string, RecordValue>();
    let viewRecords = new Map<string, RecordValue>();
    let saveIssue: string | null = null;
    let scheduled = false;
    let version = 0;
    const readSaved = () => {
      let records = new Map<string, RecordValue>();
      let storageError: string | null = null;
      try {
        const saved = storage();
        for (let index = 0; index < saved.length; index++) {
          const key = saved.key(index);
          if (!key?.startsWith(PREFIX)) continue;
          const id = key.slice(PREFIX.length);
          try { records.set(id, parse(saved.getItem(key) ?? "null", key)); }
          catch {
            storageError = "Some saved alert records could not be read and were left untouched.";
            // Keep a known local view while saving is blocked; flush always
            // re-reads the actual record and never writes over malformed data.
            const previous = lastSaved.get(id); if (previous) records.set(id, previous);
          }
        }
        lastSaved = records;
      } catch { storageError = SAVE_ERROR; records = new Map(lastSaved); }
      return { records, storageError };
    };
    const read = (): Pick<AlertState, "rules" | "storageError"> => {
      const snapshot = readSaved();
      const records = new Map(snapshot.records);
      for (const operation of pending) {
        if (operation.kind === "create" && [...records.values()].filter((record) => !("deleted" in record)).length >= RULE_LIMIT) continue;
        const merged = merge(records.get(operation.id) ?? null, operation);
        if (merged) records.set(operation.id, merged);
      }
      viewRecords = records;
      const rules = [...records.values()].filter((record): record is AlertRule => !("deleted" in record));
      return { rules: rules.sort((a, b) => a.createdAt.localeCompare(b.createdAt)), storageError: saveIssue || snapshot.storageError };
    };
    const flushSaved = () => {
      saveIssue = null;
      try {
        const saved = storage();
        for (const operation of [...pending]) {
          const key = PREFIX + operation.id;
          let current: RecordValue | null;
          try {
            const old = saved.getItem(key);
            current = old === null ? null : parse(old, key);
          } catch { saveIssue = "A saved alert record is unreadable and was left untouched. Your change remains in this tab."; continue; }
          const merged = merge(current, operation);
          if (merged !== current && merged) {
            if (operation.kind === "create" && [...readSaved().records.values()].filter((record) => !("deleted" in record)).length >= RULE_LIMIT) {
              saveIssue = "Another tab filled the saved-rule limit. Remove a rule, then retry saving the pending addition."; continue;
            }
            saved.setItem(key, JSON.stringify(merged));
          }
          pending.delete(operation);
        }
      } catch { saveIssue = SAVE_ERROR; }
      set(read());
    };
    const flush = () => {
      if (scheduled) return;
      scheduled = true;
      let handledVersion = version;
      const finish = () => { scheduled = false; if (version !== handledVersion) flush(); };
      try {
        const locks = typeof navigator === "undefined" ? undefined : navigator.locks;
        if (locks?.request) {
          void locks.request(WRITE_LOCK, () => { handledVersion = version; flushSaved(); })
            .catch(() => { saveIssue = SAVE_ERROR; set(read()); }).finally(finish);
        } else {
          // Without Web Locks, replay immediately against the latest record.
          // No stale full snapshot is retained between a failed save and retry.
          flushSaved(); finish();
        }
      } catch { saveIssue = SAVE_ERROR; set(read()); finish(); }
    };
    const save = (operation: Operation) => { pending.add(operation); version++; set(read()); flush(); };
    const current = (rule: AlertRule) => get().rules.find((value) => value.id === rule.id && value.generation === rule.generation && value.enabled);
    return {
      ...read(), checking: [], hydrate: () => set(read()), retry: flush,
      add: (tickers, kind, text, synthetic) => {
        const keyword = kind === "keyword" ? normalizedKeyword(text) : "";
        if (!Object.hasOwn(ALERT_KINDS, kind) || kind === "keyword" && (!keyword || keyword.length > 120)) return "Enter a keyword or phrase of 1–120 characters.";
        const symbols = [...new Set(tickers.map((ticker) => ticker.toUpperCase()))];
        if (!symbols.length || symbols.some((ticker) => !validTicker(ticker))) return "Choose at least one valid company.";
        get().hydrate();
        const additions = symbols.filter((ticker) => !get().rules.some((rule) => rule.id === ruleIdentity(ticker, kind, keyword, synthetic)));
        if (!additions.length) return "These alert rules are already saved.";
        if (get().rules.length + additions.length > RULE_LIMIT) return `This browser supports ${RULE_LIMIT} saved rules. Remove an existing rule or add fewer companies.`;
        for (const ticker of additions) {
          const rule: AlertRule = { id: ruleIdentity(ticker, kind, keyword, synthetic), generation: crypto.randomUUID(), ticker, kind, keyword, synthetic,
            enabled: true, createdAt: new Date().toISOString(), checkedAt: null, baseline: false, seen: [], notices: [], note: "The first successful check establishes a baseline without sending alerts for existing matches.", error: null };
          save({ kind: "create", id: rule.id, rule, after: recordIdentity(viewRecords.get(rule.id)) });
        }
        return null;
      },
      toggle: (id) => { get().hydrate(); const rule = get().rules.find((value) => value.id === id); if (rule) save({ kind: "enabled", id, generation: rule.generation,
        enabled: !rule.enabled, after: enabledRevision(rule), revision: crypto.randomUUID() }); },
      remove: (id) => { get().hydrate(); const rule = get().rules.find((value) => value.id === id); if (rule) save({ kind: "remove", id, generation: rule.generation }); },
      markRead: (id, noticeKey) => { get().hydrate(); const rule = get().rules.find((value) => value.id === id); if (rule) save({ kind: "read", id, generation: rule.generation,
        keys: rule.notices.filter((notice) => !noticeKey || notice.key === noticeKey).map((notice) => notice.key) }); },
      apply: (original, observation, now) => {
        get().hydrate(); const rule = current(original);
        if (!rule || rule.synthetic !== observation.synthetic) return;
        save({ kind: "observe", id: rule.id, generation: rule.generation, observation, now, notify: rule.baseline });
      },
      fail: (original, message) => { get().hydrate(); const rule = current(original); if (rule) save({ kind: "fail", id: rule.id, generation: rule.generation, checkedAt: rule.checkedAt, message }); },
      setChecking: (id, checking) => set({ checking: checking ? [...new Set([...get().checking, id])] : get().checking.filter((value) => value !== id) }),
    };
  });
}
export const useAlertStore = createAlertStore();
if (typeof window !== "undefined") window.addEventListener("storage", (event) => {
  if (event.key === null || event.key.startsWith(PREFIX)) useAlertStore.getState().hydrate();
});
