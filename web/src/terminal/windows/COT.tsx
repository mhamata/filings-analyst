// COT · Futures positioning. One contract group at a time (rates, FX, equity
// index, energy, metals, grains): the net position in thousand contracts,
// its weekly change and its 3-year percentile (share of open interest when
// the window is wide; full numbers in each row's tooltip). Arrow keys
// move through the contracts; Enter or a click charts the weekly net (keys
// Y 5 X). Source: CFTC Commitments of Traders, futures only: Legacy
// non-commercial traders for financial contracts, Disaggregated managed
// money for commodities (the footer names which).
import { useEffect, useRef, useState, type KeyboardEvent } from "react";

import { useCot, useCotHistory, type CotOut, type CotRow, type MarketRange } from "../../api/markets";
import { useWindowScope } from "../WindowScope";
import { Change, LineChart, MarketFooter, RangeSeg, StateLine, dateX, dayLabel, fmt, moveFocus, rangeKey, timeLabel } from "./marketKit";
import { Failure, Loading, Seg, useBoxSize } from "./waKit";

const RANGES: readonly MarketRange[] = ["1Y", "5Y", "MAX"];
const GROUPS = [["rates", "Rates"], ["fx", "FX"], ["equity", "Equity"], ["energy", "Energy"], ["metals", "Metals"], ["grains", "Grains"]] as const;
type GroupId = (typeof GROUPS)[number][0];
const REPORT: Readonly<Record<CotRow["category"], string>> = {
  "non-commercial": "Legacy report: non-commercial traders", "managed money": "Disaggregated report: managed money",
};
const PCT_TITLE = "3-year percentile: share of the weekly readings in the three years to the report date, that week included, at or below this week's net";
const RELEASE_TITLE = "Positions as of Tuesday; the CFTC publishes them on Friday at 3:30 pm ET";
// % OI joins the table once the window has room for a fifth column.
const WIDE = 400;
const text = (value: unknown) => (typeof value === "string" ? value : "");
const thousands = (value: number | null | undefined) => (value === null || value === undefined ? value : value / 1000);
/** Chart axis and readout: −896K, −1.2M (the axis has about seven characters of room). */
export const contractsShort = (value: number) =>
  Math.abs(value) >= 999_500 ? `${fmt(value / 1e6, 1)}M` : `${fmt(value / 1000, 0)}K`;

function Percentile({ row }: { row: CotRow }) {
  if (row.percentile_3y === null || row.percentile_3y === undefined) return <span className="wm-muted" title="Fewer than three years of reports">—</span>;
  return <span className="wm-pct" title={`${row.percentile_3y}th percentile of ${row.weeks_3y} weekly readings · 3-year range ${fmt(row.low_3y, 0)} to ${fmt(row.high_3y, 0)}`}>
    <i aria-hidden="true"><b style={{ width: `${row.percentile_3y}%` }} /></i>{row.percentile_3y}
  </span>;
}

function Positions({ data, label, wide, onOpen }: { data: CotOut; label: string; wide: boolean; onOpen: (code: string) => void }) {
  const first = data.rows.find((row) => row.net !== null && row.net !== undefined)?.code;
  const onKey = (event: KeyboardEvent<HTMLTableSectionElement>) => {
    if (moveFocus(event, 0)) return;
    const code = (document.activeElement as HTMLElement | null)?.dataset.cell;
    if ((event.key === "Enter" || event.key === " ") && code) { event.preventDefault(); onOpen(code); }
  };
  return <div className="wm-tw">
    <table className="wm-t" role="grid" aria-label={`${label} futures, net positions in thousand contracts`}>
      <thead><tr><th scope="col">Contract</th>
        <th scope="col" title="Reported long minus reported short, thousand contracts (spreading excluded)">Net K</th>
        <th scope="col" title="Change in net vs the prior weekly report, thousand contracts">Δ1W K</th>
        {wide && <th scope="col" title="Net as a share of total open interest, percent">% OI</th>}
        <th scope="col" title={PCT_TITLE}>3Y %ile</th></tr></thead>
      <tbody onKeyDown={onKey}>
        {data.rows.map((row) => {
          const off = row.net === null || row.net === undefined;
          return <tr key={row.code} data-cell={row.code} data-skip={off ? "" : undefined} tabIndex={row.code === first ? 0 : -1}
            title={off ? `${row.market}: no report in the answer` : `${row.market} · net ${fmt(row.net, 0)} (${fmt(row.net_pct_oi, 1)}% of open interest) · long ${fmt(row.long, 0)} · short ${fmt(row.short, 0)} · open interest ${fmt(row.open_interest, 0)} · ${row.report_date}`}
            onClick={() => { if (!off) onOpen(row.code); }}>
            <td>{row.label}</td><td>{fmt(thousands(row.net), 1)}</td><td><Change value={thousands(row.change_1w)} decimals={1} /></td>
            {wide && <td>{fmt(row.net_pct_oi, 1)}</td>}<td><Percentile row={row} /></td>
          </tr>;
        })}
      </tbody>
    </table>
  </div>;
}

