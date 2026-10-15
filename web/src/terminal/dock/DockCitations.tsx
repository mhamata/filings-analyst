// Citations in the AI dock (A9). An inline chip opens what it cites: a filing
// passage opens in the CF reader with the cited text highlighted
// (openCitationInTerminal, S3.2), or, when the reader cannot open it, its
// excerpt here; a fact or derived figure opens its cell
// detail under the answer (formula, inputs, binding), the way the classic
// evidence pane shows it; a web marker scrolls to its web source. The words
// come from the presentation card and the evidence copy helpers.
import { Fragment, useEffect, useRef } from "react";

import type { AnswerResult, Citation, Presentation, PresentationCitation } from "../../api/answers";
import { scrollToWebSource } from "../../features/chat/CitationChip";
import { EXCERPT_UNAVAILABLE, fallbackPresentation } from "../../features/chat/fallbacks";
import { tokenizeAnswer, type Inline, type Line } from "../../features/chat/tokenize";
import {
  BINDING_LABEL, COMPUTED_NOTE, FACT_COLUMNS, INPUTS_LABEL, cardIdentity, derivedFigure, evidenceKind,
  factBinding, factLine, passageBinding, passageText, snippetText, sourceContextBinding,
} from "../../features/evidence/copy";
import { documentTargetForCitation } from "../../features/documents/fromCitation";
import { formatMultiple } from "../../lib/format";
import { evidenceCitation, formatValue } from "../../lib/report";
import { useChatStore } from "../../state/chat";
import { useTerminalStore } from "../store";
import { openCitationInTerminal } from "../windows/openSource";
import { useDockStore } from "./dockStore";

/** The citation and its presentation card for a marker, or null. */
export function citationFor(result: AnswerResult, presentation: Presentation, n: string): { citation: Citation; card: PresentationCitation } | null {
  const citation = evidenceCitation(result, n);
  if (!citation) return null;
  const card = presentation.citations.find((candidate) => candidate.n === n)
    ?? fallbackPresentation({ ...result, citations: [citation] }).citations[0];
  return card ? { citation, card } : null;
}

/** Open a filing passage in the CF reader. The narrow sheet closes so the
 *  reader is visible; when nothing could be opened the reason is a toast and
 *  the sheet stays open. */
export function openPassage(citation: Citation): boolean {
  const outcome = openCitationInTerminal(citation);
  if (!outcome.ok) {
    useTerminalStore.getState().toast(outcome.reason ?? "This source could not be opened in the reader.", { tone: "err" });
    return false;
  }
  useDockStore.getState().closeSheet();
  return true;
}

/** One chip: passages go to the reader, cells to the detail, web markers to
 *  their source line. */
export function openCitation(answerId: string, result: AnswerResult, presentation: Presentation, target: string): void {
  if (target.toUpperCase().startsWith("W")) {
    scrollToWebSource(answerId, target.slice(1));
    return;
  }
  const found = citationFor(result, presentation, target);
  if (!found) return;
  const kind = evidenceKind(found.citation, found.card);
  // A passage the reader cannot open (no accession, a raw extract) still
  // shows its excerpt and link here, next to the reader's reason.
  if (kind === "passage" && openPassage(found.citation)) return;
  useChatStore.getState().openEvidence(answerId, target);
}

const chipClass = (target: string) => {
  const first = target[0]?.toUpperCase();
  return `tm-cite${first === "D" ? " d" : first === "W" ? " w" : first === "F" ? " f" : ""}`;
};

export function DockChip({ marker, target, answerId, result, presentation }: { marker: string; target: string; answerId: string; result: AnswerResult; presentation: Presentation }) {
  const open = useChatStore((state) => state.evidence?.answerId === answerId && state.evidence.n === target);
  const web = target.toUpperCase().startsWith("W");
  const card = web ? null : presentation.citations.find((candidate) => candidate.n === target);
  const what = web ? "web source" : card?.kind === "fact" ? "reported figure" : card?.kind === "derived" ? "calculation" : "source passage";
  return (
    <button
      type="button"
      className={`${chipClass(target)}${open ? " on" : ""}`}
      data-cite={target}
      aria-label={`Open ${what} ${marker}${card ? ` · ${cardIdentity(card)}` : ""}`}
      title={card ? cardIdentity(card) : undefined}
      onClick={() => openCitation(answerId, result, presentation, target)}
    >
      {marker}
    </button>
  );
}

function Inlines({ inlines, ...chip }: { inlines: Inline[]; answerId: string; result: AnswerResult; presentation: Presentation }) {
  return (
    <>
      {inlines.map((segment, index) => {
        if (segment.kind === "text") return <Fragment key={index}>{segment.text}</Fragment>;
        if (segment.kind === "num") return <span key={index} className="tm-num">{segment.text}</span>;
        return <DockChip key={index} marker={segment.marker} target={segment.target} {...chip} />;
      })}
    </>
  );
}

function Paragraph({ lines, ...chip }: { lines: Line[]; answerId: string; result: AnswerResult; presentation: Presentation }) {
  const parts: React.ReactNode[] = [];
  let previousWasText = false;
  lines.forEach((line, index) => {
    if (line.kind === "heading") {
      parts.push(<span key={index} className="tm-a-h"><Inlines inlines={line.inlines} {...chip} /></span>);
      previousWasText = false;
      return;
    }
    if (previousWasText) parts.push(<br key={`br-${index}`} />);
    parts.push(<Inlines key={index} inlines={line.inlines} {...chip} />);
    previousWasText = true;
  });
  return <p>{parts}</p>;
}

