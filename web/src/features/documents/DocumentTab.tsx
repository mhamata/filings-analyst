import { Fragment, useEffect, useRef, useState } from "react";
import { useAppStore } from "../../state/store";
import { useDocument } from "./queries";
import { useDocumentStore, type DocumentTarget } from "./state";
import { SourceLink } from "./SourceLink";
import type { DocumentBlock, DocumentOut } from "./models";
import { PassageActions, readerCitation } from "./PassageActions";
import { FilingQuestions } from "./FilingQuestions";
import { ReaderComparison } from "./ReaderComparison";
import "./documents.css";

function MarkedText({ text, term }: { text: string; term: string }) {
  const needle = term.trim().toLocaleLowerCase();
  if (!needle) return <>{text}</>;
  const folded = text.toLocaleLowerCase();
  const parts = [];
  let start = 0;
  let found = folded.indexOf(needle);
  while (found !== -1 && parts.length < 1000) {
    parts.push(<Fragment key={found}>{text.slice(start, found)}<mark>{text.slice(found, found + needle.length)}</mark></Fragment>);
    start = found + needle.length;
    found = folded.indexOf(needle, start);
  }
  return <>{parts}{text.slice(start)}</>;
}

function Block({ block, term }: { block: DocumentBlock; term: string }) {
  if (block.kind === "table" && block.table_rows?.length) return <div className="document-table-scroll"><table aria-label="Original filing table"><tbody>{block.table_rows.map((row, index) => <tr key={index}>{row.map((cell, column) => <td key={column}><MarkedText text={cell} term={term} /></td>)}</tr>)}</tbody></table></div>;
  if (block.kind === "heading") return <h3><MarkedText text={block.text} term={term} /></h3>;
  return <p><MarkedText text={block.text} term={term} /></p>;
}

function Reader({ data, target }: { data: DocumentOut; target: DocumentTarget }) {
  const setTarget = useDocumentStore((state) => state.setTarget);
  const [find, setFind] = useState("");
  const [match, setMatch] = useState(0);
  const content = useRef<HTMLDivElement>(null);
  const matches = find.trim() ? data.blocks.filter((block) => block.text.toLocaleLowerCase().includes(find.trim().toLocaleLowerCase())) : [];
  const selected = matches[match % Math.max(1, matches.length)]?.id;
  // Freeze the resolved accession before moving between sections or pages.
  const exact: DocumentTarget = { ...target, ticker: data.filing.ticker, accession: data.filing.accession, documentId: data.filing.document_id, item: data.selected_section, chunkId: undefined, blockId: undefined };
  const move = (patch: Partial<DocumentTarget>) => setTarget({ ...exact, offset: 0, ...patch });
  useEffect(() => {
    const anchor = target.blockId ?? data.focus_anchor;
    const block = anchor ? Array.from(content.current?.querySelectorAll<HTMLElement>("[data-block]") ?? []).find((element) => element.dataset.block === anchor) : null;
    if (!block) return;
    block.focus({ preventScroll: true });
    block.scrollIntoView?.({ block: "center", behavior: "auto" });
  }, [data, target.blockId]);
  useEffect(() => {
    // Typing in Find scrolls to the match while keeping the input focused.
    // Source-opening focus is handled separately above.
    const block = Array.from(content.current?.querySelectorAll<HTMLElement>("[data-block]") ?? []).find((element) => element.dataset.block === selected);
    block?.scrollIntoView?.({ block: "center", behavior: "auto" });
  }, [selected]);

  return <>
    <div className="workspace-heading"><div><span className="eyebrow">{data.filing.ticker} · {data.filing.form}</span><h2>{data.filing.company}</h2></div><SourceLink url={data.filing.source_url} /></div>
    <div className="document-meta"><span>Filed {data.filing.filing_date}</span>{data.filing.report_date && <span>Period ended {data.filing.report_date}</span>}<span className="mono">{data.filing.accession}</span></div>
    <p className="source-note">{data.is_synthetic ? "Synthetic demo document. " : ""}{data.coverage.detail}{data.message ? ` ${data.message}` : ""}</p>
    <FilingQuestions ticker={data.filing.ticker} accessions={[data.filing.accession]} />
    {data.filing.form === "10-K" && data.selected_section === "1A" && <ReaderComparison key={data.filing.accession} ticker={data.filing.ticker} accession={data.filing.accession} />}
    <div className="document-controls">
      <label>Document<select value={data.filing.document_id} onChange={(event) => move({ documentId: Number(event.target.value), item: undefined })}>{data.documents.map((document) => <option key={document.id} value={document.id}>{document.doc_type} · {document.filename}</option>)}</select></label>
      <label>Section<select value={data.selected_section} onChange={(event) => move({ item: event.target.value })}>{data.sections.map((section) => <option key={section.label} value={section.label}>{section.title || section.label} ({section.block_count})</option>)}</select></label>
    </div>
    <div className="document-controls document-find"><label>Find on this page<input type="search" value={find} onChange={(event) => { setFind(event.target.value); setMatch(0); }} /></label><span role="status">{find.trim() ? `${matches.length} matching blocks` : `${data.total_blocks} blocks in section`}</span><button disabled={!matches.length} onClick={() => setMatch((value) => value + 1)}>Next match</button></div>
    {target.chunkId && !data.focus_anchor && <p className="source-note">An exact position for the cited passage is unavailable in this document view. Use the source link to check the original filing.</p>}
    <div ref={content} className="document-content" aria-label="Filing content">
      {!data.blocks.length && <p className="document-empty">This section has no readable content in the available source.</p>}
      {data.blocks.map((block) => <section key={block.id} data-block={block.id} tabIndex={-1} aria-label={`Filing block ${block.id}`} className={`document-block ${block.id === (selected ?? target.blockId ?? data.focus_anchor) ? "focused" : ""}`}><Block block={block} term={find || (block.id === data.focus_anchor ? data.focus_text ?? "" : "")} /><PassageActions citation={readerCitation(data, block)} synthetic={data.is_synthetic} /></section>)}
    </div>
    <div className="document-controls pagination"><button disabled={data.offset === 0} onClick={() => move({ offset: Math.max(0, data.offset - data.limit) })}>Previous page</button><span>Blocks {data.offset + (data.blocks.length ? 1 : 0)}–{data.offset + data.blocks.length} of {data.total_blocks}</span><button disabled={!data.has_more} onClick={() => move({ offset: data.offset + data.limit })}>Next page</button></div>
  </>;
}

export function DocumentTab() {
  const ticker = useAppStore((state) => state.ticker);
  const { target: savedTarget, setTarget } = useDocumentStore();
  const target = savedTarget ?? { ticker, form: "10-K" };
  const query = useDocument(target);
  return <div className="document-view">
    <div className="document-controls reader-context"><span>Reading {target.ticker}{target.accession ? " · selected filing" : ` · latest ${target.form ?? "10-K"}`}</span><button onClick={() => setTarget({ ticker, form: "10-K" })}>Latest {ticker} 10-K</button><button onClick={() => setTarget({ ticker, form: "10-Q" })}>Latest {ticker} 10-Q</button></div>
    {query.isLoading ? <p role="status">Opening filing…</p> : query.isError ? <div role="alert" className="document-empty"><h2>Document unavailable</h2><p>{query.error instanceof Error ? query.error.message : "This filing could not be opened."}</p><button onClick={() => void query.refetch()}>Retry document</button></div> : query.data ? <Reader data={query.data} target={target} /> : null}
  </div>;
}
