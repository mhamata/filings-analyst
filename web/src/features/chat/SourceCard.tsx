// One cited source. The heading, meta line, filing details, fact line and the
// demo-mode note are the presentation's words; the full passage comes from the
// citation itself. A link renders only when the API sent a safe https URL.
import type { Citation, PresentationCitation } from "../../api/answers";
import { EXCERPT_UNAVAILABLE } from "./fallbacks";

export function sourceCardId(answerId: string, n: string): string {
  return `src-${answerId}-${n.toLowerCase().replace(/[^a-z0-9_-]/g, "") || "unknown"}`;
}

function passageText(citation: Citation | undefined): string | null {
  const span = citation?.evidence_span;
  if (!span || span.kind !== "filing_text" || typeof span.text !== "string") return null;
  const text = span.text.trim();
  return text || null;
}

export function SourceCard({ card, citation, answerId, onOpen }: { card: PresentationCitation; citation: Citation | undefined; answerId: string; onOpen: (n: string) => void }) {
  const id = sourceCardId(answerId, card.n);
  const passage = card.show_passage ? passageText(citation) : null;
  const snippet = (card.snippet ?? citation?.snippet ?? "").trim() || EXCERPT_UNAVAILABLE;
  return (
    <article className={`scard${card.same_as ? " compact" : ""}`} id={id} aria-labelledby={`${id}-title`}>
      <div className="n" aria-hidden="true">[{card.n}]</div>
      <div className="main">
        <div className="hd" id={`${id}-title`}>{card.heading}</div>
        {card.meta && <div className="meta">{card.meta}</div>}
        {card.synthetic_note && <div className="synthetic-note">{card.synthetic_note}</div>}
        {card.fact_line && <div className="fact">{card.fact_line}</div>}
        <div className="sn">“{snippet}”</div>
        {passage && (
          <details className="passage">
            <summary>{card.passage_label ?? "Show the full passage"}</summary>
            <div className="ptext">{passage}</div>
          </details>
        )}
        <div className="acts">
          <button type="button" className="openev" aria-label={`Open evidence for source ${card.n}`} onClick={() => onOpen(card.n)}>Open evidence</button>
          {card.url && card.link_label && (
            <a href={card.url} target="_blank" rel="noopener noreferrer" aria-label={card.link_aria ?? `${card.link_label} in a new tab`}>{card.link_label}</a>
          )}
          {card.details && (
            <details className="more">
              <summary>{card.details_label ?? "Filing details"}</summary>
              <div className="more-body">{card.details}</div>
            </details>
          )}
        </div>
      </div>
    </article>
  );
}
