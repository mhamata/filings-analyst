import { useState } from "react";
import type { Citation } from "../../api/answers";
import { openStandaloneEvidence } from "../evidence/open";
import { createResearchPin, useResearchStore } from "../research/store";
import { safeSourceUrl } from "./SourceLink";
import type { DocumentOut, DocumentBlock, FilingSearchHit } from "./models";
import { askFilings, FilingQuestions, selectedPassageContext } from "./FilingQuestions";
import { useChatStore } from "../../state/chat";
import { readSelection } from "./textSelection";

export function readerCitation(data: DocumentOut, block: DocumentBlock): Citation {
  const filing = data.filing;
  return { n: 1, ticker: filing.ticker, company: filing.company, cik: filing.cik, accession: filing.accession, form: filing.form,
    filed_date: filing.filing_date, period_end: filing.report_date, section: data.selected_section, document_id: filing.document_id,
    chunk_ids: block.chunk_ids, reader_block: block.id, reader_offset: data.offset,
    header: `${filing.ticker} · ${filing.form} · ${data.selected_section}`, snippet: block.text, source_url: filing.source_url,
    evidence_span: { kind: "filing_text", text: block.text, chunk_ids: block.chunk_ids, document_id: filing.document_id } };
}

export function searchCitation(hit: FilingSearchHit): Citation {
  const filing = hit.filing;
  return { n: 1, ticker: filing.ticker, company: filing.company, cik: filing.cik, accession: filing.accession, form: filing.form,
    filed_date: filing.filing_date, period_end: filing.report_date, section: hit.section_label, document_id: filing.document_id,
    chunk_ids: [hit.chunk_id], header: `${filing.ticker} · ${filing.form} · Search excerpt`, snippet: hit.snippet, source_url: filing.source_url,
    evidence_span: { kind: "filing_text", text: hit.snippet, chunk_ids: [hit.chunk_id], document_id: filing.document_id } };
}

export function PassageActions({ citation, synthetic, sentence = false }: { citation: Citation; synthetic: boolean; sentence?: boolean }) {
  const [notice, setNotice] = useState("");
  const streaming = useChatStore((state) => state.streaming);
  const scopeSupported = useChatStore((state) => state.filingScopeSupported);
  const open = () => openStandaloneEvidence({ id: `passage:${citation.ticker}:${citation.accession}:${String(citation.reader_block ?? citation.chunk_ids)}`,
    title: `${citation.ticker} filing passage`, ticker: citation.ticker!, is_synthetic: synthetic, citations: [citation] }, String(citation.n));
  const pin = () => {
    const pin = createResearchPin(citation, () => null, synthetic);
    if (!pin) { setNotice("This passage is missing the identity needed to save its source."); return; }
    useResearchStore.getState().addPin(pin);
    setNotice(useResearchStore.getState().storageError ?? "Passage saved in this browser under Notes & pins.");
  };
  const copy = async () => {
    const source = safeSourceUrl(citation.source_url ?? citation.url);
    const selection = readSelection(citation.reader_selection);
    const position = [citation.document_id ? `Document ${citation.document_id}` : "", citation.reader_block ? `Block ${citation.reader_block}` : "",
      Array.isArray(citation.chunk_ids) && citation.chunk_ids.length ? `Passages ${citation.chunk_ids.join(", ")}` : "",
      selection ? `Selected source text offsets [${selection.start}, ${selection.end})` : ""].filter(Boolean).join(" · ");
    const value = `${synthetic ? "SYNTHETIC DEMO PASSAGE\n" : ""}${citation.evidence_span?.text ?? citation.snippet ?? ""}\n\n${citation.ticker} · ${citation.form} · ${citation.accession} · ${citation.section}\n${position ? `${position}\n` : ""}${source ?? "Original URL unavailable"}`;
    try { await navigator.clipboard.writeText(value); setNotice("Passage and source reference copied."); }
    catch { setNotice("Clipboard unavailable. Select the passage to copy it manually."); }
  };
  return <details className="passage-actions" open={sentence || undefined}><summary>{sentence ? "Sentence actions" : "Passage actions"}</summary><div className="document-controls">
    <button type="button" onClick={open}>{sentence ? "Open sentence evidence" : "Open evidence"}</button><button type="button" onClick={pin}>{sentence ? "Pin sentence" : "Pin passage"}</button><button type="button" onClick={() => void copy()}>{sentence ? "Copy sentence with citation" : "Copy with citation"}</button>
    {sentence && citation.ticker && citation.accession && <button type="button" disabled={streaming || !scopeSupported} onClick={() => askFilings({ ticker: citation.ticker!, accessions: [citation.accession!] },
      `Explain what ${citation.ticker} says in this selected sentence, using only this filing. State any context or evidence limits.${selectedPassageContext(citation.evidence_span?.text ?? citation.snippet ?? "")}`)}>Ask about this sentence</button>}
    {sentence && <p className="source-note">Questions use the exact filing, including available exhibits, and the normal question allowance. The selected sentence is quoted context; retrieval is not restricted to that sentence.</p>}
  </div>{citation.ticker && citation.accession && <FilingQuestions ticker={citation.ticker} accessions={[citation.accession]} passage={citation.evidence_span?.text ?? citation.snippet ?? undefined} />}{notice && <p className="source-note" role="status">{notice}</p>}</details>;
}
