// ECST · Rates & macro. One tile per series: last value, change, a one-year
// sparkline and the observation date; Enter or a click opens its chart
// (keys Y 5 X for 1Y, 5Y, MAX). Each tile names its publisher: NY Fed
// (EFFR, target range, SOFR), the Federal Reserve Board (prime, M2) and BLS
// (CPI, core CPI, unemployment, payrolls). FRED is not used (its terms bar
// commercial use without consent); the publishers' notices sit in the footer.
import { useEffect, useRef, useState, type KeyboardEvent } from "react";

import { useRateHistory, useRates, type MarketRange, type RateTile } from "../../api/markets";
import { useWindowScope } from "../WindowScope";
import { Change, LineChart, MarketFooter, RangeSeg, StateLine, dateX, dayLabel, fmt, moveFocus, rangeKey, timeLabel } from "./marketKit";
import { Failure, Loading, Spark } from "./waKit";

const RANGES: readonly MarketRange[] = ["1Y", "5Y", "MAX"];
const text = (value: unknown) => (typeof value === "string" ? value : "");

function valueText(tile: RateTile): string {
  const decimals = tile.units === "K" ? 0 : tile.id === "m2" || tile.id.includes("cpi") || tile.id === "unemployment" ? 1 : 2;
  if (tile.value_low !== null && tile.value_low !== undefined) return `${fmt(tile.value_low, decimals)}–${fmt(tile.value, decimals)}`;
  return tile.units === "K" && tile.value !== null && tile.value !== undefined && tile.value > 0 ? `+${fmt(tile.value, 0)}` : fmt(tile.value, decimals);
}

function Tile({ tile, focusable, onOpen }: { tile: RateTile; focusable: boolean; onOpen: (id: string) => void }) {
  const off = tile.availability === "unavailable";
  const title = `${tile.definition}\n${tile.publisher} · ${tile.series}${tile.change_basis ? ` · change ${tile.change_basis}` : ""}${tile.message ? `\n${tile.message}` : ""}`;
  const unit = tile.units === "K" ? "K" : "%";
  return <button type="button" className={`wm-tile${off ? " wm-off" : ""}${tile.stale ? " wm-stale" : ""}`} data-cell={tile.id}
    tabIndex={focusable ? 0 : -1} title={title} aria-disabled={off || undefined} onClick={() => { if (!off) onOpen(tile.id); }}>
    <span className="lbl">{tile.label}</span>
    {off ? <span className="d wm-wide">{tile.message}</span> : <>
      <span className="d" title={`${tile.publisher} · ${tile.series}`}>{tile.period}{tile.preliminary ? " p" : ""}{tile.stale ? " · stale" : ""}</span>
      <span className="v">{valueText(tile)}<small>{unit}</small></span>
      <span className="c">{tile.id === "payrolls"
        ? <span className="wm-muted" title={tile.change_basis}>prev {tile.change !== null && tile.change !== undefined && tile.change > 0 ? "+" : ""}{fmt(tile.change, 0)}K</span>
        : <Change value={tile.change} decimals={tile.change_units === "pp" ? 1 : 0} unit={tile.change_units === "pp" ? "pp" : "bp"} title={tile.change_basis} />}
        <Spark values={tile.spark} label={`${tile.label}, past year`} width={44} height={16} /></span>
    </>}
  </button>;
}

