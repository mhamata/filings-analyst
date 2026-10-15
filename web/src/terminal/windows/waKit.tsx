// Small presentational pieces shared by the S3.2 windows (DES, FA, G, CF, N,
// CAL, ECO): honest-state lines, provenance badges, a server-series sparkline
// and a container-size hook. Nothing here computes a financial value.
import { useEffect, useState, type ReactNode, type RefObject } from "react";

import "./windows-a.css";

/** Width and height of an element, kept current by a ResizeObserver. */
export function useBoxSize(ref: RefObject<HTMLElement | null>): { width: number; height: number } {
  const [size, setSize] = useState({ width: 0, height: 0 });
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const measure = () => {
      const width = Math.round(element.clientWidth);
      const height = Math.round(element.clientHeight);
      setSize((current) => (current.width === width && current.height === height ? current : { width, height }));
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [ref]);
  return size;
}

/** Tickers compare without case or share-class punctuation (BRK.B = BRK-B). */
export const sameIssuer = (a: string | null | undefined, b: string | null | undefined): boolean =>
  Boolean(a && b && a.toUpperCase().replace(/[^A-Z0-9]/g, "") === b.toUpperCase().replace(/[^A-Z0-9]/g, ""));

const ET = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short" });
/** A server timestamp in Eastern Time, or "time unavailable". */
export function stamp(value: string | null | undefined): string {
  if (!value || !Number.isFinite(Date.parse(value))) return "time unavailable";
  return ET.format(new Date(value));
}

export const errorText = (error: unknown, fallback: string): string =>
  error instanceof Error && error.message ? error.message : fallback;

export function Loading({ what }: { what: string }) {
  return <p className="wa-state" role="status">Loading {what}…</p>;
}

// Polite, not an alert: up to 16 windows can fail together, and the shell
// keeps role="alert" for command refusals (S3.5 convention for every window).
export function Failure({ what, error, onRetry }: { what: string; error: unknown; onRetry?: () => void }) {
  return <div className="wa-state wa-failure" role="status">
    <b>{what} could not load.</b> <span>{errorText(error, "The source did not answer.")}</span>
    {onRetry && <button type="button" className="wa-btn" onClick={onRetry}>Retry</button>}
  </div>;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="wa-state wa-empty" role="status"><b>{title}</b>{children && <span>{children}</span>}</div>;
}

/** An explicit "not available" reason that names the missing source. */
export function NotAvailable({ what, reason }: { what: string; reason: string }) {
  return <p className="wa-na"><b>{what}</b>: not available ({reason}).</p>;
}

/** Provenance badge: the as-of or source label that travels with a number. */
export function Pv({ children, title }: { children: ReactNode; title?: string }) {
  return <span className="wa-pv" title={title}>{children}</span>;
}

/** Sparkline of server-supplied values only; it needs two finite points. */
export function Spark({ values, label, width = 64, height = 22 }: { values: readonly (number | null | undefined)[]; label: string; width?: number; height?: number }) {
  const finite = values.filter((value): value is number => typeof value === "number" && Number.isFinite(value));
  if (finite.length < 2) return null;
  const low = Math.min(...finite);
  const range = Math.max(...finite) - low || 1;
  const x = (index: number) => 2 + (width - 6) * index / (finite.length - 1);
  const y = (value: number) => height - 3 - (height - 7) * (value - low) / range;
  const points = finite.map((value, index) => `${x(index).toFixed(1)},${y(value).toFixed(1)}`).join(" ");
  const lastX = x(finite.length - 1).toFixed(1);
  const lastY = y(finite[finite.length - 1]).toFixed(1);
  return <svg className="wa-spark" width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label}>
    <polygon points={`2,${height} ${points} ${lastX},${height}`} fill="var(--accent)" fillOpacity=".12" />
    <polyline points={points} fill="none" stroke="var(--accent)" strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round" />
    <circle cx={lastX} cy={lastY} r="2.3" fill="var(--accent)" />
  </svg>;
}

/** A segmented control bound to one window-state key. */
export function Seg<T extends string>({ label, value, options, onChange }: {
  label: string; value: T; options: readonly (readonly [T, string])[]; onChange: (value: T) => void;
}) {
  return <div className="wa-seg" role="group" aria-label={label}>
    {options.map(([option, text]) => <button key={option} type="button" aria-pressed={value === option} onClick={() => onChange(option)}>{text}</button>)}
  </div>;
}
