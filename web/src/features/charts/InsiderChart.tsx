import type { ComponentProps } from "react";
import { useActivity } from "../activity/useActivity";
import { insiderMarkers } from "./insiderMarkers";
import { PriceChart } from "./PriceChart";

/** Fetch SEC activity only when the user enables the transaction overlay. */
export function InsiderChart(props: ComponentProps<typeof PriceChart>) {
  const query = useActivity(props.data.ticker, "insiders");
  const source = !query.isError && !query.isLoading && query.data?.ticker === props.data.ticker && query.data.kind === "insiders" && query.data.is_synthetic === props.data.is_synthetic && query.data.availability !== "unavailable" ? query.data : undefined;
  const markers = source ? insiderMarkers(props.data, source) : [];
  return <>
    <PriceChart {...props} markers={[...props.markers, ...markers]} />
    <div className="chart-notice" aria-label="Insider transaction coverage">
      {source ? <><strong>{source.is_synthetic ? "DEMO · SYNTHETIC transactions" : "SEC Form 4 transactions"}</strong><p>{markers.length} non-derivative purchase/sale rows in this price window. P ▲ purchase · S ▼ sale. Markers use transaction dates and the containing bar or preceding available session; execution times are unknown. Filed transaction prices may differ from the chart's adjusted prices.</p><p>{source.coverage_note}</p>{source.availability === "degraded" && <p>{source.message}</p>}<p>Source checked {new Date(source.checked_at).toLocaleString("en-US", { timeZone: "UTC" })} UTC. Amendments and joint owners are shown separately, with no net-buying or selling total.</p><button type="button" onClick={() => void query.refetch()}>Refresh insider transactions</button></>
        : query.isLoading ? <p role="status">Loading insider transactions.</p>
        : <><p role="status">Insider transactions unavailable. {query.error?.message ?? query.data?.message ?? "Waiting for a matching source."}</p><button type="button" onClick={() => void query.refetch()}>Retry insider transactions</button></>}
    </div>
  </>;
}
