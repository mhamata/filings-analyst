import type { Citation, Report } from "../../api/answers";
import { safeSourceUrl } from "../documents/SourceLink";
import { normalizeCitation } from "../research/store";
import { citationInputs, conflictingCitationFields, printReferences } from "./printReferences";

export function PrintSources({ citations, synthetic, report }: { citations: Citation[]; synthetic: boolean; report?: Report | null }) {
  const references = printReferences(citations, report);
  if (!references.length) return null;
  return <section className="footnotes" aria-label="Printed source references"><h3>{synthetic ? "Synthetic demo references" : "Source references"}</h3>
    {references.map(({ citation: raw, note }, index) => {
      const citation = normalizeCitation(raw);
      const texts = [...new Set([raw.evidence_span?.text, raw.snippet].filter((value): value is string => typeof value === "string" && value.length > 0))];
      if (!citation) return <div key={index}><p>[{String(raw.n)}] Source details unavailable.</p>{note && <p>{note}</p>}{texts.map((text, position) => <p key={position}>{text}</p>)}</div>;
      const url = safeSourceUrl(citation.source_url ?? citation.url);
      const periodStart = citation.evidence_span?.start_date ?? citation.start_date;
      const periodEnd = citation.evidence_span?.period_end ?? citation.period_end ?? citation.period ?? citation.period_label;
      const conflict = conflictingCitationFields(raw);
      return <div key={`${citation.n}-${index}`} className="print-source">
        <strong>[{citation.n}] {citation.header ?? citation.metric ?? "Evidence"}</strong>
        {note && <p>{note}</p>}
        <p>{[citation.ticker ?? citation.company, citation.form, citation.accession, citation.section].filter(Boolean).join(" · ")}</p>
        <p>Period: {typeof periodStart === "string" && periodStart ? `${periodStart} to ` : ""}{periodEnd ?? "Unavailable"}{citation.filed_date ? ` · Filed ${citation.filed_date}` : ""}</p>
        {citation.value != null ? <p>Exact value: {citation.value} {citation.unit}</p> : /^(F|D|T)\d+$/i.test(String(citation.n)) && <p>Exact value: Unavailable in this source record</p>}
        {citation.formula ? <p>Formula: {citation.formula} · Inputs: {citationInputs(citation).join(", ")}</p>
          : (citation.derived || citation.evidence_span?.kind === "derived_fact" || /^D/i.test(String(citation.n))) && <p>Derived formula: Unavailable in the supplied source records.</p>}
        {conflict && <pre>{JSON.stringify(conflict, null, 2)}</pre>}
        {texts.map((text, position) => <p key={position}>{text}</p>)}
        {url && <a href={url}>{url}</a>}
      </div>;
    })}
  </section>;
}
