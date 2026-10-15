// The evidence pane's resting state: the company console. Header, market
// context, XBRL cards, the metric trend and the filings panel, each read from
// its own endpoint so a slow market feed never blocks the filed figures.
import { useCompany, useFilings, useMetricSeries, useOverview, useRuntime } from "../../api/queries";
import { useAppStore } from "../../state/store";
import { FilingsPanel } from "./FilingsPanel";
import { IngestButton } from "./IngestButton";
import { MarketOverview } from "./MarketOverview";
import { MetricCards } from "./MetricCards";
import { StatementCoverageNotice } from "../financials/StatementCoverageNotice";
import { TrendChart } from "./TrendChart";
import { useConsoleView } from "./useConsoleView";
import { CompanyActivity } from "../activity/CompanyActivity";
import { CompanyMetrics } from "../company-metrics/CompanyMetrics";
import { CompanyOwnership } from "../ownership/CompanyOwnership";
import { CompanyDisclosures } from "../company-disclosures/CompanyDisclosures";
import { CoverageSummary } from "../coverage/CoverageSummary";
import { companySections, useCompanyView } from "./state";

const sectionLabels = { overview: "Overview", metrics: "Metrics", ownership: "Ownership", disclosures: "Segments & KPIs", activity: "News & activity" };

export function Console() {
  // Shared session state lets Financials and commands reopen the requested section.
  const { section, setSection } = useCompanyView();
  const { ticker, metric, setMetric } = useAppStore();
  const company = useCompany(ticker);
  const ingested = company.data?.ingested ?? false;
  // Structured facts and indexed prose have independent coverage. A failed
  // passage backfill must not hide a company's already available XBRL facts.
  const overview = useOverview(ticker, Boolean(company.data));
  const series = useMetricSeries(ticker, metric, Boolean(company.data));
  const filings = useFilings(ticker);
  // A console view is recorded on live runtimes only; demo data records nothing.
  const runtime = useRuntime();
  useConsoleView(ticker, Boolean(runtime.data && !runtime.data.is_synthetic));

  if (company.isError) return <div className="error">This company is not in the directory. Pick another symbol from the search.</div>;
  if (!company.data) return <div className="empty">Loading {ticker}…</div>;
  const c = company.data;
  const cik = c.cik ? `CIK ${String(c.cik).padStart(10, "0")}` : "CIK unknown";
  const status = c.error ? { label: "Filing data unavailable", cls: "warn" } : ingested ? { label: c.is_synthetic ? "Synthetic example" : "Filing text indexed", cls: c.is_synthetic ? "demo" : "live" } : { label: "Filing text not indexed", cls: "off" };

  return (
    <div className="epane" data-testid="console">
      <div className="co-head">
        <span className="name">{c.name}</span>
        <span className="chip">{c.ticker}</span>
        <span className={`pill ${status.cls}`}>{status.label}</span>
        <span className="meta">{cik}</span>
        {c.coverage && (
          <span className="meta">{c.coverage.filings} indexed filings · {c.coverage.oldest.slice(0, 10)}–{c.coverage.newest.slice(0, 10)}. Coverage may contain gaps.</span>
        )}
      </div>
      <div className="company-sections" role="tablist" aria-label="Company sections" onKeyDown={(event) => {
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        // Keep keyboard navigation in the same order as the visible company tabs.
        const direction = event.key === "ArrowLeft" ? -1 : 1;
        const next = event.key === "Home" ? companySections[0] : event.key === "End" ? companySections.at(-1)! : companySections[(companySections.indexOf(section) + direction + companySections.length) % companySections.length];
        setSection(next); document.getElementById(`company-section-${next}`)?.focus();
      }}>{companySections.map((value) => <button key={value} type="button" role="tab" id={`company-section-${value}`} aria-controls={`company-content-${value}`} aria-selected={section === value} tabIndex={section === value ? 0 : -1} onClick={() => setSection(value)}>{sectionLabels[value]}</button>)}</div>
      <div role="tabpanel" id={`company-content-${section}`} aria-labelledby={`company-section-${section}`}>
      {section === "activity" ? <CompanyActivity ticker={c.ticker} /> : section === "metrics" ? <CompanyMetrics ticker={c.ticker} /> : section === "ownership" ? <CompanyOwnership ticker={c.ticker} /> : section === "disclosures" ? <CompanyDisclosures ticker={c.ticker} /> : <>
      <MarketOverview ticker={c.ticker} name={c.name} />
      <div className="divider" />
      {c.error ? (
        <div className="error">{c.error}</div>
      ) : (
        <>
          {overview.data && !overview.isError ? (
            <>
              <div className="qcap">Structured facts · {overview.data.source}{overview.data.period ? ` · ${overview.data.period}` : ""}</div>
              <StatementCoverageNotice value={overview.data.statement_coverage} ticker={overview.data.ticker} cik={overview.data.cik} scope="headline" />
              <MetricCards overview={overview.data} />
            </>
          ) : overview.isError ? (
            <div className="error">Structured financial facts are unavailable.</div>
          ) : (
            <div className="empty">Loading structured facts…</div>
          )}
          {series.isError && <p className="error">Financial trend data is unavailable.</p>}
          <TrendChart metric={metric} onMetric={setMetric} series={series.isError ? undefined : series.data} coverageYears={null} synthetic={c.is_synthetic} />
          {!ingested && <div className="stat"><div className="l">Filing text pending indexing</div><p className="faint">{c.name} has no indexed filing passages yet. Available financial facts are shown separately.{c.can_ingest ? "" : ` ${c.ingest_unavailable_reason || "Filing-text indexing is operator-only on this deployment."}`}</p>{c.can_ingest && <IngestButton ticker={c.ticker} />}</div>}
        </>
      )}
      <CoverageSummary ticker={c.ticker} variant="classic" />
      <div className="divider" />
      <FilingsPanel ticker={c.ticker} result={filings.data} />
      </>}
      </div>
    </div>
  );
}
