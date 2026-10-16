// Shared pieces for the market windows (GC, ECST, FXC, COT, NRG; later
// WMAC): number formats, the one-line footer and state lines, a small SVG
// line chart with a hover readout, and the range and arrow-key handlers.
// Nothing here computes a market value; the server sends finished numbers.
import { useRef, useState, type KeyboardEvent, type ReactNode } from "react";

import type { MarketRange, Provenance } from "../../api/markets";
import { safeSource } from "../../features/charts/models";
import { useBoxSize } from "./waKit";

import "./windowsM.css";

const MINUS = "−";

/** A number with fixed decimals and a real minus sign, or an em dash. */
export function fmt(value: number | null | undefined, decimals = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const text = Math.abs(value).toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
  return value < 0 && Number(text.replace(/,/g, "")) !== 0 ? `${MINUS}${text}` : text;
}

/** A signed change: "+6", "−9", "0". */
export function signed(value: number | null | undefined, decimals = 0): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const text = fmt(value, decimals);
  return value > 0 && Number(text.replace(/,/g, "")) !== 0 ? `+${text}` : text;
}

/** Up and down colour only; a flat or missing move stays neutral. */
export function moveClass(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value) || value === 0) return "";
  return value > 0 ? "wa-up" : "wa-down";
}

export function Change({ value, decimals = 0, unit = "", title }: { value: number | null | undefined; decimals?: number; unit?: string; title?: string }) {
  return <span className={`mono ${moveClass(value)}`} title={title}>{signed(value, decimals)}{value === null || value === undefined ? "" : unit}</span>;
}

/** The provenance state as one line: amber when stale or degraded, plain when unavailable. */
export function StateLine({ provenance }: { provenance: Provenance }) {
  if (provenance.is_synthetic || !provenance.message) return null;
  const tone = provenance.availability === "unavailable" ? "wm-line wm-unavailable" : "wm-line wm-warn";
  return <p className={tone} role="status">{provenance.message}</p>;
}

/** One footer line: source · as of · units ↗, then the publishers' notices on demand. */
export function MarketFooter({ provenance, units, extra }: { provenance: Provenance; units?: string; extra?: ReactNode }) {
  const notices = provenance.sources.flatMap((source) => source.notices);
  return <footer className="wm-foot">
    <span>
      {provenance.is_synthetic ? <b className="wm-demo">DEMO sample · </b> : null}
      {provenance.sources.map((source, index) => {
        const href = safeSource(source.page_url);
        return <span key={source.id}>{index ? " · " : ""}{href
          ? <a href={href} target="_blank" rel="noopener noreferrer" title={`${source.publisher}: ${source.name}`}>{shortPublisher(source.publisher)} ↗</a>
          : shortPublisher(source.publisher)}</span>;
      })}
      {" · "}{provenance.as_of ? `as of ${provenance.as_of}` : "no data"}
      {" · "}{units ?? provenance.units}
      {extra ? <> · {extra}</> : null}
    </span>
    {notices.length > 0 && <details className="wm-notices">
      <summary>Notices</summary>
      {notices.map((notice) => <p key={notice}>{notice}</p>)}
      <p>Terms: {provenance.sources.map((source, index) => <span key={source.id}>{index ? " · " : ""}<a href={safeSource(source.terms_url)} target="_blank" rel="noopener noreferrer">{shortPublisher(source.publisher)}</a></span>)}</p>
    </details>}
  </footer>;
}

const SHORT: Record<string, string> = {
  "U.S. Treasury": "U.S. Treasury",
  "Federal Reserve Bank of New York": "NY Fed",
  "Board of Governors of the Federal Reserve System": "Fed Board",
  "U.S. Bureau of Labor Statistics": "BLS",
  "European Central Bank": "ECB",
  "U.S. Commodity Futures Trading Commission": "CFTC",
  "U.S. Energy Information Administration": "EIA",
};
export const shortPublisher = (publisher: string) => SHORT[publisher] ?? publisher;

// ------------------------------------------------------------ keyboard

