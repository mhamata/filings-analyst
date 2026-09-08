import type { Citation } from "../../api/answers";
import type { DocumentTarget } from "./state";
import { readSelection } from "./textSelection";

function firstId(value: unknown): number | undefined {
  const values = Array.isArray(value) ? value : [value];
  return values.find((candidate): candidate is number => typeof candidate === "number" && Number.isSafeInteger(candidate) && candidate > 0);
}

/** Passage collections identify exact sections and exhibits through chunk IDs.
 *  Passing the chunk lets the reader resolve its document within the accession. */
export function documentTargetForCitation(citation: Citation): DocumentTarget | null {
  if (!citation.ticker || !citation.accession) return null;
  const span = citation.evidence_span;
  // Hidden inline metadata is preserved as an original source extract. The
  // readable document has no indexed passage location for this raw element.
  if (span?.kind === "raw_filing_source") return null;
  const chunkId = firstId(citation.chunk_id) ?? firstId(citation.chunk_ids) ?? firstId(span?.chunk_ids);
  const item = citation.section?.match(/^(?:Item\s+)?((?:PI{1,3}-)?\d+(?:\.\d+)?[A-Z]?)(?:\b|$)/i)?.[1];
  const blockId = typeof citation.reader_block === "string" && citation.reader_block.length <= 160 ? citation.reader_block : undefined;
  const offset = typeof citation.reader_offset === "number" && Number.isSafeInteger(citation.reader_offset) && citation.reader_offset >= 0 ? citation.reader_offset : undefined;
  const selection = readSelection(citation.reader_selection);
  return { ticker: citation.ticker, accession: citation.accession, item,
    documentId: firstId(citation.document_id) ?? firstId(span?.document_id), chunkId,
    ...(blockId ? { blockId, offset: offset ?? 0 } : {}), ...(selection && selection.blockId === blockId && selection.text === (span?.text ?? citation.snippet) ? { selection } : {}) };
}
