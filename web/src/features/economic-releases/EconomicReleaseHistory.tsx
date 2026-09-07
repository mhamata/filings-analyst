import { SourceLink } from "../documents/SourceLink";
import { BASIS_LABELS, readingValue, releaseTime, stageLabel, type EconomicReading, type EconomicRelease, type ReleaseFamily } from "./models";
import { useEconomicReleases } from "./useEconomicReleases";
import { useEconomicReleaseState } from "./state";
import "./economic-releases.css";

// One labelled picker keeps each release family independently selectable,
// including when an unrelated schedule or publisher is unavailable.
const RELEASE_FAMILIES: Array<[ReleaseFamily, string]> = [
  ["gdp", "GDP"], ["personal_income", "Income & PCE"], ["cpi", "CPI"],
  ["employment", "Employment"], ["jobless_claims", "Jobless claims"],
  ["retail_sales", "Retail sales"], ["housing_starts", "Housing starts"],
  ["durable_goods", "Durable goods"], ["fomc", "FOMC"],
];
const CENSUS_CURRENT_PDFS = [
  "https://www.census.gov/retail/marts/www/marts_current.pdf",
  "https://www.census.gov/construction/nrc/pdf/newresconst.pdf",
  "https://www.census.gov/manufacturing/m3/adv/pdf/durgd.pdf",
];

