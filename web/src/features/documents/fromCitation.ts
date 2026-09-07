import type { Citation } from "../../api/answers";
import type { DocumentTarget } from "./state";

function firstId(value: unknown): number | undefined {
  const values = Array.isArray(value) ? value : [value];
  return values.find((candidate): candidate is number => typeof candidate === "number" && Number.isSafeInteger(candidate) && candidate > 0);
}

/** Passage collections identify exact sections and exhibits through chunk IDs.
 *  Passing the chunk lets the reader resolve its document within the accession. */
export function documentTargetForCitation(citation: Citation): DocumentTarget | null {
  if (!citation.ticker || !citation.accession) return null;
  const span = citation.evidence_span;
  const chunkId = firstId(citation.chunk_id) ?? firstId(citation.chunk_ids) ?? firstId(span?.chunk_ids);
  const item = citation.section?.match(/^(?:Item\s+)?((?:PI{1,3}-)?\d+(?:\.\d+)?[A-Z]?)(?:\b|$)/i)?.[1];
  return { ticker: citation.ticker, accession: citation.accession, item,
    documentId: firstId(citation.document_id) ?? firstId(span?.document_id), chunkId };
}
