import { useAppStore } from "../../state/store";
import { openStandaloneEvidence } from "../evidence/open";
import { SourceLink } from "../documents/SourceLink";
import { metricDates, metricReadTime, metricValue, sparkPaths, type CompanyMetricRow, type CompanyMetricsOut, type MetricPoint, type ValuationPerformanceOut } from "./models";
import { useValuationPerformance } from "./queries";
import { useMetricComparison } from "./useMetricComparison";
import { useCompanyMetricsState } from "./state";
import "./company-metrics.css";
import { StatementCoverageNotice } from "../financials/StatementCoverageNotice";
import { earningsCitationResolver, earningsMeaning } from "../financials/earningsMeaning";
import type { EvidenceBundle } from "../../state/evidence";

const peerStatusLabel = { available: "Statements available", unavailable: "Statements unavailable", duplicate: "Same company", unassessed: "Not yet assessed" };

/** Carry the selected row's display into a detached evidence view when its
 * original graph omitted presentation. Amounts, identities and inputs remain
 * untouched, and an existing source display is never silently replaced. */
function metricEvidence(bundle: EvidenceBundle, id: string, value: number, display: CompanyMetricRow["display"]): EvidenceBundle {
  const roots = bundle.citations.filter((citation) => String(citation.n) === id);
  const root = roots[0];
  if (display !== "multiple" || roots.length !== 1 || root.value !== value || root.unit !== "ratio"
    || root.display != null || root.evidence_span?.display != null) return bundle;
  return { ...bundle, citations: bundle.citations.map((citation) => citation === root ? { ...citation, display } : citation) };
}

function SourceValue({ point, row, data }: { point: MetricPoint; row: CompanyMetricRow; data: CompanyMetricsOut }) {
  if (point.value === null || point.value === undefined || !point.evidence_id) return <><span>Unavailable</span><small>{point.reason}</small></>;
  const meaning = earningsMeaning(point, earningsCitationResolver(data.bundle.citations));
  return <><button type="button" className="metric-source" title={`Exact value: ${point.value} ${point.unit}`}
    aria-label={`Open ${data.ticker} ${row.label} ${point.period_label ?? ""} source`}
    onClick={() => openStandaloneEvidence(metricEvidence(data.bundle, point.evidence_id!, point.value!, row.display), point.evidence_id!)}>{metricValue(point.value, row.display)}</button>
    {meaning.text && <details><summary>{meaning.summary ?? "Earnings basis"}</summary><p style={{ whiteSpace: "pre-line", overflowWrap: "anywhere" }}>{meaning.text}</p></details>}</>;
}

function PeerObservation({ peer, row, excluded = false }: { peer: NonNullable<CompanyMetricRow["median"]>["members"][number]; row: CompanyMetricRow; excluded?: boolean }) {
  const meaning = earningsMeaning(peer, earningsCitationResolver(peer.bundle.citations));
  return <><button type="button" className="metric-source"
    aria-label={`Open ${peer.ticker} ${row.label} ${excluded ? "excluded observation" : "peer"} source`}
    onClick={() => openStandaloneEvidence(metricEvidence(peer.bundle, peer.evidence_id, peer.value, row.display), peer.evidence_id)}>{peer.ticker}: {metricValue(peer.value, row.display)}</button>
    <small>Period ended {peer.period_end}</small><small>Source snapshot read {metricReadTime(peer.snapshot_at)}</small>
    {meaning.text && <details><summary>{meaning.summary ?? "Observation earnings basis"}</summary><p className="metric-earnings-meaning">{meaning.text}</p></details>}</>;
}

