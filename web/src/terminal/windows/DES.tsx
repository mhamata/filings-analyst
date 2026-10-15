// DES · Company snapshot (prototype R.DES). Identity and corpus coverage, the
// delayed quote with its observation time (display only, DECISIONS-v1.2), the
// 52-week range, the next or last print from the calendar sources, market cap
// and TTM multiples exactly as the server supplies them with dated inputs, and
// headline filed metrics with server-series sparklines, and the source
// coverage summary (counts by class, top gaps with reasons and as-of dates).
// NTM multiples need consensus estimates, which are not in this product's sources.
import { useState } from "react";

import { useCompany, useMetricSeries, useOverview, useQuote, useStats } from "../../api/queries";
import type { CompanyOut, MetricKey, OverviewOut, QuoteOut, StatsOut } from "../../api/models";
import type { CalendarOut, EarningsEvent } from "../../features/calendar/models";
import { dateLabel } from "../../features/calendar/models";
import type { ValuationPerformanceOut } from "../../features/company-metrics/models";
import { useValuationPerformance } from "../../features/company-metrics/queries";
import { CoverageSummary } from "../../features/coverage/CoverageSummary";
import { useWorkspaceQuery } from "../../features/documents/queries";
import { deltaText, fmtBillions, fmtEps, fmtPct, fmtPrice, formatHeadlineMoney } from "../../lib/format";
import type { FnCode } from "../catalog";
import { useTerminalStore } from "../store";
import { useWindowScope } from "../WindowScope";
import { openTargetInTerminal } from "./openSource";
import { inputsProvenance, periodText } from "./provenance";
import { Empty, errorText, Failure, Loading, NotAvailable, Pv, sameIssuer, Spark, stamp } from "./waKit";
import "./coverage.css";

const HOT: readonly (readonly [FnCode, string])[] = [
  ["PROF", "Business"], ["VAL", "Valuation"], ["KPI", "Metrics"], ["OWN", "Holders"],
  ["G", "Chart"], ["FA", "Financials"], ["ERN", "Earnings"], ["CF", "Filings"],
];
const CONSENSUS = "consensus estimates pending provider access";

function Identity({ issuer, company }: { issuer: string; company: ReturnType<typeof useCompany> }) {
  const data = company.data;
  if (company.isLoading) return <Loading what={`${issuer} identity`} />;
  if (company.isError || !data) return <Failure what={`${issuer} identity`} error={company.error} onRetry={() => void company.refetch()} />;
  return <div className="wa-ident">
    <div className="wa-big">{data.name || issuer}</div>
    <div className="wa-sub mono">{data.ticker}{data.cik ? ` · CIK ${data.cik}` : ""}</div>
    <div className="wa-note">{coverageLine(data)}</div>
  </div>;
}

function coverageLine(company: CompanyOut): string {
  if (company.error) return `Filing data unavailable: ${company.error}`;
  if (!company.ingested) return "Filing text not indexed in the corpus";
  const coverage = company.coverage;
  const base = company.is_synthetic ? "Synthetic example" : "Filing text indexed";
  return coverage ? `${base} · ${coverage.filings} filings · ${coverage.oldest} to ${coverage.newest}` : base;
}

/** A directory symbol outside the corpus: its coverage state and how it gets in (A3). */
function CoverageNote({ company }: { company: CompanyOut }) {
  if (company.ingested) return null;
  return <div className="wa-notice" role="note">
    <b>{company.ticker} is not in the indexed corpus.</b>{" "}
    Filing passages, citations and the reader need ingestion first. Filed XBRL facts, the delayed quote and calendar dates below come from separate sources and show their own availability.{" "}
    {company.can_ingest
      ? `Ingestion can be reviewed and run from the classic workspace (Open classic workspace, then "Ingest ${company.ticker} now"); it uses your own OpenAI key within the published cost cap.`
      : (company.ingest_unavailable_reason || "Filing-text indexing is operator-only on this deployment.")}
  </div>;
}

