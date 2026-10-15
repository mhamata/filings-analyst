// Source coverage summary for one issuer, shared by the classic company view
// and the terminal DES window: counts by class over the window (8 fiscal
// quarters and 3 fiscal years, plus company-level sources), the top gaps with
// their plain reasons and as-of dates, withheld periods, and the as-of dates
// of the corpus, the XBRL facts and the cached SEC filing calendar. Every
// value comes from the server; nothing is recomputed here.
import { ApiError } from "../../api/client";
import { useCoverage } from "../../api/queries";
import { CLASS_LABELS, CLASS_ORDER, type CompanyCoverageOut, type CoverageGap } from "./models";
import "./coverage.css";

type Variant = "classic" | "terminal";

function errorMessage(error: unknown): string {
  return error instanceof Error && error.message ? error.message : "The coverage source did not answer.";
}

function gapWhere(gap: CoverageGap): string {
  return gap.period_label ?? gap.period_key ?? "company level";
}

function Counts({ data, ticker }: { data: CompanyCoverageOut; ticker: string }) {
  const counts = data.counts;
  if (!counts) return null;
  const total = CLASS_ORDER.reduce((sum, cls) => sum + counts[cls], 0);
  return <ul className="cov-counts" aria-label={`${ticker} coverage cells by class, ${total} cells`}>
    {CLASS_ORDER.map((cls) => <li key={cls} className={`cov-count cov-${cls}`}><b className="mono">{counts[cls]}</b> {CLASS_LABELS[cls]}</li>)}
  </ul>;
}

function AsOf({ data }: { data: CompanyCoverageOut }) {
  const asOf = data.as_of;
  if (!asOf) return null;
  return <p className="cov-asof">
    Corpus filings through <b className="mono">{asOf.corpus_max_filing_date ?? "unknown"}</b>
    {" · "}XBRL facts filed through <b className="mono">{asOf.periodic_facts_max_filed ?? "none stored"}</b>
    {" · "}SEC filing calendar {asOf.submissions_fetched_at ? <>fetched <b className="mono">{asOf.submissions_fetched_at.slice(0, 10)}</b></> : "not cached"}
    {" · "}assessed <b className="mono">{asOf.today}</b>
  </p>;
}

function Gaps({ data, limit }: { data: CompanyCoverageOut; limit: number }) {
  const gaps = (data.gaps ?? []).slice(0, limit);
  if (!gaps.length) return <p className="cov-note">No gaps: every window cell is supported.</p>;
  return <>
    <ol className="cov-gaps" aria-label="Top coverage gaps">
      {gaps.map((gap, index) => <li key={`${gap.source}-${gap.period_key ?? "co"}-${index}`}>
        <span className={`cov-tag cov-${gap.class}`}>{CLASS_LABELS[gap.class]}</span>
        <span className="cov-what"><b>{gap.label}</b> · {gapWhere(gap)}</span>
        <span className="cov-why">{gap.reason}</span>
        <span className="cov-when">{gap.as_of ? `as of ${gap.as_of}` : "date unavailable"} · <code>{gap.class}.{gap.rule}</code></span>
      </li>)}
    </ol>
    {data.gap_total > gaps.length && <p className="cov-note">{data.gap_total - gaps.length} more gaps in the window are not listed here.</p>}
  </>;
}

function Withheld({ data }: { data: CompanyCoverageOut }) {
  const rows = data.withheld ?? [];
  if (!rows.length) return <p className="cov-note">No periods withheld.</p>;
  return <details className="cov-details">
    <summary>Withheld periods ({rows.length})</summary>
    <ul className="cov-withheld">{rows.map((row, index) => <li key={`${row.period_key}-${row.what}-${index}`}>
      <b>{row.period_label ?? row.period_key}</b> · {row.what} · <code>{row.rule}</code>
      <span className="cov-why">{row.reason}</span>
    </li>)}</ul>
  </details>;
}

function Rules({ data }: { data: CompanyCoverageOut }) {
  const rules = Object.entries(data.rules ?? {});
  if (!rules.length) return null;
  return <details className="cov-details">
    <summary>What the classes and rules mean</summary>
    <dl className="cov-rules">{rules.map(([rule, meaning]) => [<dt key={`${rule}-t`}><code>{rule}</code></dt>, <dd key={`${rule}-d`}>{meaning}</dd>])}</dl>
  </details>;
}

export function CoverageSummary({ ticker, variant, gapLimit = 5 }: { ticker: string; variant: Variant; gapLimit?: number }) {
  const query = useCoverage(ticker);
  const label = `Source coverage for ${ticker}`;
  const head = <h3 className="cov-h">Source coverage</h3>;
  let body;
  if (query.isLoading) {
    body = <p className="cov-state" role="status">Loading source coverage…</p>;
  } else if (query.isError || !query.data) {
    body = query.error instanceof ApiError && query.error.status === 404
      ? <p className="cov-state cov-na" role="status"><b>Source coverage</b>: not available ({errorMessage(query.error)})</p>
      : <div className="cov-state cov-failure" role="status"><b>Source coverage could not load.</b> <span>{errorMessage(query.error)}</span>
        <button type="button" className={variant === "terminal" ? "wa-btn" : "btn"} onClick={() => void query.refetch()}>Retry</button></div>;
  } else if (query.data.ticker.toUpperCase() !== ticker.toUpperCase()) {
    body = <p className="cov-state cov-failure" role="status">The coverage response does not match {ticker}.</p>;
  } else if (query.data.availability !== "assessed") {
    body = <p className="cov-state cov-na" role="status"><b>Source coverage</b>: not available ({query.data.message})</p>;
  } else {
    const data = query.data;
    body = <>
      <Counts data={data} ticker={ticker} />
      <p className="cov-note">Cells over the window of 8 fiscal quarters and 3 fiscal years, each source checked per period, plus company-level sources.</p>
      {data.calendar?.status !== "cached" && <p className="cov-notice" role="note">{data.calendar?.reason ?? data.message}</p>}
      {data.analysis_error && <p className="cov-notice" role="note">Statement analysis failed: {data.analysis_error}</p>}
      <Gaps data={data} limit={gapLimit} />
      <Withheld data={data} />
      <AsOf data={data} />
      <Rules data={data} />
    </>;
  }
  return <section className={`cov cov-${variant}`} aria-label={label} data-testid="coverage-summary">{head}{body}</section>;
}