function MetricRow({ row, data }: { row: CompanyMetricRow; data: CompanyMetricsOut }) {
  const paths = sparkPaths(row.history);
  const change = row.yoy;
  const changeMeaning = earningsMeaning(change, earningsCitationResolver(data.bundle.citations));
  const delta = change.value === null || change.value === undefined ? "Unavailable" : change.unit === "pp" ? `${change.value > 0 ? "+" : ""}${new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 }).format(change.value)} pp` : `${change.value > 0 ? "+" : ""}${metricValue(change.value, change.unit === "multiple" ? "multiple" : "percent")}`;
  return <tr><th scope="row"><details className="metric-definition"><summary>{row.label}</summary><p>{row.definition}</p></details></th>
    <td><SourceValue point={row.latest} row={row} data={data} /><small>{row.latest.period_label} · {row.latest.unit}</small><small>{metricDates(row.latest)}</small></td>
    <td>{change.evidence_id && change.value !== null && change.value !== undefined ? <button type="button" className="metric-source" aria-label={`Open ${row.label} year-over-year calculation`} onClick={() => openStandaloneEvidence(data.bundle, change.evidence_id!)}>{delta}</button> : <span title={change.reason ?? "Year-ago comparison unavailable"}>Unavailable</span>}
      <small>{row.prior?.period_end ? `Compared with ${row.prior.period_end}` : change.reason}</small>{changeMeaning.text && <details><summary>{changeMeaning.summary ?? "Compared earnings basis"}</summary><p style={{ whiteSpace: "pre-line" }}>{changeMeaning.text}</p></details>}</td>
    <td><details className="metric-history"><summary aria-label={`Inspect ${row.label} history`}>{paths.length ? <svg viewBox="0 0 90 34" aria-hidden="true">{paths.map((path, index) => <path key={index} d={path} />)}</svg> : <span>History</span>}</summary>
      <ul>{row.history.map((point, index) => <li key={`${point.period_label}-${index}`}><span>{point.period_label} · {metricDates(point)}</span><SourceValue point={point} row={row} data={data} /></li>)}</ul></details></td>
    <td>{row.median ? <details className="metric-peers"><summary>{row.median.reason ? "Comparison unassessed" : row.median.count ? metricValue(row.median.value, row.display) : "No eligible peers"} <small>{row.median.count} peer{row.median.count === 1 ? "" : "s"}</small></summary>
      {row.median.reason && <p>{row.median.reason}</p>}
      {row.median.earnings_context && <p>Selected {row.median.earnings_context.role}: {row.median.earnings_context.label}. Only observations with the same source-supported earnings scope and role enter this median.</p>}
      <p>{row.median.convention}</p><ul>{row.median.members.map((peer) => <li key={peer.ticker}><PeerObservation peer={peer} row={row} /></li>)}</ul>
      {Boolean(row.median.excluded?.length) && <><p>Excluded from this metric</p><ul>{row.median.excluded?.map((peer) => <li key={peer.ticker}><p>{peer.ticker}: {peer.reason}</p>
        {peer.observation && <><span>Retained observation · excluded from the median</span><br /><PeerObservation peer={peer.observation} row={row} excluded /></>}</li>)}</ul></>}
      </details> : <span>—</span>}</td>
  </tr>;
}

function MetricsTable({ data, partial }: { data: CompanyMetricsOut; partial: boolean }) {
  const groups = [...new Set(data.rows.map((row) => row.group))];
  return <><div className="company-metric-notice" role="note"><strong>{data.source}</strong><p>{data.message}</p></div>
    <StatementCoverageNotice value={data.statement_coverage} ticker={data.ticker} cik={data.cik} />
    <div className="company-metric-scroll" tabIndex={0} role="region" aria-label="Key metrics table"><table className="company-metric-table"><caption>Filed metrics. Select a value for its sources, a metric name for its definition, or a trend for period history.</caption>
      <thead><tr><th scope="col">Metric</th><th scope="col">Latest</th><th scope="col">Year over year</th><th scope="col">History</th><th scope="col">Watchlist median{partial && <small>Partial · peers remain unassessed</small>}</th></tr></thead>
      {groups.map((group) => <tbody key={group}><tr className="metric-group"><th scope="rowgroup" colSpan={5}>{group}</th></tr>{data.rows.filter((row) => row.group === group).map((row) => <MetricRow key={row.key} row={row} data={data} />)}</tbody>)}
    </table></div><details className="metric-method"><summary>Periods and comparison methods</summary><ul>{data.notes?.map((note) => <li key={note}>{note}</li>)}</ul></details></>;
}

function Valuation({ data }: { data: ValuationPerformanceOut }) {
  const observation = data.market;
  return <><div className="company-metric-notice" role="note"><strong>{observation.source}</strong><p>{data.message}</p><p>{observation.message}</p>
    <p>Price {observation.price === null || observation.price === undefined ? "unavailable" : `${observation.price} ${observation.currency ?? "unknown currency"}`} · Market cap {observation.market_cap === null || observation.market_cap === undefined ? "unavailable" : `${new Intl.NumberFormat("en-US").format(observation.market_cap)} ${observation.currency ?? "unknown currency"}`}</p>
    <small>Quote observed: {observation.observed_at ?? "unavailable"}</small><small>Retrieved: {observation.retrieved_at ?? "unavailable"}</small><SourceLink url={observation.source_url} /></div>
    <div className="company-valuations">{data.valuations.map((figure) => <article key={figure.key}><div className="valuation-heading"><h3>{figure.label}</h3><strong>{metricValue(figure.value, figure.display)}</strong></div><p>{figure.reason}</p><details><summary>{figure.formula}</summary>
      <ul>{figure.inputs.map((input, index) => <li key={`${input.label}-${index}`}><strong>{input.label}</strong><span>{input.value === null || input.value === undefined ? "Unavailable" : `${new Intl.NumberFormat("en-US", { maximumFractionDigits: 20 }).format(input.value)} ${input.unit}`}</span>
        {input.source_kind === "market" ? <><small>Market input · observed {input.observed_at ?? "time unavailable"}</small><SourceLink url={input.source_url} /></> : <><small>{input.period_start ? `${input.period_start} to ` : "As of "}{input.period_end ?? "date unavailable"}</small>{input.evidence_id && <button type="button" className="metric-source" onClick={() => openStandaloneEvidence(data.filing_bundle, input.evidence_id!)}>Open {input.label} filing source</button>}</>}
      </li>)}</ul></details></article>)}</div></>;
}

