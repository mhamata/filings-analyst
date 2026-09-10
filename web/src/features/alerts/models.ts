import type { DocumentTarget } from "../documents/state";

export const ALERT_KINDS = {
  filing: "Newly observed filings",
  risk_change: "Added or changed risk headings",
  keyword: "Newly observed keyword matches",
  insider_sale: "Insider sales (Form 4 code S)",
  insider_purchase: "Insider purchases (Form 4 code P)",
} as const;
export type AlertKind = keyof typeof ALERT_KINDS;
export interface AlertMatch {
  key: string; title: string; detail: string; sourceUrl: string | null; target: DocumentTarget | null;
}
export interface AlertObservation {
  matches: AlertMatch[]; synthetic: boolean; note: string;
}
export interface AlertNotice extends AlertMatch { observedAt: string; read: boolean }
export interface AlertRule {
  id: string; generation: string; ticker: string; kind: AlertKind; keyword: string; synthetic: boolean;
  enabled: boolean; createdAt: string; checkedAt: string | null; baseline: boolean;
  seen: string[]; notices: AlertNotice[]; note: string; error: string | null;
}
export const RULE_LIMIT = 12;
export const SEEN_LIMIT = 4000;
export const NOTICE_LIMIT = 50;
export const normalizedKeyword = (text: string): string => text.trim().replace(/\s+/g, " ");
export const ruleIdentity = (ticker: string, kind: AlertKind, keyword: string, synthetic: boolean): string =>
  `${synthetic ? "demo" : "live"}:${ticker}:${kind}:${encodeURIComponent(keyword.toLowerCase())}`;
