// NRG · Energy. U.S. commercial crude, gasoline and distillate stocks and
// crude production for the latest EIA week: level, weekly change, the gap to
// the 5-year average and where the week sits in its 5-year range (the same
// week in each of the five prior years). Arrow keys move through the rows;
// Enter or a click charts the series against that range (keys Y 5 X).
// Source: EIA Weekly Petroleum Status Report, cited with its release date.
// Spot prices are not shown: EIA sources them from Refinitiv (gate G25).
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

import { useEnergy, useEnergyHistory, type EnergyOut, type EnergyRow, type MarketRange } from "../../api/markets";
import { useWindowScope } from "../WindowScope";
import {
  Change, LineChart, MarketFooter, RangeSeg, StateLine, dateX, dayLabel, fmt, moveFocus, rangeKey, signed, timeLabel, type ChartSeries,
} from "./marketKit";
import { Failure, Loading, useBoxSize } from "./waKit";

const RANGES: readonly MarketRange[] = ["1Y", "5Y", "MAX"];
const GROUP_LABEL: Readonly<Record<EnergyRow["kind"], string>> = { stocks: "Stocks, M bbl", production: "Production, K b/d" };
const text = (value: unknown) => (typeof value === "string" ? value : "");
const decimals = (row: Pick<EnergyRow, "kind">) => (row.kind === "stocks" ? 1 : 0);

/** Where this week sits in its 5-year range: track low to high, a tick at the average, a dot for this week. */
function RangeBar({ row }: { row: EnergyRow }) {
  const { value, low_5y: low, high_5y: high, avg_5y: avg } = row;
  if ([value, low, high, avg].some((item) => item === null || item === undefined)) {
    return <span className="wm-muted" title="Fewer than five prior years of this week">—</span>;
  }
  const lo = Math.min(low!, value!), hi = Math.max(high!, value!);
  const x = (v: number) => (hi === lo ? 24 : 3 + (v - lo) / (hi - lo) * 42);
  const places = decimals(row);
  const summary = `5-year range ${row.range_years}, same week: low ${fmt(low, places)}, average ${fmt(avg, places)}, high ${fmt(high, places)}; this week ${fmt(value, places)}`;
  return <svg className="wm-band" width={48} height={12} role="img" aria-label={summary}>
    <title>{summary}</title>
    <line x1={x(low!)} x2={x(high!)} y1={6} y2={6} className="wm-band-track" />
    <line x1={x(avg!)} x2={x(avg!)} y1={2} y2={10} className="wm-band-avg" />
    <circle cx={x(value!)} cy={6} r={2.75} className="wm-band-now" />
  </svg>;
}

function Stocks({ data, onOpen }: { data: EnergyOut; onOpen: (id: string) => void }) {
  const first = data.rows.find((row) => row.value !== null && row.value !== undefined)?.id;
  const onKey = (event: KeyboardEvent<HTMLTableSectionElement>) => {
    if (moveFocus(event, 0)) return;
    const id = (document.activeElement as HTMLElement | null)?.dataset.cell;
    if ((event.key === "Enter" || event.key === " ") && id) { event.preventDefault(); onOpen(id); }
  };
  return <div className="wm-tw">
    <table className="wm-t" role="grid" aria-label="U.S. petroleum stocks and crude production">
      <thead><tr><th scope="col">Series</th>
        <th scope="col" title="Latest week; stocks in million barrels, production in thousand barrels per day">Level</th>
        <th scope="col" title="Change vs the prior week, in the row's units">Δ1W</th>
        <th scope="col" title="Gap to the 5-year average of the same week, percent">vs 5Y %</th>
        <th scope="col" title="5-year range of the same week (five prior years): bar from low to high, tick at the average, dot at this week">5Y range</th></tr></thead>
      <tbody onKeyDown={onKey}>
        {data.rows.map((row, index) => {
          const off = row.value === null || row.value === undefined;
          const places = decimals(row);
          return <Line key={row.id} groupBefore={index === 0 || data.rows[index - 1].kind !== row.kind ? GROUP_LABEL[row.kind] : null}>
            <tr data-cell={row.id} data-skip={off ? "" : undefined} tabIndex={row.id === first ? 0 : -1}
              title={`${row.definition} · EIA ${row.series}${row.week_ending ? ` · week ending ${row.week_ending}` : ""}`}
              onClick={() => { if (!off) onOpen(row.id); }}>
              <td>{row.label}</td><td>{fmt(row.value, places)}</td><td><Change value={row.change_1w} decimals={places} /></td>
              <td title={row.avg_5y === null || row.avg_5y === undefined ? undefined : `5-year average ${fmt(row.avg_5y, places)} (${row.range_years})`}>{signed(row.vs_avg_pct, 1)}</td>
              <td><RangeBar row={row} /></td>
            </tr>
          </Line>;
        })}
      </tbody>
    </table>
  </div>;
}

