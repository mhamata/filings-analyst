// FXC · FX cross rates. An 8 × 8 grid of daily reference rates (units of the
// column currency per one row currency) with Rate, 1D % and 1M % views
// (keys R D M), and the selected pair's history below (keys 1 3 Y 5 X).
// Arrow keys move through the grid; Enter charts a pair. Source: the ECB's
// euro reference rates; crosses without the euro are derived (tooltip).
import { useRef, type KeyboardEvent } from "react";

import { useFx, useFxHistory, type FxCell, type FxOut, type MarketRange } from "../../api/markets";
import { useWindowScope } from "../WindowScope";
import { Change, LineChart, MarketFooter, RangeSeg, StateLine, dateX, dayLabel, moveFocus, rangeKey, timeLabel } from "./marketKit";
import { Failure, Loading, Seg, useBoxSize } from "./waKit";

const RANGES: readonly MarketRange[] = ["1M", "3M", "1Y", "5Y", "MAX"];
const VIEWS = [["rate", "Rate"], ["d1", "1D %"], ["m1", "1M %"]] as const;
type View = (typeof VIEWS)[number][0];
const VIEW_KEYS: Readonly<Record<string, View>> = { r: "rate", d: "d1", m: "m1" };
const text = (value: unknown) => (typeof value === "string" ? value : "");

/** Rates in at most seven characters: 157.98, 23.610, 1.1208, 0.8922, 0.00633. */
export function fxRate(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  if (value >= 100) return value.toFixed(2);
  if (value >= 10) return value.toFixed(3);
  if (value >= 0.1) return value.toFixed(4);
  return value.toFixed(5);
}

function Cell({ cell, view, selected, focusable, onPick }: { cell: FxCell; view: View; selected: boolean; focusable: boolean; onPick: (pair: string) => void }) {
  const pair = `${cell.base}${cell.quote}`;
  if (cell.base === cell.quote) return <td className="wm-diag" data-cell={pair} data-skip="" tabIndex={-1} role="gridcell">—</td>;
  const derived = cell.base !== "EUR" && cell.quote !== "EUR";
  const title = `${cell.quote} per 1 ${cell.base}: ${fxRate(cell.rate)}${derived ? " (derived from ECB euro rates)" : " (ECB euro rate)"} · 1D ${cell.change_1d_pct ?? "—"}% · 1M ${cell.change_1m_pct ?? "—"}%`;
  return <td data-cell={pair} tabIndex={focusable ? 0 : -1} role="gridcell" aria-selected={selected} title={title} onClick={() => onPick(pair)}>
    {view === "rate" ? fxRate(cell.rate) : <Change value={view === "d1" ? cell.change_1d_pct : cell.change_1m_pct} decimals={2} />}
  </td>;
}

function Grid({ data, view, pair, onPick }: { data: FxOut; view: View; pair: string; onPick: (pair: string) => void }) {
  const byPair = new Map(data.cells.map((cell) => [`${cell.base}${cell.quote}`, cell]));
  const onKey = (event: KeyboardEvent<HTMLTableSectionElement>) => {
    if (moveFocus(event, data.currencies.length)) return;
    const key = (document.activeElement as HTMLElement | null)?.dataset.cell;
    if ((event.key === "Enter" || event.key === " ") && key && key.slice(0, 3) !== key.slice(3)) { event.preventDefault(); onPick(key); }
  };
  return <div className="wm-fxgrid">
    <table className="wm-fx" role="grid" aria-label={`Cross rates, units of the column currency per one row currency, ${VIEWS.find(([id]) => id === view)?.[1]}`}>
      <thead><tr><th scope="col"><span className="wm-muted" title="Row currency = 1 unit">1 ×</span></th>
        {data.currencies.map((code) => <th key={code} scope="col">{code}</th>)}</tr></thead>
      <tbody onKeyDown={onKey}>
        {data.currencies.map((base) => <tr key={base}><th scope="row">{base}</th>
          {data.currencies.map((quote) => {
            const cell = byPair.get(`${base}${quote}`);
            return cell ? <Cell key={quote} cell={cell} view={view} selected={`${base}${quote}` === pair} focusable={`${base}${quote}` === pair} onPick={onPick} />
              : <td key={quote} role="gridcell">—</td>;
          })}</tr>)}
      </tbody>
    </table>
  </div>;
}