function Quote({ quote, stats }: { quote: ReturnType<typeof useQuote>; stats: StatsOut | undefined }) {
  if (quote.isLoading) return <Loading what="delayed quote" />;
  const data: QuoteOut | undefined = quote.data;
  if (quote.isError || !data) return <p className="wa-na" role="status"><b>Delayed quote</b>: unavailable ({errorText(quote.error, "no market source answered")}).</p>;
  const tone = data.change > 0 ? "wa-up" : data.change < 0 ? "wa-down" : "";
  return <div className="wa-quote">
    <div className="wa-px">{fmtPrice(data.price)} <span className="wa-note">{data.currency || "currency unavailable"}</span></div>
    <div className={`mono ${tone}`}>{data.change >= 0 ? "+" : ""}{fmtPrice(data.change)} ({data.change_pct >= 0 ? "+" : ""}{data.change_pct.toFixed(2)}%)</div>
    <div className="wa-note">
      <Pv title="Delayed market data is display-only context; it is never filing evidence.">{data.is_synthetic ? "demo quote" : data.live ? "quote" : "delayed quote"}</Pv>{" "}
      observed {stamp(data.observed_at ?? stats?.quote_observed_at)}
    </div>
  </div>;
}

function YearRange({ stats }: { stats: ReturnType<typeof useStats> }) {
  if (stats.isLoading) return null;
  const range = stats.data?.ranges?.find((entry) => /52/.test(entry.label));
  if (!range) return <NotAvailable what="52-week range" reason={stats.isError ? errorText(stats.error, "market statistics unavailable") : "the market statistics source did not supply it"} />;
  const valid = [range.low, range.high, range.value].every(Number.isFinite) && range.high > range.low;
  // A display position on the bar only; no value is derived from it.
  const position = valid ? Math.max(0, Math.min(100, (range.value - range.low) / (range.high - range.low) * 100)) : null;
  return <div className="wa-range" role="group" aria-label={`52-week range ${range.low} to ${range.high} ${range.currency}`}>
    <div className="wa-row wa-between wa-note"><span>52-week low {fmtPrice(range.low)}</span><span>high {fmtPrice(range.high)} {range.currency}</span></div>
    {position !== null && <div className="wa-rng" aria-hidden="true"><i style={{ left: `calc(${position.toFixed(1)}% - 1px)` }} /></div>}
    <div className="wa-note">Statistics as of {stamp(stats.data?.as_of ?? stats.data?.retrieved_at)}</div>
  </div>;
}

function pickEvent(data: CalendarOut, issuer: string): { event: EarningsEvent; upcoming: boolean } | null {
  const mine = data.earnings.filter((event) => sameIssuer(event.ticker, issuer));
  const upcoming = mine.filter((event) => event.status !== "reported" && (event.date_end ?? event.date) >= data.as_of)
    .sort((a, b) => a.date.localeCompare(b.date))[0];
  if (upcoming) return { event: upcoming, upcoming: true };
  const reported = mine.filter((event) => event.status === "reported").sort((a, b) => b.date.localeCompare(a.date))[0];
  return reported ? { event: reported, upcoming: false } : null;
}

function PrintCard({ issuer, stats, open }: { issuer: string; stats: StatsOut | undefined; open: (fn: FnCode) => void }) {
  const calendar = useWorkspaceQuery<CalendarOut>(`/api/calendar?tickers=${encodeURIComponent(issuer)}`);
  if (calendar.isLoading) return <div className="wa-card"><Loading what="calendar dates" /></div>;
  if (calendar.isError || !calendar.data) return <div className="wa-card"><Failure what="Calendar dates" error={calendar.error} onRetry={() => void calendar.refetch()} /></div>;
  const picked = calendar.data.availability === "unavailable" ? null : pickEvent(calendar.data, issuer);
  const estimate = stats?.earnings_estimate;
  if (!picked) {
    return <div className="wa-card">
      <span className="wa-h">Next print</span>
      <span className="wa-sub">{calendar.data.availability === "unavailable" ? calendar.data.message : `No scheduled or recent print for ${issuer} in the calendar sources.`}</span>
      {estimate && <span className="wa-note">Market-data provider estimate: {dateLabel(estimate.date)}{estimate.date_end ? ` to ${dateLabel(estimate.date_end)}` : ""} · {estimate.note}</span>}
    </div>;
  }
  const { event, upcoming } = picked;
  return <div className={`wa-card${upcoming ? " hl" : ""}`}>
    <div className="wa-row wa-between"><span className="wa-h">{upcoming ? "Next print" : "Last print"} · {event.fiscal_period}</span>
      <span className={`wa-pill ${upcoming ? "live" : "ok"}`}>{upcoming ? (event.status === "confirmed" ? "Confirmed" : "Expected") : "Reported"}</span></div>
    <div className="wa-sub"><b className="mono">{dateLabel(event.date)}</b>{event.date_end ? ` to ${dateLabel(event.date_end)}` : ""} · {event.time}</div>
    <div className="wa-note">{event.source_name ? `Schedule: ${event.source_name}` : "Schedule source unnamed"}{event.retrieved_at ? ` · checked ${stamp(event.retrieved_at)}` : ""}</div>
    <div className="wa-row"><button type="button" className="wa-btn" onClick={() => open("EVT")}>Open EVT</button><button type="button" className="wa-btn" onClick={() => open("ERN")}>History</button></div>
  </div>;
}

