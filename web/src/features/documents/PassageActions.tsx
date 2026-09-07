import { useState } from "react";
import type { Citation } from "../../api/answers";
import { openStandaloneEvidence } from "../evidence/open";
import { createResearchPin, useResearchStore } from "../research/store";
import { safeSourceUrl } from "./SourceLink";
import type { DocumentOut, DocumentBlock, FilingSearchHit } from "./models";
import { FilingQuestions } from "./FilingQuestions";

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

export function PassageActions({ citation, synthetic }: { citation: Citation; synthetic: boolean }) {
  const [notice, setNotice] = useState("");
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
    const value = `${synthetic ? "SYNTHETIC DEMO PASSAGE\n" : ""}${citation.evidence_span?.text ?? citation.snippet ?? ""}\n\n${citation.ticker} · ${citation.form} · ${citation.accession} · ${citation.section}\n${source ?? "Original URL unavailable"}`;
    try { await navigator.clipboard.writeText(value); setNotice("Passage and source reference copied."); }
    catch { setNotice("Clipboard unavailable. Select the passage to copy it manually."); }
  };
  return <details className="passage-actions"><summary>Passage actions</summary><div className="document-controls">
    <button type="button" onClick={open}>Open evidence</button><button type="button" onClick={pin}>Pin passage</button><button type="button" onClick={() => void copy()}>Copy with citation</button>
  </div>{citation.ticker && citation.accession && <FilingQuestions ticker={citation.ticker} accessions={[citation.accession]} passage={citation.evidence_span?.text ?? citation.snippet ?? undefined} />}{notice && <p className="source-note" role="status">{notice}</p>}</details>;
}