function Performance({ data }: { data: ValuationPerformanceOut }) {
  return <><div className="company-metric-notice" role="note"><strong>{data.performance_source}</strong><p>{data.message}</p><p>{data.performance_note}</p><small>Latest shared daily-bar timestamp: {data.performance_as_of ?? "unavailable"}</small><small>Company history retrieved: {data.performance_retrieved_at ?? "unavailable"}</small><small>SPY history retrieved: {data.benchmark_retrieved_at ?? "unavailable"}</small><SourceLink url={data.performance_source_url} /></div>
    <div className="company-metric-scroll" tabIndex={0} role="region" aria-label="Performance comparison table"><table className="company-performance-table"><caption>Price return comparison with {data.benchmark}. Relative change is in percentage points.</caption><thead><tr><th scope="col">Window / dates</th><th scope="col">{data.ticker}</th><th scope="col">SPY</th><th scope="col">Relative</th></tr></thead><tbody>{data.performance.map((row) => <tr key={row.label}><th scope="row">{row.label}<small>{row.start_date && `${row.start_date} to ${row.end_date}`}</small>{row.reason && <small>{row.reason}</small>}</th><td>{metricValue(row.company_return, "percent")}</td><td>{metricValue(row.benchmark_return, "percent")}</td><td>{row.relative_pp === null || row.relative_pp === undefined ? "Unavailable" : `${new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 }).format(row.relative_pp)} pp`}</td></tr>)}</tbody></table></div>
    <details className="metric-method"><summary>Observed closing-price inputs</summary><SourceLink url={data.benchmark_source_url} /><ul>{data.performance.filter((row) => row.start_date).map((row) => <li key={row.label}>{row.label} · {row.start_date} to {row.end_date}<br />{data.ticker}: {row.company_start} → {row.company_end}; SPY: {row.benchmark_start} → {row.benchmark_end}</li>)}</ul></details></>;
}

export function CompanyMetrics({ ticker }: { ticker: string }) {
  const watchlist = useAppStore((state) => state.watchlist);
  const { view, mode, setView, setMode } = useCompanyMetricsState();
  const metrics = useMetricComparison(ticker, mode, watchlist, view === "metrics");
  const market = useValuationPerformance(ticker, view !== "metrics");
  const query = view === "metrics" ? metrics : market;
  const currentMetrics = metrics.data?.ticker === ticker && metrics.data.mode === mode ? metrics.data : null;
  const currentMarket = market.data?.ticker === ticker ? market.data : null;
  return <section className="company-metrics" aria-label={`${ticker} metrics and market context`}><div className="company-metric-controls" role="group" aria-label="Company metric panels">
    {(["metrics", "valuation", "performance"] as const).map((panel) => <button type="button" key={panel} aria-pressed={view === panel} onClick={() => setView(panel)}>{panel === "metrics" ? "Key metrics" : panel === "valuation" ? "Valuation" : "Performance"}</button>)}</div>
    {view === "metrics" && <><div className="company-metric-controls" role="group" aria-label="Metric periods"><button type="button" aria-pressed={mode === "quarterly"} onClick={() => setMode("quarterly")}>Quarterly</button><button type="button" aria-pressed={mode === "ttm"} onClick={() => setMode("ttm")}>TTM</button></div>
      <div className="metric-scope" aria-label="Watchlist comparison coverage"><p role="status">{metrics.peers.length ? `${metrics.assessed} of ${metrics.peers.length} other watched companies assessed.${metrics.unassessed ? " Comparison is partial." : " All watchlist peers have been assessed."}` : "No other watched companies. Add companies to compare eligible metrics."}{metrics.isFetching && " Reading more companies…"}</p>
        {currentMetrics && <><small>Company figures read {metricReadTime(currentMetrics.snapshot_at)}. These figures stay on this snapshot while peer comparisons load.</small>
          <details><summary>Inspect comparison coverage</summary><ul>{currentMetrics.peer_statuses.map((peer) => <li key={peer.ticker}><strong>{peer.ticker}</strong>: {peerStatusLabel[peer.status]}{peer.reason && ` · ${peer.reason}`}{peer.snapshot_at && <small>Source snapshot read {metricReadTime(peer.snapshot_at)}</small>}</li>)}</ul></details></>}
        <div className="company-metric-controls">{metrics.unassessed > 0 && <button type="button" disabled={metrics.isFetching} onClick={metrics.refetch}>Retry unassessed peers</button>}{currentMetrics && <button type="button" disabled={metrics.isFetching} onClick={metrics.restart}>Reload comparison</button>}</div>
      </div></>}
    {query.isLoading ? <p role="status">Loading {view === "metrics" ? "filed metrics" : "market context"}…</p> : query.isError ? <div role="alert"><p>{query.error instanceof Error ? query.error.message : "This company's sources are unavailable."}</p><button type="button" onClick={() => void query.refetch()}>Retry {view === "metrics" ? "metrics" : "market context"}</button></div> : view === "metrics" && currentMetrics ? <MetricsTable data={currentMetrics} partial={metrics.unassessed > 0} /> : view !== "metrics" && currentMarket ? view === "valuation" ? <Valuation data={currentMarket} /> : <Performance data={currentMarket} /> : <p role="status">Waiting for this company's current sources.</p>}
  </section>;
}
