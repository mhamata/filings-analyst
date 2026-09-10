// Market quotes remain independent display context. The old close-only chart
// now uses the same sourced OHLCV, controls and settings as the full workspace.
import { useQuote, useStats } from "../../api/queries";
import type { StatsOut } from "../../api/models";
import { fmtPrice, fmtSignedPct, fmtSignedPrice } from "../../lib/format";
import { ChartWorkspace } from "../charts/ChartsTab";
import { safeSourceUrl } from "../documents/SourceLink";
import "./market-overview.css";

function priceWithCurrency(price: number, currency: string): string {
  const value = Math.abs(price) > 0 && Math.abs(price) < 1 ? price.toLocaleString("en-US", { maximumSignificantDigits: 5 }) : fmtPrice(price);
  // Provider units such as GBp must not be normalized into GBP and mislabelled.
  return `${value} ${currency || "currency unavailable"}`;
}

// Range endpoints and volume are supplied values, so preserve their precision.
const suppliedNumber = (value: number): string => value.toLocaleString("en-US", { maximumSignificantDigits: 21 });
const finiteNonnegative = (value: number | null | undefined): value is number => typeof value === "number" && Number.isFinite(value) && value >= 0;
const volumeMultiple = (value: number): string => `${value.toLocaleString("en-US", value > 0 && value < .01 ? { maximumSignificantDigits: 3 } : { maximumFractionDigits: 2 })}×`;

function StatisticsRange({ range }: { range: NonNullable<StatsOut["ranges"]>[number] }) {
  const { low, high, value, currency } = range;
  const valid = [low, high, value].every(finiteNonnegative) && high >= low && Boolean(currency);
  const hasPosition = valid && high > low && Number.isFinite(high - low);
  const position = hasPosition ? value < low ? 0 : value > high ? 100 : (value - low) / (high - low) * 100 : null;
  return <div className="market-range" role="group" aria-label={`${range.label} statistics range`}>
    <strong>{range.label}</strong>
    {valid ? <>
      <span className="market-statistics-quote">Statistics quote {suppliedNumber(value)} {currency}</span>
      {position !== null && <div className="market-range-track" aria-hidden="true"><span style={{ left: `${position}%` }} /></div>}
      <div className="market-range-ends"><span>Low {suppliedNumber(low)} {currency}</span><span>High {suppliedNumber(high)} {currency}</span></div>
      {value < low || value > high ? <small>Statistics quote is {value < low ? "below the reported low" : "above the reported high"}.</small> : null}
      {!hasPosition && <small>Range position unavailable: no distinct low and high.</small>}
    </> : <small>Range unavailable: valid endpoints, quote and currency are required.</small>}
  </div>;
}

function VolumeContext({ volume }: { volume: NonNullable<StatsOut["volume_context"]> }) {
  const historySource = safeSourceUrl(volume.history_source_url);
  // Never turn a shorter provider history into a 20-session average.
  const average = volume.sessions === 20 && finiteNonnegative(volume.average) ? volume.average : null;
  const current = finiteNonnegative(volume.current) ? volume.current : null;
  const relative = average !== null && average > 0 && current !== null && finiteNonnegative(volume.relative) ? volume.relative : null;
  return <div className="market-volume" role="group" aria-label="Volume context">
    <dl><div><dt>Volume · {volume.session_date ?? "session date unavailable"}</dt><dd>{current === null ? "Unavailable" : suppliedNumber(current)}</dd></div>
      <div><dt>Average volume · prior 20 sessions</dt><dd>{average === null ? "Unavailable" : suppliedNumber(average)}</dd></div>
      <div><dt>Volume / prior average</dt><dd>{relative === null ? "Unavailable" : volumeMultiple(relative)}</dd></div></dl>
    <p className="market-volume-note">{volume.note}</p>
    <details><summary>Volume window</summary><p>{volume.sessions} supplied prior sessions · {volume.from_date ?? "start unavailable"} to {volume.to_date ?? "end unavailable"}. The average requires 20 full sessions and excludes the current session.</p>
      <p>History retrieved: {volume.history_retrieved_at ?? "Retrieval timestamp unavailable"}</p>
      {historySource && <a href={historySource} target="_blank" rel="noopener noreferrer">Daily volume source ↗</a>}
    </details>
  </div>;
}

