import { useState } from "react";
import type { DisclosedHolder, OwnershipOut } from "./models";

export function DisclosedHolders({ data, openRow }: { data: OwnershipOut; openRow: (holder: DisclosedHolder) => void }) {
  const [expanded, setExpanded] = useState(false);
  const holders = (data.holders ?? []).filter((holder) => {
    const table = data.disclosures.find((disclosure) => disclosure.id === holder.disclosure_id);
    return table && Number.isInteger(holder.row_index) && holder.row_index >= 0 && holder.row_index < table.rows.length;
  });
  return <section className="disclosed-holders" aria-label="Disclosed beneficial holders">
    <h3>Disclosed beneficial holders</h3>
    <p>{data.is_synthetic ? "Fictional holder examples" : "Qualified proxy rows"} · source order, not a 13F ranking or an institutional total. Classes and voting interests can differ.</p>
    {!holders.length ? <p>No holder rows could be summarized. Read the available original proxy tables below.</p>
      : <div className="holder-summary-list">{holders.slice(0, expanded ? 25 : 6).map((holder) => <article key={holder.id} className="holder-summary" aria-label={holder.holder_name_as_printed}>
        <div className="holder-summary-heading"><strong>{holder.holder_name_as_printed}</strong><strong>{holder.ownership_as_printed ?? "Not summarized"}</strong></div>
        <p>{holder.interest_label_as_printed}</p>
        <p>{holder.share_class_as_printed ? `${holder.share_class_as_printed} · ` : ""}Shares as printed: {holder.shares_as_printed ?? "Not summarized"}</p>
        <small>{holder.observation_text ?? "Holder-specific date: see source footnotes."}{holder.footnote_markers.length ? ` · Footnotes ${holder.footnote_markers.join(", ")}` : ""}</small>
        <button type="button" onClick={() => openRow(holder)}>Show exact source row</button>
      </article>)}</div>}
    {holders.length > 6 && <button type="button" onClick={() => setExpanded(!expanded)}>{expanded ? "Show fewer holder rows" : `Show all ${Math.min(holders.length, 25)} summarized holder rows`}</button>}
    {data.holder_notes?.map((note, index) => <p className="ownership-qualification" key={index}>{note}</p>)}
    <small>Table-context dates and holder-specific observation dates are separate. Original footnotes govern every row.</small>
  </section>;
}