function Line({ groupBefore, children }: { groupBefore: string | null; children: ReactNode }) {
  return <>
    {groupBefore && <tr className="wm-group" aria-hidden="true"><td colSpan={5}>{groupBefore}</td></tr>}
    {children}
  </>;
}

function BandChart({ row, range, height, onRange, onBack, takeFocus }: {
  row: EnergyRow; range: MarketRange; height: number; onRange: (range: MarketRange) => void; onBack: () => void; takeFocus: boolean;
}) {
  const history = useEnergyHistory(row.id, range);
  const back = useRef<HTMLButtonElement>(null);
  // Opened from the keyboard, the row itself is gone: keep focus in the window.
  useEffect(() => { if (takeFocus) back.current?.focus(); }, [takeFocus]);
  const data = history.data;
  const points = data?.points ?? [];
  const line = (pick: (point: (typeof points)[number]) => number | null | undefined) =>
    points.flatMap((point) => { const y = pick(point); return y === null || y === undefined ? [] : [{ x: dateX(point.date), y }]; });
  const series: ChartSeries[] = [
    { id: "value", label: row.label, color: "var(--accent)", width: 1.75, points: line((point) => point.value) },
    { id: "avg", label: "5Y avg", color: "var(--fg-2)", dash: "1.5 3", width: 1.25, points: line((point) => point.avg) },
    { id: "high", label: "5Y high", color: "var(--muted)", dash: "4 3", width: 1, points: line((point) => point.high) },
    { id: "low", label: "5Y low", color: "var(--muted)", dash: "4 3", width: 1, points: line((point) => point.low) },
  ];
  const first = series[0].points;
  const spanDays = first.length > 1 ? (first[first.length - 1].x - first[0].x) / 86_400_000 : 0;
  const places = decimals(row);
  return <>
    <div className="wm-top">
      <span className="wa-row"><b>{row.label}</b><span className="wm-muted">{row.units} · EIA {row.series}</span>
        <button ref={back} type="button" className="wa-btn" onClick={onBack} aria-label="Back to the energy table">Back</button></span>
      <RangeSeg value={range} options={RANGES} onChange={onRange} />
    </div>
    {history.isLoading ? <Loading what={`${row.label} history`} />
      : history.isError || !data ? <Failure what={`${row.label} history`} error={history.error} onRetry={() => void history.refetch()} />
      : <>
        <StateLine provenance={data.provenance} />
        {data.provenance.availability !== "unavailable" && <LineChart height={height} xKind="time" formatX={timeLabel(spanDays)} formatHover={dayLabel}
          formatY={(y) => fmt(y, places)} label={`${row.label}, ${row.units}, ${range}, against its 5-year range`} series={series} />}
        <MarketFooter provenance={data.provenance} units={row.units}
          extra={<span title="Band: the same week in each of the five prior years">5Y band, same week</span>} />
      </>}
  </>;
}

export function NRGWindow() {
  const { st, setSt } = useWindowScope();
  const energy = useEnergy();
  const data = energy.data;
  const range = (RANGES as readonly string[]).includes(text(st.range)) ? text(st.range) as MarketRange : "1Y";
  const open = data?.rows.find((row) => row.id === text(st.series) && row.value !== null && row.value !== undefined) ?? null;
  const root = useRef<HTMLDivElement>(null);
  const { height } = useBoxSize(root);
  // Focus follows a user's open or close, never a restored layout's state.
  const [moved, setMoved] = useState<"chart" | string | null>(null);
  useEffect(() => {
    if (moved && moved !== "chart") root.current?.querySelector<HTMLElement>(`tr[data-cell="${moved}"]`)?.focus();
  }, [moved, open]);
  return <div ref={root} className="wm wm-pin wm-nrg" onKeyDown={(event) => { if (open) rangeKey(event, RANGES, (next) => setSt({ range: next })); }}>
    {open ? <BandChart row={open} range={range} height={Math.round(Math.min(240, Math.max(90, height - 92)))} takeFocus={moved === "chart"}
      onRange={(next) => setSt({ range: next })} onBack={() => { setMoved(open.id); setSt({ series: "" }); }} />
      : energy.isLoading ? <Loading what="EIA petroleum data" />
      : energy.isError || !data ? <Failure what="EIA petroleum data" error={energy.error} onRetry={() => void energy.refetch()} />
      : <>
        {data.week_ending && <div className="wm-top"><span className="wm-chips">
          <span title="EIA weeks end on Friday">week ending <b>{data.week_ending}</b></span>
        </span></div>}
        <StateLine provenance={data.provenance} />
        {data.rows.length > 0 && <Stocks data={data} onOpen={(id) => { setMoved("chart"); setSt({ series: id }); }} />}
        <MarketFooter provenance={data.provenance} units="M bbl · K b/d · %"
          extra={data.release_date ? <span title="EIA asks for its publication date with every citation">released {data.release_date}</span> : undefined} />
      </>}
  </div>;
}
