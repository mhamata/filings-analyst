import { useState } from "react";
import { SourceLink } from "../documents/SourceLink";
import { openStandaloneEvidence } from "../evidence/open";
import type { CompanyDisclosuresOut, DisclosureNarrativeMetric } from "./models";
import { downloadNarrativeDisclosure } from "./narrative-export";
import { hasNarrativeSource, NARRATIVE_BASES, narrativeAmount } from "./narrative";

function NarrativeMetric({ metric }: { metric: DisclosureNarrativeMetric }) {
  const amount = narrativeAmount(metric);
  const canOpen = hasNarrativeSource(metric);
  return <article className="narrative-metric" aria-label={`${metric.label} · ${metric.period_label}`}>
    <header><h4>{metric.label}</h4><strong>{amount === null ? "Unverified" : metric.printed}</strong></header>
    <p className="narrative-period">{metric.period_label}<span>{NARRATIVE_BASES[metric.period_basis]}</span></p>
    {amount !== null && <p className="narrative-amount">{amount}</p>}
    {amount === null && <p className="narrative-unavailable">{metric.reason ?? "The reported value or measurement basis could not be verified. Inspect the filing wording below."}</p>}
    <details className="narrative-quote"><summary>Read the filing wording</summary><blockquote>{metric.source_quote}</blockquote>
      {amount === null && <p>As printed: {metric.printed}</p>}
      {metric.notes.length > 0 && <ul>{metric.notes.map((note) => <li key={note}>{note}</li>)}</ul>}</details>
    <div className="disclosure-source-actions"><button type="button" className="disclosure-source" disabled={!canOpen}
      onClick={() => openStandaloneEvidence(metric.bundle, metric.evidence_id)} aria-label={`Open ${metric.label} ${metric.period_label} filing source`}>Open cited passage</button>
      <SourceLink url={metric.filing.source_url} /></div>
    {!canOpen && <p className="source-note">The exact passage source is unavailable or conflicts with this filing. The original filing link remains available when supplied.</p>}
  </article>;
}

export function NarrativeMetrics({ data, metrics }: { data: CompanyDisclosuresOut; metrics: DisclosureNarrativeMetric[] }) {
  const [exportNote, setExportNote] = useState<string | null>(null);
  if (!metrics.length) return null;
  const exportMetrics = () => {
    try { downloadNarrativeDisclosure(data, metrics); setExportNote("CSV downloaded with the reported metrics, measurement periods and filing sources."); }
    catch { setExportNote("The reported metrics CSV could not be downloaded. Please retry."); }
  };
  return <section className="narrative-metrics" aria-label="Operating metrics reported in filing text">
    <header><div><h3>Reported operating metrics</h3><p>Figures stated in this filing's text, with their own measurement periods.</p></div>
      <button type="button" onClick={exportMetrics}>Export metrics CSV</button></header>
    <p className="source-note">{metrics[0].filing.form} · Filed {metrics[0].filing.filing_date} · Accession {metrics[0].filing.accession}</p>
    {exportNote && <p role="status">{exportNote}</p>}
    <div className="narrative-metric-list">{metrics.map((metric) => <NarrativeMetric key={metric.id} metric={metric} />)}</div>
  </section>;
}
