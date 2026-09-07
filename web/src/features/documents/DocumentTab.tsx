import { Fragment, useEffect, useRef } from "react";
import { useAppStore } from "../../state/store";
import { useDocument } from "./queries";
import { emptyDocumentFind, useDocumentFindStore, useDocumentStore, type DocumentTarget } from "./state";
import { SourceLink } from "./SourceLink";
import type { DocumentBlock, DocumentOut } from "./models";
import { PassageActions, readerCitation } from "./PassageActions";
import { FilingQuestions } from "./FilingQuestions";
import { ReaderComparison } from "./ReaderComparison";
import { documentFindKey, ReaderFind } from "./ReaderFind";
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

function Reader({ data, target, reloadSource }: { data: DocumentOut; target: DocumentTarget; reloadSource: () => Promise<unknown> }) {
  const setTarget = useDocumentStore((state) => state.setTarget);
  const search = useDocumentFindStore((state) => state.searches[documentFindKey(data)] ?? emptyDocumentFind);
  const find = search.text.trim() === search.query ? search.query : "";
  const content = useRef<HTMLDivElement>(null);
  // Freeze the resolved accession before moving between sections or pages.
  const exact: DocumentTarget = { ...target, ticker: data.filing.ticker, accession: data.filing.accession, documentId: data.filing.document_id, item: data.selected_section, chunkId: undefined, blockId: undefined };
  const move = (patch: Partial<DocumentTarget>) => setTarget({ ...exact, offset: 0, ...patch });
  useEffect(() => {
    const anchor = target.blockId ?? data.focus_anchor;
    const block = anchor ? Array.from(content.current?.querySelectorAll<HTMLElement>("[data-block]") ?? []).find((element) => element.dataset.block === anchor) : null;
    if (!block) return;
    if (!find) block.focus({ preventScroll: true });
    block.scrollIntoView?.({ block: "center", behavior: "auto" });
  }, [data, target.blockId]);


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
    <ReaderFind data={data} target={target} reloadSource={reloadSource} />
    {target.chunkId && !data.focus_anchor && <p className="source-note">An exact position for the cited passage is unavailable in this document view. Use the source link to check the original filing.</p>}
    <div ref={content} className="document-content" aria-label="Filing content">
      {!data.blocks.length && <p className="document-empty">This section has no readable content in the available source.</p>}
      {data.blocks.map((block) => <section key={block.id} data-block={block.id} tabIndex={-1} aria-label={`Filing block ${block.id}`} className={`document-block ${block.id === (target.blockId ?? data.focus_anchor) ? "focused" : ""}`}><Block block={block} term={find || (block.id === data.focus_anchor ? data.focus_text ?? "" : "")} /><PassageActions citation={readerCitation(data, block)} synthetic={data.is_synthetic} /></section>)}
    </div>
    <div className="document-controls pagination"><button disabled={data.offset === 0} onClick={() => move({ offset: Math.max(0, data.offset - data.limit) })}>Previous page</button><span>Blocks {data.offset + (data.blocks.length ? 1 : 0)}–{data.offset + data.blocks.length} of {data.total_blocks}</span><button disabled={!data.has_more} onClick={() => move({ offset: data.offset + data.limit })}>Next page</button></div>
  </>;
}

export function DocumentTab() {
  const ticker = useAppStore((state) => state.ticker);
  const { target: savedTarget, setTarget } = useDocumentStore();
  const target = savedTarget ?? { ticker, form: "10-K" };
  const query = useDocument(target);
  const data = query.data;
  const matchesRequest = Boolean(data && (!target.accession || data.filing.accession === target.accession) &&
    (!target.documentId || data.filing.document_id === target.documentId) &&
    (!target.item || data.selected_section === target.item.toUpperCase() || data.selected_section.endsWith(`-${target.item.toUpperCase()}`)) &&
    (target.accession || !target.form || data.filing.form === target.form));
  useEffect(() => {
    if (!data || query.isLoading || query.isError || !matchesRequest) return;
    // The query cache is keyed by its request (including ticker and mode). SEC
    // aliases may resolve to a canonical ticker; save that returned identity.
    const current = useDocumentStore.getState().target;
    if (current !== savedTarget || (!current && useAppStore.getState().ticker !== ticker)) return;
    const resolved: DocumentTarget = { ...target, ticker: data.filing.ticker,
      accession: data.filing.accession, documentId: data.filing.document_id,
      item: data.selected_section, offset: data.offset };
    if (JSON.stringify(resolved) !== JSON.stringify(target)) setTarget(resolved);
  }, [data, query.isLoading, query.isError, matchesRequest, savedTarget, target, ticker, setTarget]);
  return <div className="document-view">
    <div className="document-controls reader-context"><span>Reading {target.ticker}{target.accession ? " · selected filing" : ` · latest ${target.form ?? "10-K"}`}</span><button onClick={() => setTarget({ ticker, form: "10-K" })}>Latest {ticker} 10-K</button><button onClick={() => setTarget({ ticker, form: "10-Q" })}>Latest {ticker} 10-Q</button></div>
    {query.isLoading ? <p role="status">Opening filing…</p> : query.isError ? <div role="alert" className="document-empty"><h2>Document unavailable</h2><p>{query.error instanceof Error ? query.error.message : "This filing could not be opened."}</p><button onClick={() => void query.refetch()}>Retry document</button></div> : data && matchesRequest ? <Reader data={data} target={target} reloadSource={query.refetch} /> : data ? <p role="alert">This response does not match the selected filing or Item. Reopen the exact source to continue.</p> : null}
  </div>;
}
