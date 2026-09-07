// The answer text as structure: paragraphs, lists, section headings, figure
// highlights and citation chips. No HTML strings are injected anywhere.
import { Fragment } from "react";

import { CitationChip } from "./CitationChip";
import { tokenizeAnswer, type Inline, type Line } from "./tokenize";

function Inlines({ inlines, answerId }: { inlines: Inline[]; answerId: string }) {
  return (
    <>
      {inlines.map((segment, index) => {
        if (segment.kind === "text") return <Fragment key={index}>{segment.text}</Fragment>;
        if (segment.kind === "num") return <span key={index} className="num">{segment.text}</span>;
        return <CitationChip key={index} marker={segment.marker} target={segment.target} answerId={answerId} />;
      })}
    </>
  );
}

function Paragraph({ lines, answerId }: { lines: Line[]; answerId: string }) {
  // Prose lines join with a line break; a heading stands on its own block.
  const parts: React.ReactNode[] = [];
  let previousWasText = false;
  lines.forEach((line, index) => {
    if (line.kind === "heading") {
      parts.push(<span key={index} className="section-h"><Inlines inlines={line.inlines} answerId={answerId} /></span>);
      previousWasText = false;
      return;
    }
    if (previousWasText) parts.push(<br key={`br-${index}`} />);
    parts.push(<Inlines key={index} inlines={line.inlines} answerId={answerId} />);
    previousWasText = true;
  });
  return <p>{parts}</p>;
}

export function AnswerBody({ text, answerId, markers }: { text: string; answerId: string; markers: readonly string[] }) {
  const blocks = tokenizeAnswer(text, markers);
  return (
    <div className="body">
      {blocks.map((block, index) =>
        block.kind === "paragraph" ? (
          <Paragraph key={index} lines={block.lines} answerId={answerId} />
        ) : (
          <ul key={index}>
            {block.items.map((item, itemIndex) => (
              <li key={itemIndex}><Inlines inlines={item} answerId={answerId} /></li>
            ))}
          </ul>
        ),
      )}
    </div>
  );
}
