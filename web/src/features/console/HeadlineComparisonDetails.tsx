import { SourceLink } from "../documents/SourceLink";
import { openDocument } from "../documents/state";
import type { HeadlineComparison, HeadlineObservation } from "./headlineComparison";

function Observation({ observation, label, ticker }: { observation: HeadlineObservation | null; label: string; ticker: string }) {
  if (!observation) return <p>{label}: source observation unavailable.</p>;
  const source = observation.source;
  const entries = source ? [...source.sources as Record<string, unknown>[], ...source.derivations as Record<string, unknown>[]] : [];
  return <section aria-label={`${label} comparison observation`}><strong>{label}</strong>
    <p>{observation.value.toLocaleString("en-US", { maximumSignificantDigits: 17 })} {observation.unit}
      {" · "}{observation.period_start ?? "Start unavailable"} to {observation.period_end ?? "End unavailable"}</p>
    {!source ? <p>Source basis unavailable.</p> : <>
      {typeof source.formula === "string" && source.formula && <p>Calculation: {source.formula}</p>}
      <ul>{entries.map((entry) => <li key={String(entry.id)}>
        <p>{String(entry.concept ?? "Source input")} · {Number(entry.value).toLocaleString("en-US", { maximumSignificantDigits: 17 })} {String(entry.unit)}</p>
        <p>Input reference: {String(entry.id)}</p>
        <p>{String(entry.period_start)} to {String(entry.period_end)}{entry.filed_date ? ` · Filed ${String(entry.filed_date)}` : ""}</p>
        {typeof entry.formula === "string" && entry.formula && <p>Calculation: {entry.formula}</p>}
        {typeof entry.accession === "string" && entry.accession && <><p>{String(entry.form)} · {entry.accession}</p>
          <button type="button" onClick={() => openDocument({ ticker, accession: String(entry.accession) })}>Inspect {label.toLowerCase()} source · {String(entry.accession)}</button>
          <SourceLink url={typeof entry.url === "string" ? entry.url : null} /></>}
      </li>)}</ul>
    </>}
  </section>;
}

export function HeadlineComparisonDetails({ comparison, ticker }: { comparison: HeadlineComparison; ticker: string }) {
  return <details className="headline-comparison"><summary>Comparison values and sources</summary>
    <p>Current and prior observations retain their original reporting periods and calculation inputs.</p>
    <Observation observation={comparison.current} label="Current" ticker={ticker} />
    <Observation observation={comparison.prior} label="Prior" ticker={ticker} />
    {comparison.reason && <p>{comparison.reason}</p>}
  </details>;
}
