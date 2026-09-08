import { useState } from "react";
import { SourceLink } from "../documents/SourceLink";
import { openStandaloneEvidence } from "../evidence/open";
import type { CompanyDisclosuresOut, DisclosureNarrativeMetric } from "./models";
import { hasNarrativeSource, NARRATIVE_BASES, narrativeAmount } from "./narrative";
import { buildNarrativeHistory, MAX_NARRATIVE_HISTORY_PERIODS, narrativeHistoryObservationKey } from "./narrative-history";
import { downloadNarrativeHistory } from "./narrative-history-export";

function HistoryObservation({ metric, version, versions }: { metric: DisclosureNarrativeMetric; version: number; versions: number }) {
  const amount = narrativeAmount(metric);
  const canOpen = hasNarrativeSource(metric);
  return <article className="narrative-metric" aria-label={`${metric.label} · ${metric.period_label} · ${metric.filing.accession}`}>
    <strong>{amount === null ? "Unverified" : metric.printed}</strong>
    {amount !== null && <small>{amount}</small>}
    {amount === null && <p>{metric.reason ?? "The reported value or measurement basis could not be verified."}</p>}
    <p>{versions > 1 ? `Source version ${version} of ${versions} · ` : ""}{metric.filing.form} · Filed {metric.filing.filing_date}
      <small>Accession {metric.filing.accession}</small><small>{metric.filing.filename}</small></p>
    <details className="narrative-quote"><summary>Read the filing wording</summary><blockquote>{metric.source_quote}</blockquote>
      <p>As printed: {metric.printed}</p><p>{metric.period_label} · {NARRATIVE_BASES[metric.period_basis]}</p>
      {metric.notes.length > 0 && <ul>{metric.notes.map((note, index) => <li key={index}>{note}</li>)}</ul>}</details>
    <div className="disclosure-source-actions"><button type="button" className="disclosure-source" disabled={!canOpen}
      aria-label={`Open ${metric.label} ${metric.period_label} ${metric.filing.accession} filing source`}
      onClick={() => openStandaloneEvidence(metric.bundle, metric.evidence_id)}>Open cited passage</button>
      <SourceLink url={metric.filing.source_url} /></div>
    {!canOpen && <p className="source-note">The exact passage source is unavailable or conflicts with this filing.</p>}
  </article>;
}

export function NarrativeHistory({ data }: { data: CompanyDisclosuresOut }) {
  const [exportNote, setExportNote] = useState<string | null>(null);
  const history = buildNarrativeHistory(data);
  if (!history.metrics.length) return null;
  const exportHistory = () => {
    try { downloadNarrativeHistory(data, history.metrics); setExportNote("CSV downloaded with all returned metric observations, including older periods, unverified readings and complete filing source records."); }
    catch { setExportNote("The metric history CSV could not be downloaded. Please retry."); }
  };
  return <section className="narrative-metrics disclosure-comparison" aria-label="Operating metric history">
    <header><div><h3>Operating metric history</h3><p>Up to {MAX_NARRATIVE_HISTORY_PERIODS} latest reported periods for each type of measure. Each filing version stays separate.</p></div>
      <button type="button" onClick={exportHistory}>Export full metric history CSV</button></header>
    <p>Full-history export includes all {history.metrics.length} available records, including older periods and unverified readings.</p>
    <details className="disclosure-context"><summary>How metric history is compared</summary>
      <p>Monthly averages, quarterly and annual growth rates, quarterly and annual revenue, and dated balances stay separate. Periods come from the cited sources; absent quarters are not filled or inferred.</p>
      <p>Repeated observations retain every filing version. Equal labels do not establish an unchanged definition; inspect the filing wording and notes. No growth or other comparison is calculated across these observations.</p>
    </details>
    {exportNote && <p role="status">{exportNote}</p>}
    {history.groups.map((group) => <section key={group.basis} aria-label={NARRATIVE_BASES[group.basis]}>
      <h3>{NARRATIVE_BASES[group.basis]}</h3>
      {group.omittedPeriods > 0 && <p role="note">Showing {group.periods.length} reported periods. {group.omittedPeriods} older period{group.omittedPeriods === 1 ? " remains" : "s remain"} available in the original filing views and the full-history CSV.</p>}
      <div className="disclosure-scroll" role="region" aria-label={`${NARRATIVE_BASES[group.basis]} history`} tabIndex={0}>
        <table><caption>Reported observations with their original periods. Select a cited passage to inspect the exact filing version.</caption>
          <thead><tr><th scope="col">Reported metric</th>{group.periods.map((period) => <th scope="col" key={period.key}>{period.label}</th>)}</tr></thead>
          <tbody>{group.rows.map((row) => <tr key={row.key}><th scope="row">{row.label}<small>Unit: {row.unit ?? "Unverified"}</small></th>
            {group.periods.map((period) => {
              const observations = row.observations.get(period.key) ?? [];
              return <td key={period.key}>{observations.length ? observations.map((metric, index) => <HistoryObservation
                key={`${narrativeHistoryObservationKey(metric)}-${index}`} metric={metric} version={index + 1} versions={observations.length} />)
                : <span className="disclosure-missing">No observation available<small>Does not establish non-disclosure or discontinuation.</small></span>}</td>;
            })}</tr>)}</tbody>
        </table>
      </div>
    </section>)}
    {history.unaligned.length > 0 && <section aria-label="Unverified or unaligned metric observations"><h3>Observations outside the period tables</h3>
      <p>These readings lack verified measurement context or a period that can be placed in the history tables. Their source wording remains available.</p>
      <div className="narrative-metric-list">{history.unaligned.map((metric, index) => <div key={`${narrativeHistoryObservationKey(metric)}-${index}`}>
        <h4>{metric.label} · {metric.period_label}</h4><HistoryObservation metric={metric} version={1} versions={1} /></div>)}</div>
    </section>}
  </section>;
}