function PairChart({ pair, range, height, onRange }: { pair: string; range: MarketRange; height: number; onRange: (range: MarketRange) => void }) {
  const history = useFxHistory([pair.slice(0, 3), pair.slice(3)], range);
  const data = history.data;
  const points = data?.points.map((point) => ({ x: dateX(point.date), y: point.value })) ?? [];
  const spanDays = points.length > 1 ? (points[points.length - 1].x - points[0].x) / 86_400_000 : 0;
  return <>
    <div className="wm-top">
      <span className="wa-row"><b className="mono">{pair.slice(0, 3)}/{pair.slice(3)}</b><span className="wm-muted">{pair.slice(3)} per {pair.slice(0, 3)}</span></span>
      <RangeSeg value={range} options={RANGES} onChange={onRange} />
    </div>
    {history.isLoading ? <Loading what={`${pair} history`} />
      : history.isError || !data ? <Failure what={`${pair} history`} error={history.error} onRetry={() => void history.refetch()} />
      : data.provenance.availability === "unavailable" ? <StateLine provenance={data.provenance} />
      : <>
        <StateLine provenance={data.provenance} />
        <LineChart height={height} xKind="time" formatX={timeLabel(spanDays)} formatHover={dayLabel} formatY={fxRate}
          label={`${pair.slice(0, 3)}/${pair.slice(3)} history, ${range}`} series={[{ id: pair, label: pair, color: "var(--accent)", width: 1.75, points }]} />
        {data.sampling ? <p className="wm-line wm-muted">{data.sampling}</p> : null}
      </>}
  </>;
}

export function FXCWindow() {
  const { st, setSt } = useWindowScope();
  const fx = useFx();
  const root = useRef<HTMLDivElement>(null);
  const { height } = useBoxSize(root);
  const view: View = VIEWS.some(([id]) => id === st.view) ? st.view as View : "rate";
  const range = (RANGES as readonly string[]).includes(text(st.range)) ? text(st.range) as MarketRange : "1Y";
  const requested = text(st.pair);
  const pair = /^[A-Z]{6}$/.test(requested) && requested.slice(0, 3) !== requested.slice(3) ? requested : "EURUSD";
  const data = fx.data;
  const onKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (rangeKey(event, RANGES, (next) => setSt({ range: next }))) return;
    const next = VIEW_KEYS[event.key.toLowerCase()];
    const target = event.target as HTMLElement;
    if (next && !event.altKey && !event.ctrlKey && !event.metaKey && !["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) {
      event.preventDefault();
      setSt({ view: next });
    }
  };
  return <div ref={root} className="wm wm-pin wm-fxc" onKeyDown={onKey}>
    <div className="wm-top">
      <Seg label="FXC view" value={view} options={VIEWS} onChange={(next) => setSt({ view: next })} />
      <span className="wm-chips"><span title="ECB euro foreign exchange reference rates, published around 16:00 CET">daily reference rates{data?.date ? <> · <b>{data.date}</b></> : null}</span></span>
    </div>
    {fx.isLoading ? <Loading what="FX cross rates" />
      : fx.isError || !data ? <Failure what="FX cross rates" error={fx.error} onRetry={() => void fx.refetch()} />
      : <>
        <StateLine provenance={data.provenance} />
        {data.cells.length > 0 && <Grid data={data} view={view} pair={pair} onPick={(next) => setSt({ pair: next })} />}
        {data.cells.length > 0 && <PairChart pair={pair} range={range} height={Math.round(Math.min(220, Math.max(80, height - 395)))}
          onRange={(next) => setSt({ range: next })} />}
        <MarketFooter provenance={data.provenance} units="quote per base · %"
          extra={<span title="The ECB publishes these rates free of charge; they are for information only, not for transactions">free from the ECB · information only</span>} />
      </>}
  </div>;
}