function NetChart({ row, range, height, onRange, onBack, takeFocus }: {
  row: CotRow; range: MarketRange; height: number; onRange: (range: MarketRange) => void; onBack: () => void; takeFocus: boolean;
}) {
  const history = useCotHistory(row.code, range);
  const back = useRef<HTMLButtonElement>(null);
  // Opened from the keyboard, the row itself is gone: keep focus in the window.
  useEffect(() => { if (takeFocus) back.current?.focus(); }, [takeFocus]);
  const data = history.data;
  const points = data?.points.map((point) => ({ x: dateX(point.date), y: point.value })) ?? [];
  const spanDays = points.length > 1 ? (points[points.length - 1].x - points[0].x) / 86_400_000 : 0;
  return <>
    <div className="wm-top">
      <span className="wa-row"><b>{row.label}</b><span className="wm-muted">net {row.category}</span>
        <button ref={back} type="button" className="wa-btn" onClick={onBack} aria-label="Back to the positions">Back</button></span>
      <RangeSeg value={range} options={RANGES} onChange={onRange} />
    </div>
    {history.isLoading ? <Loading what={`${row.label} positions`} />
      : history.isError || !data ? <Failure what={`${row.label} positions`} error={history.error} onRetry={() => void history.refetch()} />
      : <>
        <StateLine provenance={data.provenance} />
        {data.provenance.availability !== "unavailable" && <LineChart height={height} xKind="time" formatX={timeLabel(spanDays)} formatHover={dayLabel}
          formatY={contractsShort} label={`${row.label} net ${row.category} position, contracts, ${range}`}
          series={[{ id: row.code, label: row.label, color: "var(--accent)", width: 1.75, points }]} />}
        <MarketFooter provenance={data.provenance} units="contracts" extra={<span title={`${REPORT[row.category]}. ${RELEASE_TITLE}`}>{data.sampling}</span>} />
      </>}
  </>;
}

export function COTWindow() {
  const { st, setSt } = useWindowScope();
  const group: GroupId = GROUPS.find(([id]) => id === st.group)?.[0] ?? "rates";
  const label = GROUPS.find(([id]) => id === group)?.[1] ?? "Rates";
  const cot = useCot(group);
  const data = cot.data;
  const range = (RANGES as readonly string[]).includes(text(st.range)) ? text(st.range) as MarketRange : "5Y";
  const open = data?.rows.find((row) => row.code === text(st.contract) && row.net !== null && row.net !== undefined) ?? null;
  const root = useRef<HTMLDivElement>(null);
  const { width, height } = useBoxSize(root);
  // Focus follows a user's open or close, never a restored layout's state.
  const [moved, setMoved] = useState<"chart" | string | null>(null);
  useEffect(() => {
    if (moved && moved !== "chart") root.current?.querySelector<HTMLElement>(`tr[data-cell="${moved}"]`)?.focus();
  }, [moved, open]);
  const category = data?.groups.find((item) => item.id === group)?.category;
  return <div ref={root} className="wm wm-pin wm-cot" onKeyDown={(event) => { if (open) rangeKey(event, RANGES, (next) => setSt({ range: next })); }}>
    {open ? <NetChart row={open} range={range} height={Math.round(Math.min(240, Math.max(90, height - 92)))} takeFocus={moved === "chart"}
      onRange={(next) => setSt({ range: next })} onBack={() => { setMoved(open.code); setSt({ contract: "" }); }} />
      : <>
        <div className="wm-top">
          <Seg label="COT group" value={group} options={GROUPS} onChange={(next) => setSt({ group: next, contract: "" })} />
        </div>
        {cot.isLoading ? <Loading what={`${label} positioning`} />
          : cot.isError || !data ? <Failure what={`${label} positioning`} error={cot.error} onRetry={() => void cot.refetch()} />
          : <>
            <StateLine provenance={data.provenance} />
            {data.rows.length > 0 && <Positions data={data} label={label} wide={width >= WIDE}
              onOpen={(code) => { setMoved("chart"); setSt({ contract: code }); }} />}
            <MarketFooter provenance={data.provenance} units="K contracts · %ile"
              extra={category ? <span title={`${REPORT[category]}. ${RELEASE_TITLE}`}>{category}</span> : undefined} />
          </>}
      </>}
  </div>;
}
