// NOTE thesis checks: pre-committed thresholds per issuer, kept in this
// browser only (DECISIONS-v1.2 keeps personal research browser-local; notes
// themselves live in the existing research store). A check grades itself only
// from a server metric value with its evidence id; a check that depends on a
// source the product does not have says "cannot grade" and names that source.
// Grading compares the server value with the user's threshold; it never
// derives a new financial value.
import { create } from "zustand";
import { persist } from "zustand/middleware";

import type { ThesisGradeRequest, ThesisResult } from "../../api/work";
import type { CompanyMetricsOut } from "../../features/company-metrics/models";
import { preferenceStorage } from "../../lib/preferenceStorage";

export const THESIS_STORAGE_KEY = "fa-terminal-thesis-v1";
export const CHECK_LIMIT = 20;

type GradedMetric = { label: string; kind: "metric"; row: string; field: "latest" | "yoy"; unit: "%" | "pp" | "$" };
type MissingMetric = { label: string; kind: "unavailable"; missing: string };
export type CheckMetricDef = GradedMetric | MissingMetric;

export const CHECK_METRICS = {
  revenue_yoy: { label: "Revenue growth, latest quarter vs year-ago", kind: "metric", row: "revenue", field: "yoy", unit: "%" },
  eps_yoy: { label: "Diluted EPS growth, latest quarter vs year-ago", kind: "metric", row: "eps", field: "yoy", unit: "%" },
  gross_margin: { label: "Gross margin, latest quarter", kind: "metric", row: "gross_margin", field: "latest", unit: "%" },
  gross_margin_yoy: { label: "Gross margin change vs year-ago", kind: "metric", row: "gross_margin", field: "yoy", unit: "pp" },
  op_margin: { label: "Operating margin, latest quarter", kind: "metric", row: "op_margin", field: "latest", unit: "%" },
  fcf_margin: { label: "FCF margin, latest quarter", kind: "metric", row: "fcf_margin", field: "latest", unit: "%" },
  eps: { label: "Diluted EPS, latest quarter", kind: "metric", row: "eps", field: "latest", unit: "$" },
  eps_vs_consensus: { label: "EPS vs consensus", kind: "unavailable", missing: "consensus estimates (provider access pending, gate G3)" },
  revenue_vs_consensus: { label: "Revenue vs consensus", kind: "unavailable", missing: "consensus estimates (provider access pending, gate G3)" },
  guidance_vs_consensus: { label: "Next-quarter guidance midpoint vs consensus", kind: "unavailable", missing: "structured guidance and consensus estimates (no structured guidance source; gate G3)" },
  call_commentary: { label: "Management commentary on the call", kind: "unavailable", missing: "call transcripts (outside the corpus by decision, DECISIONS §1)" },
} as const satisfies Record<string, CheckMetricDef>;
export type CheckMetricKey = keyof typeof CHECK_METRICS;
export const CHECK_METRIC_KEYS = Object.keys(CHECK_METRICS) as CheckMetricKey[];

export interface ThesisCheck { id: string; metric: CheckMetricKey; op: ">=" | "<="; threshold: number }

/** Shown until the user edits the list for an issuer; never stored by itself. */
export const SUGGESTED_CHECKS: readonly ThesisCheck[] = [
  { id: "s1", metric: "revenue_yoy", op: ">=", threshold: 0 },
  { id: "s2", metric: "gross_margin_yoy", op: ">=", threshold: 0 },
  { id: "s3", metric: "eps_yoy", op: ">=", threshold: 0 },
  { id: "s4", metric: "revenue_vs_consensus", op: ">=", threshold: 0 },
];

export type GradeState = "met" | "missed" | "na" | "pend";
export interface Grade {
  state: GradeState;
  text: string;
  evidenceId: string | null;
  period: string | null;
}

const unitText = (unit: GradedMetric["unit"], value: number): string =>
  unit === "%" ? `${value}%` : unit === "pp" ? `${value} pp` : `$${value}`;

export function thresholdText(check: ThesisCheck): string {
  const def: CheckMetricDef = CHECK_METRICS[check.metric];
  const op = check.op === ">=" ? "≥" : "≤";
  return def.kind === "metric" ? `${def.label} ${op} ${unitText(def.unit, check.threshold)}` : `${def.label} ${op} ${check.threshold}%`;
}

const UNIT_NAME: Record<GradedMetric["unit"], string> = { "%": "ratio (shown as a percent)", pp: "percentage points", $: "US dollars" };

/** Whether the server's declared unit is the one the check's threshold is written in. */
export function unitMatches(def: GradedMetric, unit: string): boolean {
  if (def.unit === "%") return unit === "ratio";
  if (def.unit === "pp") return unit === "pp";
  return unit === "USD" || unit.startsWith("USD/");
}