function inputLine(input: ValuationPerformanceOut["valuations"][number]["inputs"][number]): string {
  const when = input.source_kind === "market" ? `observed ${stamp(input.observed_at)}` : input.period_start ? `${input.period_start} to ${input.period_end}` : input.period_end ? `as of ${input.period_end}` : "period unavailable";
  const value = input.value === null || input.value === undefined ? "unavailable" : `${input.value.toLocaleString("en-US", { maximumFractionDigits: 6 })} ${input.unit}`;
  return `${input.label}: ${value} · ${when} · ${input.source_kind}${input.evidence_id ? ` · evidence ${input.evidence_id}` : ""}`;
}

type Figure = ValuationPerformanceOut["valuations"][number];

/** A server multiple or yield at display precision; the exact value is in its inputs detail. */
function figureText(figure: Figure): string {
  const value = figure.value as number;
  return figure.display === "percent" ? `${(value * 100).toFixed(2)}%` : `${value.toFixed(2)}×`;
}

function KeyStats({ issuer, enabled }: { issuer: string; enabled: boolean }) {
  const query = useValuationPerformance(issuer, enabled);
  const [open, setOpen] = useState<string | null>(null);
  if (!enabled) return null;
  if (query.isLoading) return <Loading what="market cap and multiples" />;
  if (query.isError || !query.data) return <Failure what="Market cap and multiples" error={query.error} onRetry={() => void query.refetch()} />;
  const data = query.data;
  if (data.ticker && !sameIssuer(data.ticker, issuer)) return <Failure what="Market cap and multiples" error={new Error("The response does not match this issuer.")} />;
  const market = data.market;
  const wanted = ["pe", "ps", "ev_ebitda", "fcf_yield"];
  const figures = wanted.map((key) => data.valuations.find((figure) => figure.key === key)).filter((figure) => figure !== undefined);
  return <dl className="wa-kv">
    <dt>Market cap</dt>
    {market.market_cap ? <dd>{formatHeadlineMoney(market.market_cap)} <Pv title={market.message}>{`${market.source} · quote ${stamp(market.observed_at)}`}</Pv></dd>
      : <dd className="wa-na-cell">unavailable · {market.message || market.source}</dd>}
    <dt>Enterprise value</dt>
    <dd className="wa-na-cell">not shown standalone (EV-bridge definition pending approval); EV/EBITDA lists its dated inputs</dd>
    {figures.map((figure) => {
      const expanded = open === figure.key;
      const detailId = `des-${figure.key}-inputs`;
      const missing = figure.value === null || figure.value === undefined;
      return [
        <dt key={`${figure.key}-t`}>{figure.label} · TTM</dt>,
        <dd key={`${figure.key}-v`} className={missing ? "wa-na-cell" : undefined}>
          {missing ? `unavailable · ${figure.reason ?? "missing input"}` : figureText(figure)}
          <button type="button" className="wa-pv" aria-expanded={expanded} aria-controls={detailId} onClick={() => setOpen(expanded ? null : figure.key)}>inputs</button>
          {/* Each number shows its sources and dates without hover (A12). */}
          {!missing && <span className="wa-src">{inputsProvenance(figure.inputs)}</span>}
        </dd>,
        expanded ? <dd key={`${figure.key}-d`} id={detailId} className="wa-detail"><code>{figure.formula}</code>{!missing && <span> · server value {figure.value}</span>}<ul>{figure.inputs.map((input) => <li key={input.label}>{inputLine(input)}</li>)}</ul></dd> : null,
      ];
    })}
    <dt>P/E · NTM</dt><dd className="wa-na-cell">not available ({CONSENSUS})</dd>
    <dt>EV / NTM revenue</dt><dd className="wa-na-cell">not available ({CONSENSUS})</dd>
  </dl>;
}

