// Market quotes remain independent display context. The old close-only chart
// now uses the same sourced OHLCV, controls and settings as the full workspace.
import { useQuote, useStats } from "../../api/queries";
import { fmtPrice, fmtSignedPct, fmtSignedPrice } from "../../lib/format";
import { ChartWorkspace } from "../charts/ChartsTab";
import { safeSourceUrl } from "../documents/SourceLink";

function priceWithCurrency(price: number, currency: string): string {
  const value = Math.abs(price) > 0 && Math.abs(price) < 1 ? price.toLocaleString("en-US", { maximumSignificantDigits: 5 }) : fmtPrice(price);
  // Provider units such as GBp must not be normalized into GBP and mislabelled.
  return `${value} ${currency || "currency unavailable"}`;
}

export function MarketOverview({ ticker, name }: { ticker: string; name: string }) {
  const quote = useQuote(ticker);
  const stats = useStats(ticker);
  const currentQuote = !quote.isError && quote.data?.ticker === ticker ? quote.data : null;
  const currentStats = !stats.isError && stats.data?.ticker === ticker ? stats.data : null;
  const rows = currentStats?.rows ?? [];
  const profile = currentStats?.profile ?? {};
  const website = safeSourceUrl(profile.website);

  return <section aria-label="Market context">
    {currentQuote ? <><div className="qcap">{currentQuote.is_synthetic
      ? "Market overview · illustrative synthetic quote · not market data"
      : `Separate market context · ${currentStats?.exchange ?? "Yahoo Finance"} · delayed quote · not used in filing answers`}</div>
      <div className="qhero" style={{ flexWrap: "wrap" }}>
        <span className="px">{priceWithCurrency(currentQuote.price, currentQuote.currency)}</span>
        <span className={`chg ${currentQuote.change_pct >= 0 ? "up" : "down"}`}>{fmtSignedPrice(currentQuote.change)} ({fmtSignedPct(currentQuote.change_pct)})</span>
      </div></> : <div className="empty" role="status">{quote.isError ? "Quote unavailable. Price history has its own source below." : "Loading market quote…"}</div>}
    <ChartWorkspace ticker={ticker} compact />
    {currentQuote && <details className="about"><summary>Quote timing{currentStats?.after_hours ? " & after-hours context" : ""}</summary>
      <p className="faint">Quote observed: {currentQuote.observed_at ?? "Provider timestamp unavailable"}<br />Quote retrieved: {currentQuote.retrieved_at ?? "Retrieval timestamp unavailable"}</p>
      {currentStats?.after_hours && <p className="faint mono" style={{ fontSize: 11 }}>After hours {priceWithCurrency(currentStats.after_hours.price, currentQuote.currency)} ({fmtSignedPct(currentStats.after_hours.change_pct)}). The statistics feed does not provide an after-hours observation time.</p>}
    </details>}
    {rows.length > 0 && <details className="about"><summary>Market statistics</summary><small className="faint">Provider statistics as of {currentStats?.as_of ?? "time unavailable"}. These are separate from the chart's bar timestamps.</small>
      <div className="stats">{rows.map((row) => <div key={row.label}><span className="faint">{row.label}</span><span className="v">{row.value}</span></div>)}</div></details>}
    {profile.summary && <details className="about"><summary>About {name}</summary>
      <div className="faint" style={{ margin: "4px 0" }}>{[profile.sector, profile.industry, profile.employees ? `${profile.employees} employees` : null].filter(Boolean).join(" · ")}
        {website && <> · <a href={website} target="_blank" rel="noopener noreferrer">{website.replace(/^https:\/\//, "").replace(/\/$/, "")}</a></>}
      </div><div>{profile.summary}</div></details>}
  </section>;
}
