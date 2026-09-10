import { SourceLink } from "../documents/SourceLink";
import "./calendar-context.css";

export interface CalendarMetricEvidence {
  metric: "revenue" | "eps" | "revenue_yoy" | "growth_streak";
  period: string;
  period_end: string;
  unit: string;
  formula: string | null;
  derived: boolean;
  sources: { id?: string; concept: string | null; value: number | null; unit?: string; period_start: string; period_end: string; filed_date: string;
    form: string | null; accession: string; source_url: string }[];
  derivations?: { id: string; concept: string | null; value: number; unit: string; period_start: string; period_end: string;
    derived: true; derived_from: string | null; op: "subtract"; formula: string; inputs: string[] }[];
  root_inputs?: string[];
}

interface CalendarContextData {
  growth_streak: number | null;
  growth_streak_basis?: "exact" | "at_least" | "unavailable";
  growth_streak_note?: string | null;
  context_evidence?: CalendarMetricEvidence[];
}

const labels = { revenue: "Quarter revenue", eps: "Diluted EPS", revenue_yoy: "Revenue growth y/y", growth_streak: "Revenue growth streak" };

export function CalendarContextDetails({ event }: { event: CalendarContextData }) {
  if (!event.context_evidence?.length && !event.growth_streak_note) return null;
  return <details className="calendar-context-details"><summary>Quarter figures and growth sources</summary>
    {event.growth_streak !== null && <p>Revenue growth streak: {event.growth_streak_basis === "at_least" ? "at least " : ""}{event.growth_streak} quarters.</p>}
    {event.growth_streak_note && <p>{event.growth_streak_note}</p>}
    {event.context_evidence?.map((evidence) => <section key={evidence.metric} aria-label={`${labels[evidence.metric]} sources`}><h4>{labels[evidence.metric]} · {evidence.period}</h4>
      <p>{evidence.derived ? "Calculated from filed inputs" : "Filed value"} · {evidence.unit}{evidence.formula ? ` · ${evidence.formula}` : ""}</p>
      <ul>{evidence.sources.map((source, index) => <li key={`${source.accession}-${source.period_end}-${index}`}>
        {source.id ? `${source.id} · ` : ""}{source.concept} · {source.value === null ? "Value unavailable" : source.value.toLocaleString("en-US", { maximumFractionDigits: 6 })} {source.unit ?? (evidence.metric === "eps" ? "USD/share" : "USD")}
        <br />{source.period_start ? `${source.period_start} to ` : ""}{source.period_end} · {source.form ?? "SEC source"}{source.filed_date ? ` filed ${source.filed_date}` : ""} · <SourceLink url={source.source_url} />
      </li>)}</ul>
      {Boolean(evidence.derivations?.length) && <details><summary>Quarter derivations from filed inputs</summary><p>Intermediate quarter values are calculations, not directly filed quarter figures.</p>{evidence.derivations?.map((calculation) => <p key={calculation.id}>{calculation.id} · {calculation.period_start} to {calculation.period_end}: {calculation.value.toLocaleString("en-US", { maximumFractionDigits: 6 })} {calculation.unit}<br />{calculation.formula}</p>)}<p>Displayed metric uses: {evidence.root_inputs?.join(", ")}</p></details>}
    </section>)}
  </details>;
}