/** The answer text as structure, with chips numbered as the answer cites them. */
export function DockAnswerBody({ answerId, result, presentation }: { answerId: string; result: AnswerResult; presentation: Presentation }) {
  const markers = (result.citations ?? []).map((citation) => String(citation.n));
  const blocks = tokenizeAnswer(result.answer ?? "", markers);
  const chip = { answerId, result, presentation };
  return (
    <div className="tm-a-body">
      {blocks.map((block, index) => block.kind === "paragraph"
        ? <Paragraph key={index} lines={block.lines} {...chip} />
        : <ul key={index}>{block.items.map((item, itemIndex) => <li key={itemIndex}><Inlines inlines={item} {...chip} /></li>)}</ul>)}
    </div>
  );
}

function figureText(citation: Citation): string {
  const figure = derivedFigure(citation);
  if (figure.value === null) return snippetText(citation) || EXCERPT_UNAVAILABLE;
  return figure.unit === "ratio" && figure.display === "multiple" ? formatMultiple(figure.value) : formatValue(figure.value, figure.unit);
}

/** The cell or passage a chip opened, under its answer: a fact's line, period
 *  and value; a calculation's formula, result and inputs (each input opens in
 *  turn); a passage's excerpt with the button that opens it in CF. */
export function CellDetail({ answerId, result, presentation }: { answerId: string; result: AnswerResult; presentation: Presentation }) {
  const evidence = useChatStore((state) => (state.evidence?.answerId === answerId ? state.evidence : null));
  const focusPending = useChatStore((state) => state.evidenceFocusPending);
  const root = useRef<HTMLElement>(null);
  const n = evidence?.n ?? null;
  const found = n ? citationFor(result, presentation, n) : null;

  // The chip hands focus to the detail once, as the classic pane does.
  const shown = found !== null;
  useEffect(() => {
    if (!shown || !focusPending) return;
    root.current?.focus();
    useChatStore.getState().consumeEvidenceFocus();
  }, [shown, n, focusPending]);

  if (!n || !found) return null;
  const { citation, card } = found;
  const kind = evidenceKind(citation, card);
  const close = () => useChatStore.getState().closeEvidence();
  const binding = factBinding(citation, card);
  const figure = derivedFigure(citation);
  const passage = passageText(citation);
  return (
    <section ref={root} className="tm-cell" tabIndex={-1} aria-label={`Source ${n} detail`}>
      <div className="tm-cell-h">
        <span className="tm-cell-n mono">[{n}]</span>
        <span className="tm-cell-id">{cardIdentity(card)}</span>
        <button type="button" className="tm-x" aria-label={`Close source ${n} detail`} onClick={close}>×</button>
      </div>
      {card.meta && <div className="tm-cell-meta">{card.meta}</div>}
      {card.synthetic_note && <div className="tm-cell-meta">{card.synthetic_note}</div>}
      {kind === "fact" && (
        <>
          {(card.fact_line ?? factLine(citation)) && <p className="tm-cell-fact">{card.fact_line ?? factLine(citation)}</p>}
          {citation.value !== null && citation.value !== undefined && (
            <table className="tm-cell-t">
              <thead><tr>{FACT_COLUMNS.map((column) => <th key={column} className={column === "Value" ? "num" : ""}>{column}</th>)}</tr></thead>
              <tbody><tr><td>{binding.line}</td><td className="mono">{binding.periodEnd}</td><td className="num mono">{formatValue(citation.value, binding.unit)}</td></tr></tbody>
            </table>
          )}
        </>
      )}
      {kind === "derived" && (
        <>
          <p><code>{figure.formula ? `${figure.formula} = ${figureText(citation)}` : figureText(citation)}</code></p>
          <p className="tm-cell-note">
            {COMPUTED_NOTE}
            {figure.inputs.length > 0 && <> {INPUTS_LABEL}:</>}
            {figure.inputs.map((input) => <Fragment key={input}> <DockChip marker={input} target={input} answerId={answerId} result={result} presentation={presentation} /></Fragment>)}
          </p>
        </>
      )}
      {(kind === "passage" || kind === "raw") && (
        <blockquote className="tm-cell-q">{(passage ?? snippetText(citation)) || EXCERPT_UNAVAILABLE}</blockquote>
      )}
      <div className="tm-cell-bind">
        <span className="tm-cell-k">{BINDING_LABEL} · [{n}]</span>{" "}
        {kind === "fact" && [binding.line && `Cell ${binding.line}`, binding.unit, binding.periodEnd && `period ended ${binding.periodEnd}`, binding.formFiled, binding.accession && `accession ${binding.accession}`].filter(Boolean).join(" · ")}
        {kind === "derived" && (figure.formula ? `${figure.formula} = ${figureText(citation)}` : figureText(citation))}
        {kind === "passage" && passageBinding(citation, card)}
        {kind === "raw" && sourceContextBinding(citation)}
      </div>
      <div className="tm-cell-acts">
        {kind === "passage" && documentTargetForCitation(citation) && <button type="button" className="tm-btn" onClick={() => openPassage(citation)}>Open in CF reader</button>}
        {card.url && card.link_label && <a href={card.url} target="_blank" rel="noopener noreferrer" aria-label={card.link_aria ?? `${card.link_label} in a new tab`}>{card.link_label}</a>}
      </div>
    </section>
  );
}
