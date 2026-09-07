// The reader owns its exact filing identity even after the console changes.
// Mounting the read-only comparison only on request avoids background reads.
import { useState } from "react";
import { ChangeCard } from "../changes/ChangesTab";
import { useChanges } from "../changes/useChanges";
import { FilingQuestions } from "./FilingQuestions";
import { openDocument } from "./state";

function SelectedComparison({ ticker, accession }: { ticker: string; accession: string }) {
  const [showUnchanged, setShowUnchanged] = useState(false);
  const query = useChanges(ticker, accession);
  if (query.isLoading) return <p role="status">Comparing the selected filing’s risk headings…</p>;
  if (query.isError) return <div role="alert"><p>{query.error?.message ?? "The selected filing comparison is unavailable."}</p><button type="button" onClick={() => void query.refetch()}>Retry selected comparison</button></div>;
  const data = query.data;
  // Older servers can ignore optional query parameters. Suppress their latest
  // pair if it does not identify the actual document the user is reading.
  if (!data || data.ticker !== ticker || data.latest?.accession !== accession) return <p role="status">An exact comparison for this selected filing is unavailable. No newer filing pair has been substituted.</p>;
  const rows = data.rows.filter((row) => showUnchanged || row.status !== "unchanged");
  return <>
    <p className="source-note">{data.message}</p>
    {data.prior && <div className="reader-comparison-pair"><p>Selected: {data.latest.report_date ?? "Period unavailable"} · {data.latest.accession}<br />Prior indexed period: {data.prior.report_date ?? "Unavailable"} · {data.prior.accession}</p>
      <button type="button" onClick={() => openDocument({ ticker, accession: data.prior!.accession, documentId: data.prior!.document_id, item: "1A" })}>Read prior Item 1A</button></div>}
    {data.comparison_available && <>
      <p className="source-note">{data.method}</p>
      <label><input type="checkbox" checked={showUnchanged} onChange={(event) => setShowUnchanged(event.target.checked)} /> Show similar / unchanged headings</label>
      <p role="status">{rows.length} of {data.rows.length} heading comparisons shown.</p>
      <div className="changes-list">{rows.map((row) => <ChangeCard key={row.id} row={row} ticker={ticker} latestLabel="Selected"
        filings={data.prior ? { prior: data.prior.accession, latest: accession } : null} />)}</div>
      {data.prior && <FilingQuestions ticker={ticker} accessions={[data.prior.accession, accession]} />}
    </>}
  </>;
}

export function ReaderComparison({ ticker, accession }: { ticker: string; accession: string }) {
  const [open, setOpen] = useState(false);
  return <section className="reader-comparison" aria-label="Selected filing comparison">
    <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide heading comparison" : "Compare with prior indexed 10-K"}</button>
    {open && <SelectedComparison ticker={ticker} accession={accession} />}
  </section>;
}
