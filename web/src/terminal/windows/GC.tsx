// GC · Treasury curve. The par yield curve today against 1W, 1M and 1Y ago
// (the legend names the actual dates), a tenor table with changes in bp,
// the 2s10s and 3m10y spreads, and recent auction results. Enter or a click
// on a row charts that tenor or spread; keys 1 3 Y 5 X pick its range.
// Source: U.S. Treasury (par yields CSV, Fiscal Data auctions), via /api/macro.
import { useEffect, useRef, useState, type KeyboardEvent } from "react";

import { useTreasuryAuctions, useTreasuryCurve, useTreasuryHistory, type CurveOut, type MarketRange } from "../../api/markets";
import { useWindowScope } from "../WindowScope";
import {
  Change, LineChart, MarketFooter, RangeSeg, StateLine, dateX, dayLabel, fmt, moveFocus, rangeKey, timeLabel, type ChartSeries,
} from "./marketKit";
import { Failure, Loading, Seg, useBoxSize } from "./waKit";

const RANGES: readonly MarketRange[] = ["1M", "3M", "1Y", "5Y", "MAX"];
const TABS = [["curve", "Curve"], ["auctions", "Auctions"]] as const;
const SNAPSHOT_STYLE: Readonly<Record<string, Pick<ChartSeries, "color" | "dash" | "width">>> = {
  Today: { color: "var(--accent)", width: 2 },
  "1W": { color: "var(--fg-2)", width: 1.25 },
  "1M": { color: "var(--muted)", dash: "4 3", width: 1.25 },
  "1Y": { color: "var(--muted)", dash: "1.5 3", width: 1.25 },
};
const text = (value: unknown) => (typeof value === "string" ? value : "");
const RATE_TAG: Readonly<Record<string, string>> = { "investment rate": "inv", "real yield": "real", "discount margin": "DM", "high yield": "" };

function CurveChart({ data, height }: { data: CurveOut; height: number }) {
  const today = data.curves.find((curve) => curve.label === "Today");
  const tenors = today?.points.map((point) => point.tenor) ?? [];
  const series: ChartSeries[] = data.curves.map((curve) => ({
    id: curve.label, label: curve.label, ...SNAPSHOT_STYLE[curve.label],
    points: curve.points.flatMap((point) => point.yield_pct === null || point.yield_pct === undefined || !tenors.includes(point.tenor)
      ? [] : [{ x: tenors.indexOf(point.tenor), y: point.yield_pct }]),
  }));
  return <LineChart series={series} height={height} xKind="category" categories={tenors} label="Par yield curve, today and 1W, 1M, 1Y ago"
    formatX={(x) => tenors[Math.round(x)] ?? ""} formatY={(y) => `${fmt(y, 2)}`} />;
}

function HistoryChart({ series, range, height, onRange, onBack }: {
  series: string; range: MarketRange; height: number; onRange: (range: MarketRange) => void; onBack: () => void;
}) {
  const history = useTreasuryHistory(series, range);
  const spread = series === "2s10s" || series === "3m10y";
  const data = history.data;
  const points = data?.points.map((point) => ({ x: dateX(point.date), y: point.value })) ?? [];
  const spanDays = points.length > 1 ? (points[points.length - 1].x - points[0].x) / 86_400_000 : 0;
  return <div className="wm-hist">
    <div className="wm-top">
      <span className="wa-row"><b className="mono">{data?.label ?? series}</b>
        <button type="button" className="wa-btn" onClick={onBack} aria-label="Back to the curve">Back</button></span>
      <RangeSeg value={range} options={RANGES} onChange={onRange} />
    </div>
    {history.isLoading ? <Loading what={`${series} history`} />
      : history.isError ? <Failure what={`${series} history`} error={history.error} onRetry={() => void history.refetch()} />
      : data && data.provenance.availability === "unavailable" ? <StateLine provenance={data.provenance} />
      : <>
        {data && <StateLine provenance={data.provenance} />}
        <LineChart series={[{ id: series, label: data?.label ?? series, color: "var(--accent)", width: 1.75, points }]} height={height}
          xKind="time" formatX={timeLabel(spanDays)} formatHover={dayLabel} formatY={(y) => spread ? fmt(y, 0) : fmt(y, 2)}
          label={`${data?.label ?? series} history, ${range}, ${spread ? "bp" : "%"}`} />
        {data?.sampling ? <p className="wm-line wm-muted">{data.sampling}</p> : null}
      </>}
  </div>;
}

