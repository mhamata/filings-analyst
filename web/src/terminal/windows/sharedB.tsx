// Shared atoms for the S3.3 windows: honest loading, error and "not
// available" states, provenance badges that open a source in CF, and
// display-only formatting. Nothing here computes a financial value; numbers
// are formatted exactly as the server supplied them.
import { useEffect, useState, type ReactNode } from "react";

import type { Citation } from "../../api/answers";
import type { DisclosureTable } from "../../features/company-disclosures/models";
import { documentTargetForCitation } from "../../features/documents/fromCitation";
import type { DocumentTarget } from "../../features/documents/state";
import type { FnCode } from "../catalog";
import { useTerminalStore } from "../store";
import { useOptionalWindowScope, type WindowScopeValue } from "../WindowScope";
import { openTargetInTerminal } from "./openSource";
import "./windowsB.css";

/** The query fields every state helper reads (react-query or a test stub). */
export interface QueryLike {
  isLoading: boolean;
  isError: boolean;
  error?: unknown;
  refetch?: () => unknown;
}

export const errorText = (error: unknown): string =>
  error instanceof Error && error.message ? error.message : "The source could not be read.";

/** A loading or error line for one source, or null when the source settled. */
export function SourceState({ query, what }: { query: QueryLike; what: string }) {
  if (query.isError) {
    return (
      // Polite, not an alert: several windows can fail together, and the
      // shell keeps role="alert" for command refusals.
      <div className="wb-state err" role="status">
        <b>{what} could not be loaded.</b> {errorText(query.error)}{" "}
        {query.refetch && <button type="button" className="wb-btn" onClick={() => void query.refetch?.()}>Retry</button>}
      </div>
    );
  }
  if (query.isLoading) return <p className="wb-state" role="status">Loading {what}…</p>;
  return null;
}

/** An explicit "not available" block that names the missing source. */
export function NotAvailable({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  return (
    <div className="wb-na" role="note">
      <b>{title}: not available.</b>
      <span>{children}</span>
      {action && <div className="wb-row">{action}</div>}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="wb-empty">{children}</div>;
}

export function Pill({ tone, children, title }: { tone?: "ok" | "bad" | "flag" | "live" | "na"; children: ReactNode; title?: string }) {
  return <span className={`wb-pill${tone ? ` ${tone}` : ""}`} title={title}>{children}</span>;
}

/** Open a filing target in the single CF reader of this page (D8). The
 *  calling window is focused first, then S3.2's openTargetInTerminal sets the
 *  documents target (as the classic openDocument does) and opens or focuses
 *  CF in reader view, in that window's link group, pinned to the target's
 *  issuer when the group shows another issuer. */
export function openInCF(target: DocumentTarget, scope: Pick<WindowScopeValue, "uid"> | null): void {
  if (scope) useTerminalStore.getState().focusWindow(scope.uid);
  openTargetInTerminal(target);
}

/** The CF opener bound to the current window scope. */
export function useOpenInCF(): (target: DocumentTarget) => void {
  const scope = useOptionalWindowScope();
  return (target) => openInCF(target, scope);
}

/** Open a function window (EVT, NOTE, GUID…) in the calling window's group. */
export function useOpenFunction() {
  const scope = useOptionalWindowScope();
  return (fn: FnCode) => {
    const store = useTerminalStore.getState();
    if (!scope) return store.openFunction(fn);
    return store.openFunction(fn, scope.pin && !scope.global ? { pin: scope.pin, from: scope.uid } : { link: scope.link, from: scope.uid });
  };
}

interface BundleLike { citations: readonly unknown[] }

function citationFor(bundle: BundleLike | null | undefined, id: string): Citation | null {
  const found = bundle?.citations.find((citation) => String((citation as Citation).n) === id);
  return (found as Citation | undefined) ?? null;
}

/** A citation's readable filing target; a derived value opens its first filed input. */
function targetFor(bundle: BundleLike | null | undefined, citation: Citation): DocumentTarget | null {
  const direct = documentTargetForCitation(citation);
  if (direct) return direct;
  for (const input of citation.inputs ?? []) {
    const source = citationFor(bundle, input);
    const target = source ? documentTargetForCitation(source) : null;
    if (target) return target;
  }
  return null;
}

/** An evidence id with its form and filing date. When the bundle resolves it
 *  to a filing, the badge opens that filing in CF. */
export function Evidence({ id, bundle, label }: { id: string | null | undefined; bundle?: BundleLike | null; label?: string }) {
  const openSource = useOpenInCF();
  if (!id) return null;
  const citation = citationFor(bundle, id);
  const details = citation
    ? [citation.form, citation.filed_date ? `filed ${citation.filed_date}` : null, citation.derived && citation.formula ? `derived: ${citation.formula}` : null]
      .filter(Boolean).join(" · ")
    : "";
  const text = label ?? (citation?.form ? `${id} · ${citation.form}` : id);
  const target = citation ? targetFor(bundle, citation) : null;
  if (!target) return <span className="wb-pv" title={details || `Evidence ${id}`}>{text}</span>;
  return (
    <button type="button" className="wb-pv" title={details ? `Open source in CF · ${details}` : "Open source in CF"}
      aria-label={`Open evidence ${id} in CF${details ? ` (${details})` : ""}`} onClick={() => openSource(target)}>{text}</button>
  );
}

/** A server value that opens its own source in CF. Its accessible name
 *  carries the evidence id, form and filing date, so keyboard and screen-reader
 *  users get the source without hover (A12). When the source cannot be opened,
 *  the evidence id is printed under the value instead. */
export function EvidenceValue({ id, bundle, children, label }: { id: string | null | undefined; bundle?: BundleLike | null; children: ReactNode; label?: string }) {
  const openSource = useOpenInCF();
  const citation = id ? citationFor(bundle, id) : null;
  const target = citation ? targetFor(bundle, citation) : null;
  const title = id ? [id, citation?.form, citation?.filed_date ? `filed ${citation.filed_date}` : null].filter(Boolean).join(" · ") : undefined;
  if (!target) return <span title={title}>{children}{id && <small className="wb-src">{id}</small>}</span>;
  return <button type="button" className="wb-linkbtn wb-mono" title={`Open source in CF · ${title}`}
    aria-label={label ? `${label}. Evidence ${title}. Opens the source in CF` : undefined} onClick={() => openSource(target)}>{children}</button>;
}

/** The real clock, refreshed every `intervalMs` (countdowns, "today"). */
export function useNow(intervalMs = 30_000): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), intervalMs);
    return () => clearInterval(timer);
  }, [intervalMs]);
  return now;
}

