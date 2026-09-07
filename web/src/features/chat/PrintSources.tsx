import type { Citation } from "../../api/answers";
import { safeSourceUrl } from "../documents/SourceLink";
import { normalizeCitation } from "../research/store";

export function PrintSources({ citations, synthetic }: { citations: Citation[]; synthetic: boolean }) {
  if (!citations.length) return null;
  return <section className="footnotes" aria-label="Printed source references"><h3>{synthetic ? "Synthetic demo references" : "Source references"}</h3>
    {citations.map((raw, index) => {
      const citation = normalizeCitation(raw);
      if (!citation) return <p key={index}>[{String(raw.n)}] Source details unavailable.</p>;
      const url = safeSourceUrl(citation.source_url ?? citation.url);
      return <div key={`${citation.n}-${index}`} className="print-source">
        <strong>[{citation.n}] {citation.header ?? citation.metric ?? "Evidence"}</strong>
        <p>{[citation.ticker ?? citation.company, citation.form, citation.accession, citation.section].filter(Boolean).join(" · ")}</p>
        <p>Period: {citation.period_end ?? citation.period ?? "Unavailable"}{citation.filed_date ? ` · Filed ${citation.filed_date}` : ""}</p>
        {citation.value != null ? <p>Exact value: {citation.value} {citation.unit}</p> : /^(F|D|T)\d+$/i.test(String(citation.n)) && <p>Exact value: Unavailable in this source record</p>}
        {citation.formula && <p>Formula: {citation.formula} · Inputs: {(citation.inputs ?? []).join(", ")}</p>}
        {(citation.evidence_span?.text || citation.snippet) && <p>{citation.evidence_span?.text || citation.snippet}</p>}
        {url && <a href={url}>{url}</a>}
      </div>;
    })}
  </section>;
}