function TenorTable({ data, selected, onSelect }: { data: CurveOut; selected: string | null; onSelect: (series: string) => void }) {
  const rows = [...data.tenors.map((row) => ({ key: row.tenor, label: row.tenor, value: fmt(row.yield_pct, 2), d1: row.change_1d_bp, w1: row.change_1w_bp, m1: row.change_1m_bp, title: undefined as string | undefined })),
    ...data.spreads.map((row) => ({ key: row.id, label: row.label, value: fmt(row.value_bp, 0), d1: row.change_1d_bp, w1: row.change_1w_bp, m1: row.change_1m_bp, title: row.definition }))];
  const focusKey = selected && rows.some((row) => row.key === selected) ? selected : rows[0]?.key;
  const pick = (event: KeyboardEvent<HTMLTableSectionElement>) => {
    if (moveFocus(event, 0)) return;
    const key = (document.activeElement as HTMLElement | null)?.dataset.cell;
    if ((event.key === "Enter" || event.key === " ") && key) { event.preventDefault(); onSelect(key); }
  };
  const firstSpread = data.tenors.length;
  return <div className="wm-tw">
    <table className="wm-t" role="grid" aria-label="Par yields and spreads">
      <thead><tr><th scope="col">Tenor</th><th scope="col" title="Par yield, percent">Yield %</th>
        <th scope="col" title="Change vs prior observation, basis points">1D bp</th><th scope="col" title="Change vs one week earlier, basis points">1W bp</th>
        <th scope="col" title="Change vs one month earlier, basis points">1M bp</th></tr></thead>
      <tbody onKeyDown={pick}>
        {rows.map((row, index) => <TenorLine key={row.key} row={row} selected={row.key === selected} focusable={row.key === focusKey}
          onSelect={onSelect} groupBefore={index === firstSpread} />)}
      </tbody>
    </table>
  </div>;
}

function TenorLine({ row, selected, focusable, onSelect, groupBefore }: {
  row: { key: string; label: string; value: string; d1?: number | null; w1?: number | null; m1?: number | null; title?: string };
  selected: boolean; focusable: boolean; onSelect: (series: string) => void; groupBefore: boolean;
}) {
  return <>
    {groupBefore && <tr className="wm-group" aria-hidden="true"><td colSpan={5}>Spreads, bp</td></tr>}
    <tr data-cell={row.key} tabIndex={focusable ? 0 : -1} aria-selected={selected} title={row.title} onClick={() => onSelect(row.key)}>
      <td>{row.label}</td><td>{row.value}</td>
      <td><Change value={row.d1} /></td><td><Change value={row.w1} /></td><td><Change value={row.m1} /></td>
    </tr>
  </>;
}

