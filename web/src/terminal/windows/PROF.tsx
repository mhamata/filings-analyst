// PROF · Business profile. The business description is the latest 10-K
// Item 1 as printed; segment tables come from the disclosures endpoint where
// it has them; risk-factor changes are the 10-K Item 1A heading comparison,
// labelled with that exact scope. A 10-Q risk-factor comparison does not exist
// yet and competitors and leadership have no structured source; both say so.
import { useState } from "react";

import type { ChangeRow } from "../../features/changes/models";
import { useWindowScope } from "../WindowScope";
import { useIssuerDisclosures, useLatestDocument, useRiskChanges } from "./dataB";
import { Empty, Evidence, NotAvailable, Pill, PrintedTable, SourceState, useOpenInCF } from "./sharedB";

const EXCERPT_CHARS = 1100;

function BusinessDescription({ issuer }: { issuer: string }) {
  const openSource = useOpenInCF();
  const query = useLatestDocument(issuer, "10-K", "1");
  const data = query.data;
  if (query.isError || query.isLoading) return <SourceState query={query} what={`${issuer} 10-K Item 1`} />;
  if (!data) return null;
  const item1 = data.selected_section === "1" || data.selected_section.endsWith("-1");
  const filing = data.filing;
  const open = () => openSource({ ticker: issuer, accession: filing.accession, documentId: filing.document_id, item: data.selected_section });
  const paragraphs: string[] = [];
  let used = 0;
  for (const block of data.blocks) {
    if (block.kind !== "paragraph" || used >= EXCERPT_CHARS) continue;
    paragraphs.push(block.text);
    used += block.text.length;
  }
  const header = (
    <div className="wb-h">Business · 10-K Item 1
      <span className="wb-pv" title={data.message}>{filing.form} filed {filing.filing_date}{filing.report_date ? ` · period ${filing.report_date}` : ""}</span>
      <button type="button" className="wb-pv" onClick={open}>Open in CF</button>
    </div>
  );
  if (!item1) {
    return <section>{header}<Empty>The latest indexed 10-K for {issuer} has no Item 1 section in its passages (the reader selected “{data.selected_section}”). Open the filing in CF to read it.</Empty></section>;
  }
  if (!paragraphs.length) return <section>{header}<Empty>Item 1 of this 10-K has no indexed paragraphs. {data.message}</Empty></section>;
  return (
    <section role="group" aria-label="Business description">
      {header}
      {paragraphs.map((text, index) => <p className="wb-prose" key={index}>{text}</p>)}
      <p className="wb-note">Opening paragraphs as printed in the filing{data.total_blocks > data.blocks.length || used >= EXCERPT_CHARS ? "; the rest of Item 1 is in CF" : ""}.</p>
    </section>
  );
}

function Segments({ issuer }: { issuer: string }) {
  const query = useIssuerDisclosures(issuer);
  if (query.isError || query.isLoading) return <SourceState query={query} what={`${issuer} segment disclosures`} />;
  const tables = query.data?.tables.filter((table) => table.category === "segments") ?? [];
  return (
    <section role="group" aria-label="Segment tables">
      <div className="wb-h">Segments · disclosed tables</div>
      {!tables.length ? <Empty>No segment table is extracted for {issuer}. {query.data?.message}</Empty> : tables.slice(0, 2).map((table) => (
        <div key={table.id} style={{ marginBottom: 8 }}>
          <div className="wb-row wb-sub">{table.title}
            <Evidence id={table.evidence_id} bundle={table.bundle} label={`${table.filing.form} ${table.filing.filing_date}`} />
            {!table.layout_verified && <Pill tone="flag" title="The table layout was not verified against the filing">layout unverified</Pill>}
          </div>
          <PrintedTable table={table} />
        </div>
      ))}
      {tables.length > 2 && <p className="wb-note">{tables.length - 2} more segment tables are in the classic workspace&apos;s disclosures view.</p>}
    </section>
  );
}

const STATUS_PILL: Record<ChangeRow["status"], { text: string; tone: "flag" | "live" | "bad" | undefined }> = {
  added: { text: "New", tone: "flag" }, reworded: { text: "Changed", tone: "live" }, removed: { text: "Removed", tone: "bad" }, unchanged: { text: "Unchanged", tone: undefined },
};

function RiskChanges({ issuer }: { issuer: string }) {
  const openSource = useOpenInCF();
  const [all, setAll] = useState(false);
  const query = useRiskChanges(issuer);
  const data = query.data;
  const header = (
    <div className="wb-h">Risk factors · 10-K Item 1A heading changes
      {data?.latest && data.prior && <span className="wb-pv">10-K {data.latest.filing_date} vs 10-K {data.prior.filing_date}</span>}
    </div>
  );
  if (query.isError || query.isLoading) return <section>{header}<SourceState query={query} what={`${issuer} risk-factor changes`} /></section>;
  if (!data) return null;
  if (!data.comparison_available) return <section>{header}<Empty>No comparison: {data.message}</Empty></section>;
  const rows = data.rows.filter((row) => all || row.status !== "unchanged");
  return (
    <section role="group" aria-label="Risk factor heading changes">
      {header}
      {data.counts && (
        <div className="wb-row" style={{ marginBottom: 4 }}>
          <Pill tone="flag">{data.counts.added} new</Pill><Pill tone="live">{data.counts.reworded} changed</Pill><Pill tone="bad">{data.counts.removed} removed</Pill>
          <Pill>{data.counts.unchanged} unchanged</Pill>
          <button type="button" className="wb-btn" aria-pressed={all} onClick={() => setAll(!all)}>{all ? "Hide unchanged" : "Show unchanged"}</button>
        </div>
      )}
      {!rows.length ? <Empty>No added, changed or removed headings between these two 10-Ks.</Empty> : (
        <ul className="wb-feed">
          {rows.map((row) => {
            const heading = row.status === "removed" ? row.prior : row.latest ?? row.prior;
            if (!heading) return null;
            const pill = STATUS_PILL[row.status];
            return (
              <li className="wb-fi" key={row.id}>
                <span className="when"><Pill tone={pill.tone}>{pill.text}</Pill></span>
                <span className="ttl">
                  <button type="button" className="wb-linkbtn" title={`Open this heading in ${row.status === "removed" ? "the prior" : "the latest"} 10-K`}
                    onClick={() => openSource({ ticker: issuer, accession: heading.accession, documentId: heading.document_id, chunkId: heading.chunk_id, item: heading.item })}>{heading.text}</button>
                </span>
              </li>
            );
          })}
        </ul>
      )}
      <p className="wb-note">{data.method}</p>
    </section>
  );
}

export function PROFWindow() {
  const { issuer } = useWindowScope();
  return (
    <div className="wb">
      <BusinessDescription issuer={issuer} />
      <Segments issuer={issuer} />
      <RiskChanges issuer={issuer} />
      <NotAvailable title="10-Q risk-factor changes">
        The comparison above covers 10-K Item 1A headings only. A 10-Q Part II Item 1A comparison is not built yet, so changes disclosed in a
        later 10-Q are not listed here. Read the 10-Q in CF.
      </NotAvailable>
      <p className="wb-note">Competitors and leadership have no structured source in this product; read Item 1 or the proxy statement in CF.</p>
    </div>
  );
}