const RANGE_KEYS: Readonly<Record<string, MarketRange>> = { "1": "1M", "3": "3M", y: "1Y", "5": "5Y", x: "MAX" };
export const RANGE_HINT: Readonly<Record<MarketRange, string>> = { "1M": "1", "3M": "3", "1Y": "Y", "5Y": "5", MAX: "X" };

const typing = (target: EventTarget | null) =>
  target instanceof HTMLElement && (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName));

/** Single keys 1 3 Y 5 X pick a chart range, when that range is offered. */
export function rangeKey(event: KeyboardEvent, allowed: readonly MarketRange[], onRange: (range: MarketRange) => void): boolean {
  if (event.altKey || event.ctrlKey || event.metaKey || typing(event.target)) return false;
  const range = RANGE_KEYS[event.key.toLowerCase()];
  if (!range || !allowed.includes(range)) return false;
  event.preventDefault();
  onRange(range);
  return true;
}

/** Arrow keys over a list (``columns`` 0: up and down only) or a grid of
 *  focusable cells (roving tabindex); cells marked data-skip are stepped over. */
export function moveFocus(event: KeyboardEvent<HTMLElement>, columns: number): boolean {
  const rows = Math.max(1, columns);
  const steps: Record<string, number> = { ArrowUp: -rows, ArrowDown: rows, ...(columns ? { ArrowLeft: -1, ArrowRight: 1 } : {}) };
  const step = steps[event.key];
  if (step === undefined || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return false;
  const cells = [...event.currentTarget.querySelectorAll<HTMLElement>("[data-cell]")];
  let index = cells.indexOf(document.activeElement as HTMLElement);
  if (index < 0) return false;
  do index += step; while (cells[index]?.hasAttribute("data-skip"));
  const next = cells[index];
  if (!next) return false;
  event.preventDefault();
  next.focus();
  return true;
}

export function RangeSeg({ value, options, onChange, label = "Chart range" }: {
  value: MarketRange; options: readonly MarketRange[]; onChange: (range: MarketRange) => void; label?: string;
}) {
  return <div className="wa-seg" role="group" aria-label={label}>
    {options.map((option) => <button key={option} type="button" aria-pressed={value === option} title={`${option} (key ${RANGE_HINT[option]})`}
      onClick={() => onChange(option)}>{option}</button>)}
  </div>;
}

// ------------------------------------------------------------ chart

export interface ChartSeries {
  id: string;
  label: string;
  /** CSS colour token, e.g. "var(--accent)". */
  color: string;
  dash?: string;
  width?: number;
  points: readonly { x: number; y: number }[];
}

/** A light SVG line chart: time or category x axis, auto y axis, hover readout. */
export function LineChart({ series, height, xKind, categories, formatX, formatHover = formatX, formatY, label }: {
  series: readonly ChartSeries[]; height: number; xKind: "time" | "category"; categories?: readonly string[];
  formatX: (x: number) => string; formatHover?: (x: number) => string; formatY: (y: number) => string; label: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  const { width } = useBoxSize(box);
  const [hover, setHover] = useState<number | null>(null);
  const all = series.flatMap((line) => line.points);
  if (!all.length) return <div ref={box} className="wm-chart" style={{ height }}><p className="wm-line">No points in this range.</p></div>;
  const pad = { left: 40, right: 8, top: 8, bottom: 18 };
  const plotW = Math.max(40, (width || 320) - pad.left - pad.right);
  const plotH = Math.max(40, height - pad.top - pad.bottom);
  const xs = all.map((point) => point.x);
  const minX = xKind === "category" ? 0 : Math.min(...xs);
  const maxX = xKind === "category" ? Math.max(1, (categories?.length ?? 1) - 1) : Math.max(...xs);
  const ys = all.map((point) => point.y);
  let minY = Math.min(...ys), maxY = Math.max(...ys);
  if (minY === maxY) { minY -= 1; maxY += 1; }
  const span = maxY - minY;
  minY -= span * 0.06; maxY += span * 0.06;
  const sx = (x: number) => pad.left + (maxX === minX ? plotW / 2 : (x - minX) / (maxX - minX) * plotW);
  const sy = (y: number) => pad.top + (1 - (y - minY) / (maxY - minY)) * plotH;
  const ticks = niceTicks(minY, maxY, Math.max(2, Math.floor(plotH / 34)));
  const xTicks = xKind === "category"
    ? (categories ?? []).map((_, index) => index).filter((index, _, list) => list.length <= 8 || index % Math.ceil(list.length / 8) === 0 || index === list.length - 1)
    : evenly(minX, maxX, Math.max(2, Math.floor(plotW / 90)));
  const primary = series[0]?.points ?? [];
  const nearest = hover === null ? null : primary.reduce<{ x: number; y: number } | null>((best, point) =>
    best === null || Math.abs(sx(point.x) - hover) < Math.abs(sx(best.x) - hover) ? point : best, null);
  const readout = nearest ? series.map((line) => ({ line, point: line.points.find((point) => point.x === nearest.x) })) : [];
  return <div ref={box} className="wm-chart" style={{ height }}>
    <p className="wm-readout mono" aria-live="off">{nearest
      ? <>{formatHover(nearest.x)} · {readout.map(({ line, point }) => <span key={line.id} style={{ color: line.color }}>{series.length > 1 ? `${line.label} ` : ""}{point ? formatY(point.y) : "—"} </span>)}</>
      : <span className="wm-muted">{series.length > 1
        ? series.map((line) => <span key={line.id} className="wm-key"><i style={{ borderColor: line.color, borderStyle: line.dash ? "dashed" : "solid" }} />{line.label}</span>)
        : primary.length ? <>last {formatY(primary[primary.length - 1].y)} · {formatHover(primary[primary.length - 1].x)}</> : null}</span>}</p>
    {width > 0 && <svg width={width} height={height - 16} role="img" aria-label={label}
      onPointerMove={(event) => setHover(event.clientX - event.currentTarget.getBoundingClientRect().left)} onPointerLeave={() => setHover(null)}>
      {ticks.map((tick) => <g key={tick}>
        <line x1={pad.left} x2={pad.left + plotW} y1={sy(tick)} y2={sy(tick)} className="wm-grid" />
        <text x={pad.left - 5} y={sy(tick) + 3} className="wm-axis" textAnchor="end">{formatY(tick)}</text>
      </g>)}
      {xTicks.map((tick) => <text key={tick} x={sx(tick)} y={pad.top + plotH + 13} className="wm-axis" textAnchor="middle">
        {xKind === "category" ? categories?.[tick] ?? "" : formatX(tick)}</text>)}
      {[...series].reverse().map((line) => <polyline key={line.id} fill="none" stroke={line.color} strokeWidth={line.width ?? 1.5}
        strokeDasharray={line.dash} strokeLinejoin="round" strokeLinecap="round"
        points={line.points.map((point) => `${sx(point.x).toFixed(1)},${sy(point.y).toFixed(1)}`).join(" ")} />)}
      {nearest && <line x1={sx(nearest.x)} x2={sx(nearest.x)} y1={pad.top} y2={pad.top + plotH} className="wm-cross" />}
    </svg>}
  </div>;
}

function evenly(min: number, max: number, count: number): number[] {
  if (max === min) return [min];
  return Array.from({ length: count }, (_, index) => min + (max - min) * index / (count - 1));
}

function niceTicks(min: number, max: number, count: number): number[] {
  const raw = (max - min) / count;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((factor) => factor * magnitude).find((candidate) => candidate >= raw) ?? raw;
  const ticks: number[] = [];
  for (let tick = Math.ceil(min / step) * step; tick <= max + step * 1e-9; tick += step) ticks.push(Number(tick.toFixed(10)));
  return ticks;
}

export const dateX = (value: string) => Date.parse(`${value}T00:00:00Z`);
const MONTH = new Intl.DateTimeFormat("en-US", { month: "short", year: "2-digit", timeZone: "UTC" });
const DAY = new Intl.DateTimeFormat("en-CA", { timeZone: "UTC" });
/** Axis and readout labels for a time axis: ISO day on hover, month on ticks. */
export const timeLabel = (spanDays: number) => (x: number) => spanDays > 120 ? MONTH.format(new Date(x)) : DAY.format(new Date(x)).slice(5);
export const dayLabel = (x: number) => DAY.format(new Date(x));