/** Grade one check against the issuer's quarterly metric rows. */
export function gradeCheck(check: ThesisCheck, metrics: CompanyMetricsOut | undefined): Grade {
  const def: CheckMetricDef = CHECK_METRICS[check.metric];
  if (def.kind === "unavailable") return { state: "na", text: `Cannot grade: source not available (${def.missing}).`, evidenceId: null, period: null };
  if (!metrics) return { state: "pend", text: "Waiting for the filed metrics.", evidenceId: null, period: null };
  const row = metrics.rows.find((entry) => entry.key === def.row);
  if (!row) return { state: "pend", text: "This metric is not in the filed metrics for this company.", evidenceId: null, period: null };
  const period = row.latest.period_start && row.latest.period_end ? `${row.latest.period_start} to ${row.latest.period_end}` : row.latest.period_end ?? null;
  const point = def.field === "yoy" ? row.yoy : row.latest;
  const value = point.value;
  if (value === null || value === undefined || !Number.isFinite(value) || !point.evidence_id) {
    return { state: "pend", text: `Cannot grade yet: ${point.reason ?? "the filed value is unavailable"}`, evidenceId: null, period };
  }
  // The threshold's unit must be the unit the server declares for this value;
  // a mismatch is refused rather than compared on an assumed scale.
  if (!unitMatches(def, point.unit)) {
    return { state: "pend", text: `Cannot grade: the server reports this value in "${point.unit}", not the ${UNIT_NAME[def.unit]} this check expects.`, evidenceId: null, period };
  }
  // Server ratios (0.052) compare with a percent threshold (5.2); pp and $ compare directly.
  const comparable = def.unit === "%" ? check.threshold / 100 : check.threshold;
  const met = check.op === ">=" ? value >= comparable : value <= comparable;
  const shown = def.unit === "%" ? `${(value * 100).toFixed(2)}%` : def.unit === "pp" ? `${value > 0 ? "+" : ""}${value.toFixed(2)} pp` : `$${value.toFixed(2)}`;
  return { state: met ? "met" : "missed", text: `Filed: ${shown}${row.latest.period_label ? ` · ${row.latest.period_label}` : ""}`, evidenceId: point.evidence_id, period };
}

// ------------------------------------------------------- server grading (D7.7)

/** The server grader's request checks; `comparator` is the browser's `op`. */
export function serverChecks(checks: readonly ThesisCheck[]): ThesisGradeRequest["checks"] {
  return checks.map((check) => ({ id: check.id, metric: check.metric, comparator: check.op, threshold: check.threshold }));
}

/** A server result in the browser's grade shape. Server and browser verdicts
 * are equal for the same inputs (shared parity fixture). */
export function gradeFromServer(result: ThesisResult): Grade {
  return { state: result.state, text: result.text, evidenceId: result.evidence_id, period: result.period };
}

/** Identity of one grading input, so a stale server reply is never shown. */
export const gradingKey = (ticker: string, checks: readonly ThesisCheck[]) => JSON.stringify([ticker, checks]);

/** The immutable `thesis_version` body for one saved checklist. */
export function thesisVersionBody(ticker: string, checks: readonly ThesisCheck[], savedAt: string): string {
  return JSON.stringify({ format: "fa-thesis-checklist", ticker, savedAt,
    checks: checks.map((check) => ({ id: check.id, metric: check.metric, op: check.op, threshold: check.threshold })) });
}

// ---------------------------------------------------------------- storage

const TICKER = /^[A-Z0-9][A-Z0-9.-]{0,11}$/;
const CHECK_ID = /^[a-z0-9-]{1,40}$/;

function validCheck(value: unknown): value is ThesisCheck {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const check = value as Record<string, unknown>;
  return Object.keys(check).length === 4 && typeof check.id === "string" && CHECK_ID.test(check.id) &&
    typeof check.metric === "string" && Object.hasOwn(CHECK_METRICS, check.metric) &&
    (check.op === ">=" || check.op === "<=") && typeof check.threshold === "number" && Number.isFinite(check.threshold);
}

export function validThesis(value: unknown): value is Partial<ThesisPrefs> {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const record = value as Record<string, unknown>;
  if (Object.keys(record).some((key) => key !== "checks")) return false;
  if (record.checks === undefined) return true;
  const checks = record.checks;
  if (!checks || typeof checks !== "object" || Array.isArray(checks)) return false;
  return Object.entries(checks).every(([ticker, list]) => TICKER.test(ticker) && Array.isArray(list) && list.length <= CHECK_LIMIT && list.every(validCheck));
}

interface ThesisPrefs { checks: Record<string, ThesisCheck[]> }
interface ThesisState extends ThesisPrefs {
  /** The issuer's saved checks, or the suggestions when none are saved. */
  checksFor: (ticker: string) => { checks: readonly ThesisCheck[]; suggested: boolean };
  addCheck: (ticker: string, check: Omit<ThesisCheck, "id">) => string | null;
  removeCheck: (ticker: string, id: string) => void;
  resetChecks: (ticker: string) => void;
}

const storage = preferenceStorage<ThesisPrefs>(THESIS_STORAGE_KEY, { checks: {} }, validThesis);
let checkSeq = 0;
const newId = () => `c${Date.now().toString(36)}-${(checkSeq++).toString(36)}`;

export const useThesisStore = create<ThesisState>()(persist((set, get) => ({
  checks: {},
  checksFor: (ticker) => {
    const saved = get().checks[ticker];
    return saved ? { checks: saved, suggested: false } : { checks: SUGGESTED_CHECKS, suggested: true };
  },
  addCheck: (ticker, check) => {
    const current = get().checksFor(ticker).checks;
    if (current.length >= CHECK_LIMIT) return `At most ${CHECK_LIMIT} checks per company.`;
    if (!Number.isFinite(check.threshold)) return "Enter a number for the threshold.";
    const next = [...current.map((entry) => ({ ...entry, id: CHECK_ID.test(entry.id) ? entry.id : newId() })), { ...check, id: newId() }];
    set({ checks: { ...get().checks, [ticker]: next } });
    return null;
  },
  removeCheck: (ticker, id) => {
    const current = get().checksFor(ticker).checks;
    set({ checks: { ...get().checks, [ticker]: current.filter((entry) => entry.id !== id) } });
  },
  resetChecks: (ticker) => {
    const next = { ...get().checks };
    delete next[ticker];
    set({ checks: next });
  },
}), { name: THESIS_STORAGE_KEY, storage, partialize: (state): ThesisPrefs => ({ checks: state.checks }) }));
