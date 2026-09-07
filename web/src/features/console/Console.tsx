// The evidence pane's resting state: the company console. Header, market
// context, XBRL cards, the metric trend and the filings panel, each read from
// its own endpoint so a slow market feed never blocks the filed figures.
import { useCompany, useFilings, useMetricSeries, useOverview, useRuntime } from "../../api/queries";
import { useAppStore } from "../../state/store";
import { FilingsPanel } from "./FilingsPanel";
import { IngestButton } from "./IngestButton";
import { MarketOverview } from "./MarketOverview";
import { MetricCards } from "./MetricCards";
import { TrendChart } from "./TrendChart";
import { useConsoleView } from "./useConsoleView";

export function Console() {
  const { ticker, metric, setMetric } = useAppStore();
  const company = useCompany(ticker);
  const ingested = company.data?.ingested ?? false;
  const overview = useOverview(ticker, ingested);
  const series = useMetricSeries(ticker, metric, ingested);
  const filings = useFilings(ticker);
  // A console view is recorded on live runtimes only; demo data records nothing.
  const runtime = useRuntime();
  useConsoleView(ticker, Boolean(runtime.data && !runtime.data.is_synthetic));

  if (company.isError) return <div className="error">This company is not in the directory. Pick another symbol from the search.</div>;
  if (!company.data) return <div className="empty">Loading {ticker}…</div>;
  const c = company.data;
  const cik = c.cik ? `CIK ${String(c.cik).padStart(10, "0")}` : "CIK unknown";
  const status = c.error ? { label: "Filing data unavailable", cls: "warn" } : ingested ? { label: c.is_synthetic ? "Synthetic example" : "Ingested", cls: c.is_synthetic ? "demo" : "live" } : { label: "Not ingested yet", cls: "off" };

  return (
    <div className="epane" data-testid="console">
      <div className="co-head">
        <span className="name">{c.name}</span>
        <span className="chip">{c.ticker}</span>
        <span className={`pill ${status.cls}`}>{status.label}</span>
        <span className="meta">{cik}</span>
        {c.coverage && (
          <span className="meta">{c.coverage.filings} filings · {c.coverage.years} years of history since {c.coverage.oldest.slice(0, 7)}</span>
        )}
      </div>
      <MarketOverview ticker={c.ticker} name={c.name} />
      <div className="divider" />
      {c.error ? (
        <div className="error">{c.error}</div>
      ) : ingested ? (
        <>
          {overview.data && !overview.isError ? (
            <>
              <div className="qcap">Structured facts · {overview.data.source}{overview.data.period ? ` · ${overview.data.period}` : ""}</div>
              <MetricCards overview={overview.data} />
            </>
          ) : overview.isError ? (
            <div className="error">Structured financial facts are unavailable.</div>
          ) : (
            <div className="empty">Loading structured facts…</div>
          )}
          {series.isError && <p className="error">Financial trend data is unavailable.</p>}
          <TrendChart metric={metric} onMetric={setMetric} series={series.isError ? undefined : series.data} coverageYears={c.coverage?.years ?? null} synthetic={c.is_synthetic} />
        </>
      ) : (
        <div className="stat">
          <div className="l">Financials pending ingestion</div>
          <div className="faint" style={{ fontSize: 12 }}>
            {c.name} is not in the facts store yet.{c.can_ingest ? "" : " Ingestion is operator-only on this deployment."}
          </div>
          {c.can_ingest && <IngestButton ticker={c.ticker} />}
        </div>
      )}
      <div className="divider" />
      <FilingsPanel ticker={c.ticker} result={filings.data} />
    </div>
  );
}