const TILE_KEYS: readonly (readonly [MetricKey, string])[] = [["revenue", "Revenue"], ["net_income", "Net income"], ["eps", "Diluted EPS"], ["gross_margin", "Gross margin"]];

function tileValue(key: MetricKey, overview: OverviewOut): { value: string | null; yoy: number | null } {
  if (key === "revenue") return { value: overview.revenue_b === null ? null : fmtBillions(overview.revenue_b), yoy: overview.revenue_yoy };
  if (key === "net_income") return { value: overview.net_income_b === null ? null : fmtBillions(overview.net_income_b), yoy: overview.net_income_yoy };
  if (key === "eps") return { value: overview.eps === null ? null : fmtEps(overview.eps), yoy: overview.eps_yoy };
  return { value: overview.gross_margin === null ? null : fmtPct(overview.gross_margin), yoy: null };
}

/** The tile's filed period and, for y/y, the compared year-ago period, from the server. */
function tilePeriods(metric: MetricKey, overview: OverviewOut): { period: string | null; prior: string | null } {
  const comparison = metric === "gross_margin" ? null : overview.metric_comparisons?.[metric] ?? null;
  const current = comparison?.current;
  const provenance = overview.metric_provenance?.[metric] ?? null;
  const period = current?.period_end ? periodText(current.period_start, current.period_end) : provenance?.period_end ? `period ended ${provenance.period_end}` : null;
  const prior = comparison?.prior?.period_end ? periodText(comparison.prior.period_start, comparison.prior.period_end) : null;
  return { period, prior };
}

function MetricTile({ issuer, metric, label, overview }: { issuer: string; metric: MetricKey; label: string; overview: OverviewOut }) {
  const series = useMetricSeries(issuer, metric, true);
  const { value, yoy } = tileValue(metric, overview);
  const provenance = overview.metric_provenance?.[metric] ?? null;
  const { period, prior } = tilePeriods(metric, overview);
  const badge = `${provenance?.form ?? overview.source}${provenance?.filed_date ? ` · ${provenance.filed_date}` : overview.filed_date ? ` · ${overview.filed_date}` : ""}`;
  const sourceName = [provenance?.form, provenance?.accession ? `accession ${provenance.accession}` : null, provenance?.filed_date ? `filed ${provenance.filed_date}` : null,
    period, provenance?.formula ? `formula ${provenance.formula}` : null].filter(Boolean).join(", ");
  const points = series.data && sameIssuer(series.data.ticker, issuer) ? series.data.points : [];
  const reason = overview.metric_unavailable_reasons?.[metric];
  return <div className="wa-tile">
    <span className="lbl">{label} · {overview.period}</span>
    <span className="vrow"><span className="v">{value ?? "—"}</span>
      <Spark values={points.map((point) => point.value)} label={`${label} series from ${series.data?.source ?? "the filings source"}, ${points[0]?.period ?? ""} to ${points.at(-1)?.period ?? ""}`} /></span>
    <span className="c">
      {value === null ? <span>{reason ?? "Not reported for this period"}</span> : <>
        {yoy !== null && <span className={`wa-delta ${yoy >= 0 ? "up" : "down"}`}>{deltaText(yoy)} y/y</span>}
        {metric === "gross_margin" && overview.gross_margin_pp !== null && <span className="wa-delta">{overview.gross_margin_pp >= 0 ? "+" : ""}{overview.gross_margin_pp.toFixed(1)} pp y/y</span>}
        {provenance?.accession
          ? <button type="button" className="wa-pv" aria-label={`Open ${label} source in CF: ${sourceName}`} title={provenance.source ?? overview.source}
            onClick={() => openTargetInTerminal({ ticker: issuer, accession: provenance.accession!, form: provenance.form ?? undefined })}>{badge}</button>
          : <Pv title={overview.source}>{badge}</Pv>}
        <span className="wa-src">{period ?? "period dates not supplied"}{prior ? ` · y/y vs ${prior}` : ""}</span>
      </>}
    </span>
  </div>;
}