function Reading({ reading }: { reading: EconomicReading }) {
  const policy = reading.change_basis === "target_range";
  const weekly = reading.change_basis === "weekly_level" || reading.change_basis === "four_week_average";
  return <article className="economic-reading" aria-label={`${reading.label} ${BASIS_LABELS[reading.change_basis]}`}>
    <div className="economic-reading-heading"><h4>{reading.label}</h4><strong>{readingValue(reading.value, reading.unit, reading.change_basis, reading.upper_value)}</strong></div>
    <p className="economic-reading-basis">{BASIS_LABELS[reading.change_basis]}{policy ? "" : reading.seasonal_adjustment === "seasonally_adjusted" ? " · seasonally adjusted" : reading.seasonal_adjustment === "not_seasonally_adjusted" ? " · not seasonally adjusted" : " · seasonal adjustment not stated"}</p>
    {reading.change_basis === "annualized_monthly_level" && <p>This is the month's seasonally adjusted pace expressed as an annual rate, not the number of homes started during that month.</p>}
    {reading.reason && <p>{reading.reason}</p>}
    {reading.change_from_prior_period != null && <p><span>Change from prior {weekly ? "week" : "period"}: </span><strong>{reading.change_from_prior_period > 0 ? "+" : ""}{readingValue(reading.change_from_prior_period, reading.unit)}{reading.unit === "claims" ? " claims" : ""}</strong></p>}
    {reading.prior_period && <p><span>Prior {policy ? "decision" : "period"} · {reading.prior_period.period_label}: </span><strong>{readingValue(reading.prior_period.value, reading.unit, reading.change_basis, reading.prior_period.upper_value)}</strong><small>{reading.prior_period.note}</small>{reading.prior_period.source_url && reading.prior_period.published_at && <small>Published {releaseTime(reading.prior_period.published_at)} · <SourceLink url={reading.prior_period.source_url} label="Prior decision source ↗" /></small>}</p>}
    {reading.prior_period_unrevised && <p><span>Prior {weekly ? "week" : "period"} before revision · {reading.prior_period_unrevised.period_label}: </span><strong>{readingValue(reading.prior_period_unrevised.value, reading.unit, reading.change_basis, reading.prior_period_unrevised.upper_value)}</strong><small>{reading.prior_period_unrevised.note}</small></p>}
    {reading.prior_estimate && <p><span>Earlier estimate · {reading.prior_estimate.period_label} · {stageLabel(reading.prior_estimate.estimate_stage ?? "")}: </span><strong>{readingValue(reading.prior_estimate.value, reading.unit, reading.change_basis, reading.prior_estimate.upper_value)}</strong><small>{reading.prior_estimate.note}</small></p>}
    {reading.source_excerpt && <details className="economic-reading-excerpt"><summary>Read the supporting release text</summary><pre>{reading.source_excerpt}</pre></details>}
  </article>;
}

function ReleaseDetail({ release }: { release: EconomicRelease }) {
  const policy = release.reference_period_basis === "policy_decision";
  const fromFeed = release.publication_basis === "feed_entry";
  const currentPdfPublisher = !fromFeed && release.source_url === "https://www.dol.gov/ui/data.pdf" ? "DOL"
    : !fromFeed && ["https://www.bls.gov/news.release/pdf/empsit.pdf", "https://www.bls.gov/news.release/pdf/cpi.pdf"].includes(release.source_url) ? "BLS"
    : !fromFeed && CENSUS_CURRENT_PDFS.includes(release.source_url) ? "Census" : null;
  return <article className="economic-release-detail" aria-label="Selected published release"><header><h3>{release.title}</h3><span className="badge">{stageLabel(release.estimate_stage)}</span></header>
    <dl className="economic-release-dates"><div><dt>{fromFeed ? "Feed entry published" : "Published"}</dt><dd>{releaseTime(release.published_at)}</dd></div><div><dt>{policy ? "Decision date" : release.reference_period_basis === "reference_month" ? "Reference month" : "Period measured"}</dt><dd>{release.reference_period_label}{policy || release.reference_period_basis === "reference_month" ? "" : release.reference_period_basis === "week_ending" ? release.reference_period_end ? "" : " · exact week ending unverified" : release.reference_period_start && release.reference_period_end ? ` · ${release.reference_period_start} to ${release.reference_period_end}` : " · exact period dates unverified"}</dd></div></dl>
    {policy && release.effective_date && <p className="source-note">Effective date stated in the source: {release.effective_date}.</p>}
    {fromFeed && <p className="source-note">The feed timestamp is not the release announcement time. These figures come from the publisher's feed summary.</p>}
    <div className="economic-vintage-cue"><span>{fromFeed ? "Publisher feed snapshot · full-release revisions may differ" : policy ? "Dated policy decision · later decisions may differ" : "Dated release values · later revisions may differ"}</span><SourceLink url={release.source_url} label={fromFeed ? "Publisher feed ↗" : currentPdfPublisher ? "Publisher's current PDF ↗" : "Original source ↗"} />{fromFeed && <SourceLink url={release.release_url} label="Linked full release ↗" />}</div>
    {currentPdfPublisher && <p className="source-note">{currentPdfPublisher} replaces this PDF for each release. These readings reflect the dated PDF retrieved for this view; the link may show a newer release.</p>}
    <div className="economic-readings">{release.readings.map((reading) => <Reading key={reading.id} reading={reading} />)}</div>
    <details className="economic-release-provenance"><summary>Versions and revision policy</summary><p>{release.vintage_note}</p>{release.notes.length > 0 && <ul>{release.notes.map((note) => <li key={note}>{note}</li>)}</ul>}</details>
    <details className="economic-release-provenance"><summary>Source retrieval details</summary><p>Retrieved {releaseTime(release.retrieved_at)}{release.source_updated_at ? ` · source Last-Modified: ${release.source_updated_at}` : ""}</p><p>These agency readings provide economic context. They are separate from company filing evidence.</p></details>
  </article>;
}

export function EconomicReleaseHistory() {
  const { family, selected } = useEconomicReleaseState();
  const query = useEconomicReleases(family);
  const data = !query.isError && query.data?.family === family ? query.data : null;
  const feedOnly = Boolean(data?.releases.length && data.releases.every((release) => release.publication_basis === "feed_entry"));
  const current = data?.releases.find((release) => release.id === selected[family]) ?? data?.releases[0];
  return <section className="economic-release-history" aria-label="Published economic readings"><header className="economic-release-header"><div><h2>Published economic readings</h2><p>Inspect agency figures, with earlier estimates and prior periods where the source supplies them.</p></div>
    <div role="group" aria-label="Economic release family">{RELEASE_FAMILIES.map(([value, label]) => <button key={value} type="button" aria-pressed={family === value} onClick={() => useEconomicReleaseState.setState({ family: value })}>{label}</button>)}</div></header>
    {query.isLoading ? <p role="status">Loading published agency readings…</p> : query.isError ? <div role="alert"><p>{query.error instanceof Error ? query.error.message : "Release sources are unavailable."}</p><button type="button" onClick={() => void query.refetch()}>Retry release sources</button></div> : !data ? <p role="status">Waiting for this release family's sources.</p> : <>
      <div className="economic-release-coverage" role="note"><strong>{data.source}</strong><span>{feedOnly ? "Latest publisher feed summary" : "Release snapshots"}</span>{data.availability !== "healthy" && <><p>{data.message}</p>{data.notes.length > 0 && <ul>{data.notes.map((note) => <li key={note}>{note}</li>)}</ul>}</>}</div>
      {data.releases.length > 0 ? <><div className="economic-release-list" role="group" aria-label="Release publication history">{data.releases.map((release) => <button key={release.id} type="button" aria-pressed={current?.id === release.id}
        onClick={() => useEconomicReleaseState.setState({ selected: { ...selected, [family]: release.id } })}><time dateTime={release.published_at}>{release.publication_basis === "feed_entry" ? "Feed entry · " : ""}{releaseTime(release.published_at)}</time><strong>{release.reference_period_label}</strong><span>{stageLabel(release.estimate_stage)}{release.is_latest_release ? release.publication_basis === "feed_entry" ? " · latest listed entry" : " · latest listed release" : ""}</span></button>)}</div>{current && <ReleaseDetail release={current} />}</> : <p className="economic-release-empty" role="status">No verified published readings are available from this source selection.</p>}
      <details className="economic-release-provenance economic-coverage-details"><summary>Coverage and source status</summary><p>{data.message}</p><p>{data.coverage_note}</p>{data.availability === "healthy" && data.notes.length > 0 && <ul>{data.notes.map((note) => <li key={note}>{note}</li>)}</ul>}</details>
      <div className="economic-release-footer"><span>Sources checked {releaseTime(data.checked_at)}.{data.more_available ? data.family === "gdp" || data.family === "personal_income" ? " Earlier releases exist beyond this three-page view." : " Earlier releases exist beyond this view." : ""}</span><SourceLink url={data.source_url} /></div>
      </>}
  </section>;
}