function QuoteExtras({ stats }: { stats: StatsOut }) {
  const ranges = stats.ranges ?? [];
  const estimate = stats.earnings_estimate;
  if (!ranges.length && !estimate && !stats.volume_context) return null;
  return <section className="market-extras" aria-label="Quote details">
    {stats.is_synthetic && <small className="faint">Illustrative synthetic statistics · not market data</small>}
    {ranges.length > 0 && <><div className="market-ranges">{ranges.map((range, index) => <StatisticsRange key={`${range.label}-${index}`} range={range} />)}</div>
      <small className="faint">Statistics quote observed: {stats.quote_observed_at ?? "Provider timestamp unavailable"}</small></>}
    {estimate && <div className="market-earnings"><strong>Provider earnings estimate</strong><span>{estimate.date}{estimate.date_end && estimate.date_end !== estimate.date ? ` to ${estimate.date_end}` : ""}</span><small>{estimate.note}</small></div>}
    {stats.volume_context && <VolumeContext volume={stats.volume_context} />}
  </section>;
}

export function MarketOverview({ ticker, name }: { ticker: string; name: string }) {
  const quote = useQuote(ticker);
  const stats = useStats(ticker);
  const currentQuote = !quote.isError && quote.data?.ticker === ticker ? quote.data : null;
  const currentStats = !stats.isError && stats.data?.ticker === ticker ? stats.data : null;
  const rows = currentStats?.rows ?? [];
  const profile = currentStats?.profile ?? {};
  const website = safeSourceUrl(profile.website);
  const statisticsSource = safeSourceUrl(currentStats?.source_url);

  return <section aria-label="Market context">
    {currentQuote ? <><div className="qcap">{currentQuote.is_synthetic
      ? "Market overview · illustrative synthetic quote · not market data"
      : `Separate market context · ${currentStats?.exchange ?? "Yahoo Finance"} · delayed quote · not used in filing answers`}</div>
      <div className="qhero" style={{ flexWrap: "wrap" }}>
        <span className="px">{priceWithCurrency(currentQuote.price, currentQuote.currency)}</span>
        <span className={`chg ${currentQuote.change_pct >= 0 ? "up" : "down"}`}>{fmtSignedPrice(currentQuote.change)} ({fmtSignedPct(currentQuote.change_pct)})</span>
      </div></> : <div className="empty" role="status">{quote.isError ? "Quote unavailable. Price history has its own source below." : "Loading market quote…"}</div>}
    <ChartWorkspace ticker={ticker} compact />
    {currentStats && <QuoteExtras stats={currentStats} />}
    {(currentQuote || currentStats?.after_hours) && <details className="about market-provenance"><summary>Quote timing{currentStats?.after_hours ? " & after-hours context" : ""}</summary>
      {currentQuote && <p className="faint">Quote observed: {currentQuote.observed_at ?? "Provider timestamp unavailable"}<br />Quote retrieved: {currentQuote.retrieved_at ?? "Retrieval timestamp unavailable"}</p>}
      {currentStats?.after_hours && <p className="faint mono">After hours {priceWithCurrency(currentStats.after_hours.price, currentStats.currency ?? "")} ({fmtSignedPct(currentStats.after_hours.change_pct)}).<br />After-hours observed: {currentStats.after_hours.observed_at ?? "Provider timestamp unavailable"}</p>}
    </details>}
    {currentStats && <details className="about market-provenance"><summary>Market statistics & sources</summary><small className="faint">Statistics retrieved: {currentStats.retrieved_at ?? "Retrieval timestamp unavailable"}<br />Statistics quote observed: {currentStats.quote_observed_at ?? "Provider timestamp unavailable"}. Statistics may differ from a more recently retrieved headline quote.</small>
      {statisticsSource && <p><a href={statisticsSource} target="_blank" rel="noopener noreferrer">Market statistics source ↗</a></p>}
      <div className="stats">{rows.map((row) => <div key={row.label}><span className="faint">{row.label}</span><span className="v">{row.value}</span></div>)}</div></details>}
    {profile.summary && <details className="about"><summary>About {name}</summary>
      <div className="faint" style={{ margin: "4px 0" }}>{[profile.sector, profile.industry, profile.employees ? `${profile.employees} employees` : null].filter(Boolean).join(" · ")}
        {website && <> · <a href={website} target="_blank" rel="noopener noreferrer">{website.replace(/^https:\/\//, "").replace(/\/$/, "")}</a></>}
      </div><div>{profile.summary}</div></details>}
  </section>;
}