function TileChart({ tile, range, onRange, onBack, takeFocus }: {
  tile: RateTile; range: MarketRange; onRange: (range: MarketRange) => void; onBack: () => void; takeFocus: boolean;
}) {
  const history = useRateHistory(tile.id, range);
  const box = useRef<HTMLDivElement>(null);
  const back = useRef<HTMLButtonElement>(null);
  // Opened from the keyboard, the tile itself is gone: keep focus in the window.
  useEffect(() => { if (takeFocus) back.current?.focus(); }, [takeFocus]);
  const data = history.data;
  const points = data?.points.map((point) => ({ x: dateX(point.date), y: point.value })) ?? [];
  const spanDays = points.length > 1 ? (points[points.length - 1].x - points[0].x) / 86_400_000 : 0;
  const decimals = tile.units === "K" ? 0 : tile.change_units === "pp" ? 1 : 2;
  return <div ref={box} className="wm">
    <div className="wm-top">
      <span className="wa-row"><b>{tile.label}</b><span className="wm-muted">{tile.publisher} · {tile.series}</span>
        <button ref={back} type="button" className="wa-btn" onClick={onBack}>Tiles</button></span>
      <RangeSeg value={range} options={RANGES} onChange={onRange} />
    </div>
    {history.isLoading ? <Loading what={`${tile.label} history`} />
      : history.isError || !data ? <Failure what={`${tile.label} history`} error={history.error} onRetry={() => void history.refetch()} />
      : <>
        <StateLine provenance={data.provenance} />
        {data.provenance.availability !== "unavailable" && <LineChart height={210} xKind="time" formatX={timeLabel(spanDays)} formatHover={dayLabel}
          formatY={(y) => fmt(y, decimals)} label={`${tile.label} history, ${range}`}
          series={[{ id: tile.id, label: tile.label, color: "var(--accent)", width: 1.75, points }]} />}
        <MarketFooter provenance={data.provenance} units={data.units === "K" ? "thousands" : "%"}
          extra={data.sampling ?? undefined} />
      </>}
  </div>;
}

export function ECSTWindow() {
  const { st, setSt } = useWindowScope();
  const rates = useRates();
  const data = rates.data;
  const range = (RANGES as readonly string[]).includes(text(st.range)) ? text(st.range) as MarketRange : "5Y";
  const open = data?.tiles.find((tile) => tile.id === text(st.tile) && tile.availability !== "unavailable") ?? null;
  const grid = useRef<HTMLDivElement>(null);
  // Focus follows a user's open or close, never a restored layout's state.
  const [moved, setMoved] = useState<"chart" | string | null>(null);
  useEffect(() => {
    if (moved && moved !== "chart") grid.current?.querySelector<HTMLElement>(`[data-cell="${moved}"]`)?.focus();
  }, [moved, open]);
  const onGridKey = (event: KeyboardEvent<HTMLDivElement>) => {
    // The grid wraps with the window's width; count its laid-out columns.
    const columns = grid.current ? getComputedStyle(grid.current).gridTemplateColumns.split(" ").filter(Boolean).length || 1 : 1;
    moveFocus(event, columns);
  };
  if (rates.isLoading) return <div className="wm"><Loading what="rates and macro tiles" /></div>;
  if (rates.isError || !data) return <div className="wm"><Failure what="Rates and macro tiles" error={rates.error} onRetry={() => void rates.refetch()} /></div>;
  if (open) {
    return <div className="wm" onKeyDown={(event) => rangeKey(event, RANGES, (next) => setSt({ range: next }))}>
      <TileChart tile={open} range={range} onRange={(next) => setSt({ range: next })} takeFocus={moved === "chart"}
        onBack={() => { setMoved(open.id); setSt({ tile: "" }); }} />
    </div>;
  }
  const first = data.tiles.find((tile) => tile.availability !== "unavailable")?.id;
  return <div className="wm wm-ecst">
    <StateLine provenance={data.provenance} />
    <div ref={grid} className="wm-tiles" role="group" aria-label="Rates and macro tiles" onKeyDown={onGridKey}>
      {data.tiles.map((tile) => <Tile key={tile.id} tile={tile} focusable={tile.id === first} onOpen={(id) => { setMoved("chart"); setSt({ tile: id }); }} />)}
    </div>
    <MarketFooter provenance={data.provenance} units="% · bp · pp · K" extra={<span title="p = preliminary">latest per tile</span>} />
  </div>;
}
