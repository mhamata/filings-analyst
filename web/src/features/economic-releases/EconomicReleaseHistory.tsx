import { SourceLink } from "../documents/SourceLink";
import { releasePublication, releaseTime, stageLabel, type ReleaseFamily } from "./models";
import { EconomicReleaseDetail } from "./EconomicReleaseDetail";
import { EconomicAttachAction } from "../research/EconomicAttachAction";
import { CalendarResearchAction } from "../research/CalendarResearchAction";
import { useEconomicReleases } from "./useEconomicReleases";
import { useEconomicReleaseState } from "./state";
import "./economic-releases.css";

// One labelled picker keeps each release family independently selectable,
// including when an unrelated schedule or publisher is unavailable.
const RELEASE_FAMILIES: Array<[ReleaseFamily, string]> = [
  ["gdp", "GDP"], ["personal_income", "Income & PCE"], ["cpi", "CPI"], ["ppi", "PPI"],
  ["employment", "Employment"], ["jobless_claims", "Jobless claims"],
  ["retail_sales", "Retail sales"], ["housing_starts", "Housing starts"],
  ["durable_goods", "Durable goods"], ["fomc", "FOMC"],
  ["michigan_sentiment", "Michigan sentiment"],
];
// Detail rendering is shared with embedded investigation vintages; the
// displayed source values and revision explanations remain unchanged.
export function EconomicReleaseHistory() {
  const { family, selected } = useEconomicReleaseState();
  const query = useEconomicReleases(family);
  const data = !query.isError && query.data?.family === family ? query.data : null;
  const feedOnly = Boolean(data?.releases.length && data.releases.every((release) => release.publication_basis === "feed_entry"));
  const pageOnly = Boolean(data?.releases.length && data.releases.every((release) => release.publication_basis === "official_page_snapshot"));
  const current = data?.releases.find((release) => release.id === selected[family]) ?? data?.releases[0];
  return <section className="economic-release-history" aria-label="Published economic readings"><header className="economic-release-header"><div><h2>Published economic readings</h2><p>Inspect publisher figures, with earlier estimates and prior periods where the source supplies them.</p></div>
    <div role="group" aria-label="Economic release family">{RELEASE_FAMILIES.map(([value, label]) => <button key={value} type="button" aria-pressed={family === value} onClick={() => useEconomicReleaseState.setState({ family: value })}>{label}</button>)}</div></header>
    {query.isLoading ? <p role="status">Loading published agency readings…</p> : query.isError ? <div role="alert"><p>{query.error instanceof Error ? query.error.message : "Release sources are unavailable."}</p><button type="button" onClick={() => void query.refetch()}>Retry release sources</button></div> : !data ? <p role="status">Waiting for this release family's sources.</p> : <>
      <div className="economic-release-coverage" role="note"><strong>{data.source}</strong><span>{feedOnly ? "Latest publisher feed summary" : pageOnly ? "Current official page snapshot" : "Release snapshots"}</span>{data.availability !== "healthy" && <><p>{data.message}</p>{data.notes.length > 0 && <ul>{data.notes.map((note) => <li key={note}>{note}</li>)}</ul>}</>}</div>
      {data.releases.length > 0 ? <><div className="economic-release-list" role="group" aria-label="Release publication history">{data.releases.map((release) => {
        const publication = releasePublication(release);
        const fromPage = release.publication_basis === "official_page_snapshot";
        return <button key={release.id} type="button" aria-pressed={current?.id === release.id}
          onClick={() => useEconomicReleaseState.setState({ selected: { ...selected, [family]: release.id } })}>
          {fromPage && <span>Current official page snapshot</span>}
          {publication.dateTime ? <time dateTime={publication.dateTime}>{release.publication_basis === "feed_entry" ? "Feed entry · " : ""}{publication.text}</time> : <span>{publication.text}</span>}
          {fromPage && <span>Retrieved {releaseTime(release.retrieved_at)}</span>}
          <strong>{release.reference_period_label}</strong><span>{stageLabel(release.estimate_stage)}{release.is_latest_release && !fromPage ? release.publication_basis === "feed_entry" ? " · latest listed entry" : " · latest listed release" : ""}</span>
        </button>;
      })}</div>{current && <><EconomicReleaseDetail release={current} /><EconomicAttachAction key={current.id} release={current} data={data} />
        <CalendarResearchAction key={`preparation-${current.id}`} source={{ kind: "economic", release: current, data }} /></>}</> : <p className="economic-release-empty" role="status">No verified published readings are available from this source selection.</p>}
      <details className="economic-release-provenance economic-coverage-details"><summary>Coverage and source status</summary><p>{data.message}</p><p>{data.coverage_note}</p>{data.availability === "healthy" && data.notes.length > 0 && <ul>{data.notes.map((note) => <li key={note}>{note}</li>)}</ul>}</details>
      <div className="economic-release-footer"><span>Sources checked {releaseTime(data.checked_at)}.{data.more_available ? data.family === "gdp" || data.family === "personal_income" ? " Earlier releases exist beyond this three-page view." : " Earlier releases exist beyond this view." : ""}</span><SourceLink url={data.source_url} /></div>
      </>}
  </section>;
}
