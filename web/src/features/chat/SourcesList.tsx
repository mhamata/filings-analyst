// The collapsed sources disclosure under an answer. When a real report lists
// the F cells in its facts table, those cards are hidden here.
import type { AnswerResult, Presentation } from "../../api/answers";
import { useChatStore } from "../../state/chat";
import { SourceCard } from "./SourceCard";

export function visibleSourceCards(presentation: Presentation) {
  return presentation.citations.filter((card) => !(presentation.sources_hide_facts && card.n.toUpperCase().startsWith("F")));
}

export function SourcesList({ result, presentation, answerId }: { result: AnswerResult; presentation: Presentation; answerId: string }) {
  const openEvidence = useChatStore((state) => state.openEvidence);
  const cards = visibleSourceCards(presentation);
  if (!cards.length) return null;
  return (
    <details className="sources" role="region" aria-label={presentation.sources_title}>
      <summary>
        <b>{presentation.sources_title}</b> · {presentation.sources_count} <span className="faint">· show</span>
      </summary>
      {cards.map((card) => (
        <SourceCard
          key={card.n}
          card={card}
          citation={result.citations.find((citation) => String(citation.n) === card.n)}
          answerId={answerId}
          onOpen={(n) => openEvidence(answerId, n)}
        />
      ))}
    </details>
  );
}
