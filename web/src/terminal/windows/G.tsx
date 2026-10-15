// G · Price chart (prototype R.G) on /api/market/{t}/bars, drawn by the
// classic PriceChart at the window's measured size, so it redraws whenever
// the window is resized, tiled or maximized. Ranges 1D 5D 1M 6M 1Y come from
// st.range. Markers are the filings the bars endpoint returns (10-K, 10-Q,
// earnings 8-K, Form 4); a marker opens its filing in CF. Prices are delayed,
// display-only context. There is no options feed, so no implied-move band.
// The 20-session average volume is the server's market statistic
// (/api/market/{t}/stats volume_context) with its session window; the chart
// itself draws no average (A12).
import { useRef, useState } from "react";

import { useStats } from "../../api/queries";
import type { StatsOut } from "../../api/models";
import { PriceChart } from "../../features/charts/PriceChart";
import { defaultInterval, safeSource, type ChartRange } from "../../features/charts/models";
import { eventDate, type ChartEvent } from "../../features/charts/insiderMarkers";
import { useCharts } from "../../features/charts/useCharts";
import { useWindowScope } from "../WindowScope";
import { openTargetInTerminal } from "./openSource";
import { Empty, errorText, Failure, Loading, NotAvailable, sameIssuer, Seg, stamp, useBoxSize } from "./waKit";

const RANGES = [["1D", "1D"], ["5D", "5D"], ["1M", "1M"], ["6M", "6M"], ["1Y", "1Y"]] as const;
type GRange = (typeof RANGES)[number][0];
export const IMPLIED_MOVE = "options data not in sources";

type VolumeContext = NonNullable<StatsOut["volume_context"]>;
const countable = (value: number | null | undefined): value is number => typeof value === "number" && Number.isFinite(value) && value >= 0;
const volumeText = (value: number) => value.toLocaleString("en-US", { maximumFractionDigits: 0 });

/** The server's prior-20-session average volume with its window, or why it is missing. */
function ServerVolume({ issuer }: { issuer: string }) {
  const stats = useStats(issuer);
  if (stats.isLoading) return <p className="wa-note">Loading the server volume context…</p>;
  const data = !stats.isError && sameIssuer(stats.data?.ticker, issuer) ? stats.data : undefined;
  const volume: VolumeContext | null | undefined = data?.volume_context;
  if (!volume) return <NotAvailable what="Average volume" reason={stats.isError ? errorText(stats.error, "market statistics unavailable") : "the market statistics source supplied no volume context"} />;
  // Same guards as the classic market context: never a shorter window.
  const average = volume.sessions === 20 && countable(volume.average) ? volume.average : null;
  if (average === null) return <NotAvailable what="Average volume" reason={volume.note} />;
  const current = countable(volume.current) ? volume.current : null;
  const relative = current !== null && average > 0 && countable(volume.relative) ? volume.relative : null;
  const history = safeSource(volume.history_source_url ?? null);
  return <p className="wa-note wa-g-volume" role="group" aria-label="Server volume context">
    {current !== null && <>Volume {volumeText(current)} on {volume.session_date ?? "session date unavailable"} (may be partial) · </>}
    Average of the 20 sessions {volume.from_date ?? "start unavailable"} to {volume.to_date ?? "end unavailable"}: <b className="mono">{volumeText(average)}</b>
    {relative !== null && <> · {relative.toLocaleString("en-US", { maximumFractionDigits: 2 })}× average</>}
    {" "}· server market statistics{data?.is_synthetic ? " (demo, not market data)" : ""}, history checked {stamp(volume.history_retrieved_at ?? data?.retrieved_at)}
    {history ? <> · <a href={history} target="_blank" rel="noopener noreferrer">daily volume source ↗</a></> : null}
  </p>;
}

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
    {data && showVolume && <ServerVolume issuer={issuer} />}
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
