// G · Price chart (prototype R.G) on /api/market/{t}/bars, drawn by the
// classic PriceChart at the window's measured size, so it redraws whenever
// the window is resized, tiled or maximized. Ranges 1D 5D 1M 6M 1Y come from
// st.range. Markers are the filings the bars endpoint returns (10-K, 10-Q,
// earnings 8-K, Form 4); a marker opens its filing in CF. Prices are delayed,
// display-only context. There is no options feed, so no implied-move band.
import { useRef, useState } from "react";

import { PriceChart } from "../../features/charts/PriceChart";
import { defaultInterval, safeSource, type ChartRange } from "../../features/charts/models";
import { eventDate, type ChartEvent } from "../../features/charts/insiderMarkers";
import { useCharts } from "../../features/charts/useCharts";
import { useWindowScope } from "../WindowScope";
import { openTargetInTerminal } from "./openSource";
import { Empty, Failure, Loading, NotAvailable, Seg, stamp, useBoxSize } from "./waKit";

const RANGES = [["1D", "1D"], ["5D", "5D"], ["1M", "1M"], ["6M", "6M"], ["1Y", "1Y"]] as const;
type GRange = (typeof RANGES)[number][0];
export const IMPLIED_MOVE = "options data not in sources";

export function GWindow() {
  const { issuer, st, setSt } = useWindowScope();
  const range: GRange = RANGES.some(([key]) => key === st.range) ? st.range as GRange : "1M";
  const interval = defaultInterval(range as ChartRange);
  const query = useCharts(issuer, range as ChartRange, interval, "splits");
  const plot = useRef<HTMLDivElement>(null);
  const size = useBoxSize(plot);
  const [marker, setMarker] = useState<ChartEvent | null>(null);
  const data = !query.isError && !query.isLoading && query.data?.availability !== "unavailable" ? query.data : undefined;
  // Volume gets its own panel only when the window is tall enough to keep the
  // price panel readable; the readout and bar inspector scroll below.
  const showVolume = size.height >= 330;
  const priceHeight = Math.max(90, size.height - (showVolume ? 184 : 72) - 64);
  const source = safeSource(data?.source_url ?? null);
  return <div className="wa wa-g">
    <div className="wa-toolbar">
      <Seg label="Chart range" value={range} options={RANGES} onChange={(value) => { setMarker(null); setSt({ range: value }); }} />
      <span className="wa-note">{data ? `${data.is_synthetic ? "DEMO · SYNTHETIC OHLCV" : data.source} · ${data.currency ?? "currency unknown"} · split-adjusted` : "Delayed prices · display only"}</span>
    </div>
    <NotAvailable what="Implied-move band" reason={IMPLIED_MOVE} />
    <div ref={plot} className="wa-g-plot">
      {query.isLoading ? <Loading what={`${issuer} price bars`} />
        : query.isError ? <Failure what={`${issuer} price history`} error={query.error} onRetry={() => void query.refetch()} />
        : query.data?.availability === "unavailable" ? <Empty title="Price history is unavailable.">{query.data.message}</Empty>
        : !data ? <Loading what="the workspace data mode" />
        : !data.bars.length ? <Empty title={`No complete price bars for ${issuer} in this range.`}>{data.message}</Empty>
        : <PriceChart data={data} compact style="area" indicators={showVolume ? ["volume"] : []} crosshair logarithmic={false}
            markers={data.markers} onMarker={setMarker} width={size.width || undefined} priceHeight={size.width ? priceHeight : undefined} />}
    </div>
    {data && <p className="wa-note">{data.as_of ? `Last bar starts ${stamp(data.as_of)} · ` : ""}checked {stamp(data.retrieved_at)}{source ? <> · <a href={source} target="_blank" rel="noopener noreferrer">price source ↗</a></> : null}{data.availability === "degraded" ? ` · ${data.message}` : ""} · {data.marker_message}</p>}
    {marker && <div className="wa-card" role="region" aria-label="Selected filing marker">
      <span><b>{marker.title}</b> · {eventDate(marker)} · <span className="mono">{marker.accession}</span></span>
      <div className="wa-row">
        {marker.can_read ? <button type="button" className="wa-btn" onClick={() => openTargetInTerminal({ ticker: issuer, accession: marker.accession, form: marker.form, ...(marker.label === "E" ? { item: "2.02" } : {}) })}>Read filing in CF</button>
          : <span className="wa-note">This filing is not indexed for the reader.</span>}
        {safeSource(marker.source_url) && <a href={safeSource(marker.source_url)} target="_blank" rel="noopener noreferrer">Original SEC filing ↗</a>}
        <button type="button" className="wa-btn" onClick={() => setMarker(null)}>Close</button>
      </div>
    </div>}
  </div>;
}