function Auctions() {
  const query = useTreasuryAuctions(true);
  const data = query.data;
  if (query.isLoading) return <Loading what="Treasury auctions" />;
  if (query.isError || !data) return <Failure what="Treasury auctions" error={query.error} onRetry={() => void query.refetch()} />;
  return <>
    <StateLine provenance={data.provenance} />
    {data.auctions.length > 0 && <div className="wm-tw" tabIndex={0} role="region" aria-label="Auction results, scrollable">
      <table className="wm-t" aria-label="Recent Treasury auction results">
        <thead><tr><th scope="col">Date</th><th scope="col">Security</th>
          <th scope="col" title="Notes and bonds: high yield. Bills: investment rate (inv). TIPS: real yield. FRNs: discount margin (DM).">High %</th>
          <th scope="col" title="Bid-to-cover ratio">BTC</th><th scope="col" title="Offering amount, billions of dollars">$B</th></tr></thead>
        <tbody>
          {data.auctions.map((row) => <tr key={`${row.cusip}-${row.auction_date}`} title={`${row.cusip}${row.reopening ? " · reopening" : ""} · ${row.rate_kind}`}>
            <td>{row.auction_date.slice(5)}</td><td>{row.security_term} {row.security_type}</td>
            <td>{fmt(row.rate_pct, 3)}{RATE_TAG[row.rate_kind] ? <span className="wm-tag">{RATE_TAG[row.rate_kind]}</span> : null}</td>
            <td>{fmt(row.bid_to_cover, 2)}</td><td>{row.offering_usd === null || row.offering_usd === undefined ? "—" : fmt(row.offering_usd / 1e9, 0)}</td>
          </tr>)}
        </tbody>
      </table>
    </div>}
    <MarketFooter provenance={data.provenance} units="% · ratio · $B" />
  </>;
}

export function GCWindow() {
  const { st, setSt } = useWindowScope();
  const tab = st.tab === "auctions" ? "auctions" : "curve";
  const range = (RANGES as readonly string[]).includes(text(st.range)) ? text(st.range) as MarketRange : "1Y";
  const curve = useTreasuryCurve();
  const root = useRef<HTMLDivElement>(null);
  const { height } = useBoxSize(root);
  const data = curve.data;
  const known = data ? [...data.tenors.map((row) => row.tenor), ...data.spreads.map((row) => row.id)] : [];
  const selected = known.includes(text(st.sel)) ? text(st.sel) : null;
  const chartHeight = Math.round(Math.min(220, Math.max(110, height * 0.36)));
  // After Back, focus returns to the row that was charted (the button is gone).
  const [returnTo, setReturnTo] = useState<string | null>(null);
  useEffect(() => {
    if (returnTo && !selected) root.current?.querySelector<HTMLElement>(`tr[data-cell="${returnTo}"]`)?.focus();
  }, [returnTo, selected]);
  const onKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (tab === "curve" && selected) rangeKey(event, RANGES, (next) => setSt({ range: next }));
  };
  const spreads = data?.spreads ?? [];
  return <div ref={root} className="wm wm-pin wm-gc" onKeyDown={onKey}>
    <div className="wm-top">
      <Seg label="GC view" value={tab} options={TABS} onChange={(next) => setSt({ tab: next })} />
      {tab === "curve" && spreads.length > 0 && <span className="wm-chips">
        {spreads.map((row) => <span key={row.id} title={`${row.definition} · 1D change in bp`}>{row.label} <b>{fmt(row.value_bp, 0)}</b> <Change value={row.change_1d_bp} /></span>)}
      </span>}
    </div>
    {tab === "auctions" ? <Auctions />
      : curve.isLoading ? <Loading what="the Treasury curve" />
      : curve.isError || !data ? <Failure what="The Treasury curve" error={curve.error} onRetry={() => void curve.refetch()} />
      : <>
        <StateLine provenance={data.provenance} />
        {data.curves.length > 0 && (selected
          ? <HistoryChart series={selected} range={range} height={chartHeight} onRange={(next) => setSt({ range: next })} onBack={() => { setReturnTo(selected); setSt({ sel: "" }); }} />
          : <CurveChart data={data} height={chartHeight} />)}
        {data.tenors.length > 0 && <TenorTable data={data} selected={selected} onSelect={(series) => setSt({ sel: series })} />}
        <MarketFooter provenance={data.provenance} units="% · bp" extra={data.curves.length
          ? <span title="1W, 1M and 1Y use the nearest observation on or before that date">vs {data.curves.filter((c) => c.label !== "Today").map((c) => `${c.label} ${c.date}`).join(", ")}</span> : undefined} />
      </>}
  </div>;
}

