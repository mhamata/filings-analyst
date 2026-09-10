import { Fragment } from "react";

/** Display literal submitted words/quoted phrases, without suggesting that
 * synonyms or stemmed query matches were printed verbatim in the source. */
export function literalQueryTerms(query: string): string[] {
  const terms = [...query.matchAll(/(-?)"([^"]+)"|(\S+)/g)].flatMap((match) => {
    const term = match[2] ?? match[3];
    return match[1] === "-" || !match[2] && (term.toUpperCase() === "OR" || term.startsWith("-")) ? [] : [term];
  });
  return [...new Set(terms.filter(Boolean))].sort((left, right) => right.length - left.length);
}

export interface HighlightRange { start: number; end: number }

export function literalMatchRanges(text: string, terms: readonly string[]): HighlightRange[] {
  const escaped = terms.filter(Boolean).map((term) => term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (!escaped.length) return [];
  const pattern = new RegExp(escaped.join("|"), "giu");
  const ranges: HighlightRange[] = [];
  for (const match of text.matchAll(pattern)) {
    if (ranges.length >= 1000) break;
    ranges.push({ start: match.index, end: match.index + match[0].length });
  }
  return ranges;
}

/** Shared original-text offsets retain matches across sentence control boundaries. */
export function LiteralHighlights({ text, terms, ranges, offset = 0 }: {
  text: string; terms: readonly string[]; ranges?: readonly HighlightRange[]; offset?: number;
}) {
  const matches = ranges ?? literalMatchRanges(text, terms);
  const parts = [];
  let cursor = 0;
  for (const range of matches) {
    const start = Math.max(0, range.start - offset), end = Math.min(text.length, range.end - offset);
    if (end <= start || start < cursor) continue;
    parts.push(<Fragment key={start}>{text.slice(cursor, start)}<mark>{text.slice(start, end)}</mark></Fragment>);
    cursor = end;
  }
  return <>{parts}{text.slice(cursor)}</>;
}
