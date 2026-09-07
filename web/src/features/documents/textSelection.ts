import type { Citation } from "../../api/answers";
import type { DocumentBlock, DocumentOut } from "./models";
import type { DocumentSelection } from "./state";

export interface LiteralRange { start: number; end: number }

/** The segmenter supplies offsets only. Every displayed/copied character is
 * sliced from the original block, including punctuation and whitespace. */
export function sentenceRanges(text: string): LiteralRange[] {
  if (typeof Intl.Segmenter !== "function") return [];
  return [...new Intl.Segmenter("en", { granularity: "sentence" }).segment(text)]
    .filter((part) => part.segment.trim().length > 0)
    .map((part) => ({ start: part.index, end: part.index + part.segment.length }));
}

export function selectionSourceKey(data: DocumentOut): string {
  return JSON.stringify([data.is_synthetic, data.filing.ticker, data.filing.accession, data.filing.document_id, data.selected_section]);
}

export function readSelection(value: unknown): DocumentSelection | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const selected = value as Record<string, unknown>;
  if (typeof selected.sourceKey !== "string" || typeof selected.blockId !== "string" || !selected.blockId || selected.blockId.length > 160
    || typeof selected.text !== "string" || !selected.text.trim() || !Number.isSafeInteger(selected.start) || !Number.isSafeInteger(selected.end)
    || Number(selected.start) < 0 || Number(selected.end) <= Number(selected.start) || Number(selected.end) - Number(selected.start) !== selected.text.length) return null;
  return { sourceKey: selected.sourceKey, blockId: selected.blockId, start: Number(selected.start), end: Number(selected.end), text: selected.text };
}

export function selectedRange(data: DocumentOut, block: DocumentBlock, value: unknown): DocumentSelection | null {
  const selected = readSelection(value);
  if (!selected || block.kind !== "paragraph" || selected.sourceKey !== selectionSourceKey(data) || selected.blockId !== block.id
    || selected.end > block.text.length || block.text.slice(selected.start, selected.end) !== selected.text) return null;
  // Saved selections must still be one sentence according to this browser's
  // segmenter; never silently expand a stale offset to a different paragraph.
  return sentenceRanges(block.text).some((range) => range.start === selected.start && range.end === selected.end) ? selected : null;
}

export function sentenceCitation(citation: Citation, selected: DocumentSelection): Citation {
  return { ...citation, header: `${citation.header ?? "Filing passage"} · Selected sentence`, snippet: selected.text,
    reader_selection: { ...selected }, evidence_span: { ...citation.evidence_span, text: selected.text } };
}