function MetricTiles({ issuer }: { issuer: string }) {
  const overview = useOverview(issuer, true);
  if (overview.isLoading) return <Loading what="filed headline metrics" />;
  if (overview.isError || !overview.data) return <Failure what="Filed headline metrics" error={overview.error} onRetry={() => void overview.refetch()} />;
  if (!sameIssuer(overview.data.ticker, issuer)) return <Failure what="Filed headline metrics" error={new Error("The response does not match this issuer.")} />;
  const data = overview.data;
  if ([data.revenue_b, data.net_income_b, data.eps, data.gross_margin].every((value) => value === null)) {
    return <Empty title={`No filed headline metrics for ${issuer}.`}>{data.source}{data.metric_unavailable_reasons?.revenue ? ` · ${data.metric_unavailable_reasons.revenue}` : ""}</Empty>;
  }
  return <div className="wa-tiles">{TILE_KEYS.map(([key, label]) => <MetricTile key={key} issuer={issuer} metric={key} label={label} overview={data} />)}</div>;
}

export function DESWindow() {
  const scope = useWindowScope();
  const { issuer } = scope;
  const company = useCompany(issuer);
  const quote = useQuote(issuer);
  const stats = useStats(issuer);
  const open = (fn: FnCode) => useTerminalStore.getState().openFunction(fn, { from: scope.uid, link: scope.link, pin: scope.pin });
  const statsData = stats.isError ? undefined : stats.data;
  const companyData = company.isError ? undefined : company.data;
  const sector = [statsData?.exchange, statsData?.profile.sector, statsData?.profile.industry].filter(Boolean).join(" · ");
  return <div className="wa wa-des">
    <div className="wa-row wa-between">
      <div style={{ minWidth: 0 }}>
        <Identity issuer={issuer} company={company} />
        {sector && <div className="wa-note">{sector}</div>}
      </div>
      <div style={{ textAlign: "right" }}><Quote quote={quote} stats={statsData} /></div>
    </div>
    {companyData && <CoverageNote company={companyData} />}
    <YearRange stats={stats} />
    <div className="wa-cols2">
      <PrintCard issuer={issuer} stats={statsData} open={open} />
      <KeyStats issuer={issuer} enabled={Boolean(companyData)} />
    </div>
    <span className="wa-h">Filed headline metrics</span>
    {companyData ? <MetricTiles issuer={issuer} /> : company.isLoading ? null : <p className="wa-na">Filed metrics wait for the company record.</p>}
    {/* What the sources hold for this issuer, before a question is asked (S4.6). */}
    <CoverageSummary ticker={issuer} variant="terminal" gapLimit={4} />
    <span className="wa-h">Open linked windows</span>
    <div className="wa-hot" role="group" aria-label="Open linked windows">
      {HOT.map(([fn, label]) => <button key={fn} type="button" onClick={() => open(fn)} aria-label={`Open ${fn} ${label} for ${issuer}`}><b>{fn}</b>{label}</button>)}
    </div>
    <details className="wa-defs"><summary>Definitions and sources</summary>
      <p>Each value carries its own date. The quote is delayed display-only market data. Market cap is the market-data provider's figure at its observation time. TTM multiples are computed on the server from the dated inputs listed under each figure; a missing or mismatched input leaves the figure unavailable with the server's reason. NTM multiples need consensus estimates, which are not in this product's sources yet. Sparklines plot the filings source's series for that metric and are not projections.</p>
    </details>
  </div>;
}