// ---------------------------------------------------------------- formatting (display only)

const finite = (value: number | null | undefined): value is number => typeof value === "number" && Number.isFinite(value);

/** A filed amount in compact form; the exact value is in the title. */
export function money(value: number | null | undefined, unit = "USD"): string {
  if (!finite(value)) return "—";
  if (unit !== "USD") return `${new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 }).format(value)} ${unit}`;
  return new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", minimumFractionDigits: 0, maximumFractionDigits: 2 }).format(value);
}

export const exact = (value: number | null | undefined): string =>
  finite(value) ? new Intl.NumberFormat("en-US", { maximumFractionDigits: 6 }).format(value) : "unavailable";

/** A ratio supplied by the server (0.052) shown as a percent (5.2%). */
export function percent(ratio: number | null | undefined, digits = 1, signed = false): string {
  if (!finite(ratio)) return "—";
  const text = `${(ratio * 100).toFixed(digits)}%`;
  return signed && ratio > 0 ? `+${text}` : text;
}

export function points(value: number | null | undefined): string {
  if (!finite(value)) return "—";
  return `${value > 0 ? "+" : ""}${value.toFixed(2)} pp`;
}

export function multiple(value: number | null | undefined): string {
  return finite(value) ? `${value.toFixed(2)}x` : "—";
}

export function perShare(value: number | null | undefined): string {
  return finite(value) ? `$${value.toFixed(2)}` : "—";
}

export function shares(value: number | null | undefined): string {
  return finite(value) ? new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(value) : "—";
}

export type MetricDisplayKind = "amount" | "percent" | "multiple" | "per_share" | "shares";

/** A metric point in its server display kind. */
export function metric(value: number | null | undefined, display: MetricDisplayKind, unit = "USD"): string {
  if (display === "percent") return percent(value);
  if (display === "multiple") return multiple(value);
  if (display === "per_share") return perShare(value);
  if (display === "shares") return shares(value);
  return money(value, unit);
}

/** A YoY change in the unit the server declares (ratio, pp or multiple). */
export function change(value: number | null | undefined, unit: "ratio" | "pp" | "multiple"): string {
  if (unit === "pp") return points(value);
  if (unit === "multiple") return multiple(value);
  return percent(value, 1, true);
}

const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;

/** "2026-10-14" → "Oct 14, 2026" without shifting the day across time zones. */
export function day(value: string | null | undefined): string {
  if (!value) return "date unavailable";
  const iso = value.slice(0, 10);
  if (!DATE_ONLY.test(iso)) return value;
  return new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-US", { timeZone: "UTC", month: "short", day: "numeric", year: "numeric" });
}

/** A timestamp in New York time, as the calendars show it. */
export function stamp(value: string | null | undefined): string {
  if (!value || !Number.isFinite(Date.parse(value))) return "time unavailable";
  return new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short" })
    .format(new Date(value));
}

/** Whole days from date a to date b (UTC calendar dates); null when either is missing. */
export function daysBetween(a: string | null | undefined, b: string | null | undefined): number | null {
  if (!a || !b) return null;
  const first = Date.parse(`${a.slice(0, 10)}T00:00:00Z`);
  const second = Date.parse(`${b.slice(0, 10)}T00:00:00Z`);
  if (!Number.isFinite(first) || !Number.isFinite(second)) return null;
  return Math.round((second - first) / 86_400_000);
}

/** The calendar date in New York for an instant. */
export function newYorkDate(at: Date): string {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(at);
  const part = (type: string) => parts.find((entry) => entry.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}`;
}

/** Keep only https sources without credentials for outbound links. */
export function safeUrl(url: string | null | undefined): string | undefined {
  if (!url) return undefined;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" && !parsed.username && !parsed.password ? parsed.href : undefined;
  } catch {
    return undefined;
  }
}

export function SourceLink({ url, children }: { url: string | null | undefined; children: ReactNode }) {
  const href = safeUrl(url);
  if (!href) return null;
  return <a className="wb-pv" href={href} target="_blank" rel="noopener noreferrer">{children}</a>;
}

/** A disclosure table with every cell exactly as printed in the filing. */
export function PrintedTable({ table }: { table: DisclosureTable }) {
  return (
    <div className="wb-tw">
      <table className="wb-t" aria-label={table.title}>
        <thead>
          <tr><th scope="col">{table.unit_text ?? "As printed"}</th>{table.periods.map((period, index) => <th scope="col" key={index}>{period.header}{period.end && <small>{period.end}</small>}</th>)}</tr>
        </thead>
        <tbody>
          {table.rows.map((row, index) => (
            <tr key={index}><td className="wrap">{row.label}</td>{row.cells.map((cell, cellIndex) => <td key={cellIndex} title={cell.reason ?? undefined}>{cell.printed ?? "—"}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
