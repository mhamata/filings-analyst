import { Fragment, useRef } from "react";
import { LiteralHighlights, literalMatchRanges } from "./LiteralHighlights";
import { sentenceRanges, type LiteralRange } from "./textSelection";
import type { DocumentSelection } from "./state";

export function SentenceParagraph({ text, blockId, term, selected, onSelect }: {
  text: string; blockId: string; term: string; selected: DocumentSelection | null; onSelect: (range: LiteralRange) => void;
}) {
  const root = useRef<HTMLParagraphElement>(null);
  const ranges = sentenceRanges(text);
  if (!ranges.length) return <p><LiteralHighlights text={text} terms={[term]} /></p>;
  const matches = literalMatchRanges(text, [term]);
  const highlighted = (start: number, end: number) => <LiteralHighlights text={text.slice(start, end)} terms={[]} ranges={matches} offset={start} />;
  const selectedIndex = ranges.findIndex((range) => selected?.start === range.start && selected.end === range.end);
  return <p ref={root} role="group" aria-label={`Sentences in paragraph ${blockId}`} onKeyDown={(event) => {
    const buttons = [...(root.current?.querySelectorAll<HTMLButtonElement>("button[data-sentence]") ?? [])];
    const current = buttons.indexOf(event.target as HTMLButtonElement);
    if (current < 0) return;
    const next = event.key === "ArrowRight" ? Math.min(buttons.length - 1, current + 1) : event.key === "ArrowLeft" ? Math.max(0, current - 1)
      : event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1 : null;
    if (next !== null) { event.preventDefault(); buttons[next]?.focus(); }
  }}>{ranges.map((range, index) => <Fragment key={range.start}>
    {highlighted(index === 0 ? 0 : ranges[index - 1].end, range.start)}
    <button type="button" data-sentence={index} className={`document-sentence${index === selectedIndex ? " selected" : ""}`} aria-pressed={index === selectedIndex}
      tabIndex={index === (selectedIndex < 0 ? 0 : selectedIndex) ? 0 : -1} onClick={() => onSelect(range)} title={`Select sentence ${index + 1}`}
      aria-label={`Select sentence ${index + 1}: ${text.slice(range.start, range.end)}`}>{highlighted(range.start, range.end)}</button>
    {index === ranges.length - 1 ? highlighted(range.end, text.length) : ""}
  </Fragment>)}</p>;
}
