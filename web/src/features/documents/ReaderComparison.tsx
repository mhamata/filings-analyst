// The reader owns its exact filing identity even after the console changes.
// Mounting the read-only comparison only on request avoids background reads.
import { useState } from "react";
import { ChangeCard, ChangeScopePicker, readSectionLabel } from "../changes/ChangesTab";
import { CHANGE_SCOPES, matchesScope, notRepeatedNote, readerScopes, rowLabels, sectionOf, type ChangeScopeId } from "../changes/models";
import { useChanges } from "../changes/useChanges";
import { FilingQuestions } from "./FilingQuestions";
import { openDocument } from "./state";

function initialScope(form: string, section: string): ChangeScopeId {
  if (form === "10-Q") return "10-Q-1A";
  return section === "7" ? "10-K-7" : "10-K-1A";
}

function SelectedComparison({ ticker, accession, scope }: { ticker: string; accession: string; scope: ChangeScopeId }) {
  const [showUnchanged, setShowUnchanged] = useState(false);
  const query = useChanges(ticker, accession, scope);
  const wording = CHANGE_SCOPES[scope];
  if (query.isLoading) return <p role="status">Comparing the selected filing’s {wording.units}…</p>;
  if (query.isError) return <div role="alert"><p>{query.error?.message ?? "The selected filing comparison is unavailable."}</p><button type="button" onClick={() => void query.refetch()}>Retry selected comparison</button></div>;
  const data = query.data;
  // Older servers can ignore optional query parameters. Suppress their latest
  // pair (or their default scope) if it does not identify the actual document
  // and comparison the user asked for.
  if (!data || data.ticker !== ticker || data.latest?.accession !== accession || !matchesScope(data, scope)) return <p role="status">An exact comparison for this selected filing is unavailable. No newer filing pair has been substituted.</p>;
  const rows = data.rows.filter((row) => showUnchanged || row.status !== "unchanged");
  const labels = rowLabels(data);
  const relabelled = notRepeatedNote(data);
  return <>
    <p className="source-note">{data.message}</p>
    {data.prior && <div className="reader-comparison-pair"><p>Selected {data.latest.form}: {data.latest.report_date ?? "Period unavailable"} · {data.latest.accession}<br />Prior {data.prior.form}: {data.prior.report_date ?? "Unavailable"} · {data.prior.accession}</p>
      <button type="button" onClick={() => openDocument({ ticker, accession: data.prior!.accession, documentId: data.prior!.document_id, item: sectionOf(scope, data.prior!.form) })}>{readSectionLabel("prior", scope, data.prior.form)}</button></div>}
    {data.comparison_available && <>
      <p className="source-note">{data.method}</p>
      {relabelled && <p className="source-note">{relabelled}</p>}
      <label><input type="checkbox" checked={showUnchanged} onChange={(event) => setShowUnchanged(event.target.checked)} /> Show similar / unchanged {wording.units}</label>
      <p role="status">{rows.length} of {data.rows.length} {wording.unit} comparisons shown.</p>
      <div className="changes-list">{rows.map((row) => <ChangeCard key={row.id} row={row} ticker={ticker} latestLabel="Selected" labels={labels} scope={scope}
        filings={data.prior ? { prior: data.prior.accession, latest: accession } : null} />)}</div>
      {data.prior && <FilingQuestions ticker={ticker} accessions={[data.prior.accession, accession]} />}
    </>}
  </>;
}

export function ReaderComparison({ ticker, accession, form = "10-K", section = "1A" }: { ticker: string; accession: string; form?: string; section?: string }) {
  const [open, setOpen] = useState(false);
  const options = readerScopes(form);
  const [scope, setScope] = useState<ChangeScopeId>(() => initialScope(form, section));
  if (!options.length) return null;
  const opener = form === "10-Q" ? "Compare with the previous risk-factor disclosure" : "Compare with prior indexed 10-K";
  return <section className="reader-comparison" aria-label="Selected filing comparison">
    <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? `Hide ${CHANGE_SCOPES[scope].unit} comparison` : opener}</button>
    {open && <>
      {options.length > 1 ? <ChangeScopePicker name={`reader-scope-${accession}`} value={scope} options={options} onChange={setScope} />
        : <p className="source-note">Comparison scope: {CHANGE_SCOPES[scope].label}</p>}
      <SelectedComparison key={scope} ticker={ticker} accession={accession} scope={scope} />
    </>}
  </section>;
}
