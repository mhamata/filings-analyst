// The evidence pane: the cited passage, cell or formula for the citation a
// chip opened, its binding line, the actions and, for a report, the facts
// table as a navigator. Words come from the presentation's citation card;
// only the layout and the highlight are decided here.
import { Fragment, useEffect, useRef, useState, type KeyboardEvent } from "react";

import type { Citation, Presentation, PresentationCitation } from "../../api/answers";
import { formPillClass } from "../../lib/format";
import { isTypingTarget } from "../../lib/hotkeys";
import { evidenceCitation, formatValue } from "../../lib/report";
import { useChatStore, type AssistantMessage, type ChatMessage, type EvidenceRef } from "../../state/chat";
import { CitationChip } from "../chat/CitationChip";
import { EXCERPT_UNAVAILABLE, fallbackPresentation, presentationOf } from "../chat/fallbacks";
import { FactsTable } from "../report/FactsTable";
import {
  BINDING_LABEL,
  COMPUTED_NOTE,
  COPIED_NOTE,
  COPY_LABEL,
  COPY_UNAVAILABLE_NOTE,
  EMPTY_COPY,
  FACT_COLUMNS,
  FORM_UNAVAILABLE,
  INPUTS_LABEL,
  cardIdentity,
  copyText,
  derivedFigure,
  evidenceKind,
  factBinding,
  factLine,
  highlight,
  navigatorSummary,
  passageBinding,
  passageText,
  snippetText,
  type EvidenceKind,
} from "./copy";

export interface Selection {
  message: AssistantMessage;
  citation: Citation;
  card: PresentationCitation;
  presentation: Presentation;
  n: string;
}

/** The citation a chip opened, with its presentation card. A report cell the
 *  narrative never cited has no citation of its own and is rebuilt from the
 *  report; a real report also hides the F cards from the sources list, so a
 *  cell's card is rebuilt on this side when the presentation left it out. */
export function findSelection(messages: readonly ChatMessage[], evidence: EvidenceRef): Selection | null {
  const message = messages.find((candidate) => candidate.id === evidence.answerId);
  if (!message || message.role !== "assistant" || !message.result) return null;
  const result = message.result;
  const citation = evidenceCitation(result, evidence.n);
  if (!citation) return null;
  const presentation = presentationOf(result);
  const card = presentation.citations.find((candidate) => candidate.n === evidence.n) ?? fallbackPresentation({ ...result, citations: [citation] }).citations[0];
  if (!card) return null;
  return { message, citation, card, presentation, n: evidence.n };
}

/** The open citation's marker for the Evidence tab; nothing when the pane
 *  is at rest. */
export function EvidenceBadge() {
  const n = useChatStore((state) => state.evidence?.n ?? null);
  if (!n) return null;
  return <span className="badge evid-badge" data-testid="evidence-badge">{n}</span>;
}

function Head({ n, citation, card }: { n: string; citation: Citation; card: PresentationCitation }) {
  const form = citation.form || (card.form !== FORM_UNAVAILABLE ? card.form : "");
  const accession = citation.accession || card.accession;
  return (
    <div className="ehead">
      <span className="n">[{n}]</span>
      <span className="doc">{cardIdentity(card)}</span>
      {form && <span className={`fpill ${formPillClass(form)}`}>{form}</span>}
      {accession && <span className="acc">{accession}</span>}
    </div>
  );
}

/** A passage with the cited sentence marked; the whole snippet stands in
 *  when the block itself was not sent. */
function PassageExcerpt({ citation }: { citation: Citation }) {
  const text = passageText(citation);
  const snippet = snippetText(citation);
  if (!text) return <p><mark className="hl">{snippet || EXCERPT_UNAVAILABLE}</mark></p>;
  let marked = false;
  return (
    <>
      {text.split(/\n{2,}/).map((paragraph, index) => {
        const found = marked ? null : highlight(paragraph, snippet);
        if (!found) return <p key={index}>{paragraph}</p>;
        marked = true;
        return (
          <p key={index}>
            {found.before}<mark className="hl">{found.match}</mark>{found.after}
          </p>
        );
      })}
    </>
  );
}

/** A statement cell: the fact line above the cell itself. */
function FactExcerpt({ citation, card }: { citation: Citation; card: PresentationCitation }) {
  const line = card.fact_line ?? factLine(citation);
  const binding = factBinding(citation, card);
  const hasValue = citation.value !== null && citation.value !== undefined;
  if (!line && !hasValue) return <p><mark className="hl">{snippetText(citation) || EXCERPT_UNAVAILABLE}</mark></p>;
  return (
    <>
      {line && <p className="fact">{line}</p>}
      {hasValue && (
        <div className="scroll">
          <table className="tbl">
            <thead>
              <tr>{FACT_COLUMNS.map((column) => <th key={column} className={column === "Value" ? "num" : ""}>{column}</th>)}</tr>
            </thead>
            <tbody>
              <tr className="hl">
                <td>{binding.line}</td>
                <td>{binding.periodEnd}</td>
                <td className="num">{formatValue(citation.value, binding.unit)}</td>
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

/** A computed figure: its formula and result, with the inputs as chips that
 *  open their own cells in this pane. */
function DerivedExcerpt({ citation, answerId }: { citation: Citation; answerId: string }) {
  const figure = derivedFigure(citation);
  const result = figure.value === null ? snippetText(citation) : formatValue(figure.value, figure.unit);
  return (
    <>
      <p><code>{figure.formula ? `${figure.formula} = ${result}` : result}</code></p>
      <p className="faint">
        {COMPUTED_NOTE}
        {figure.inputs.map((input) => <Fragment key={input}> <CitationChip marker={input} target={input} answerId={answerId} /></Fragment>)}
      </p>
    </>
  );
}

function Excerpt({ kind, citation, card, answerId }: { kind: EvidenceKind; citation: Citation; card: PresentationCitation; answerId: string }) {
  return (
    <div className="excerpt">
      {card.meta && <div className="doctitle">{card.meta}</div>}
      {kind === "derived" && <DerivedExcerpt citation={citation} answerId={answerId} />}
      {kind === "fact" && <FactExcerpt citation={citation} card={card} />}
      {kind === "passage" && <PassageExcerpt citation={citation} />}
    </div>
  );
}

function Binding({ kind, n, citation, card, answerId }: { kind: EvidenceKind; n: string; citation: Citation; card: PresentationCitation; answerId: string }) {
  let body: React.ReactNode;
  if (kind === "derived") {
    const figure = derivedFigure(citation);
    const result = figure.value === null ? snippetText(citation) : formatValue(figure.value, figure.unit);
    body = (
      <>
        {figure.formula && <><code>{figure.formula}</code> = </>}<code>{result}</code>
        {figure.inputs.length > 0 && (
          <>
            {" · "}{INPUTS_LABEL}
            {figure.inputs.map((input) => <Fragment key={input}> <CitationChip marker={input} target={input} answerId={answerId} /></Fragment>)}
          </>
        )}
      </>
    );
  } else if (kind === "fact") {
    const parts = factBinding(citation, card);
    const segments: React.ReactNode[] = [];
    if (parts.line) segments.push(<span key="line">Cell <code>{parts.line}</code></span>);
    if (parts.unit) segments.push(<span key="unit">{parts.unit}</span>);
    if (parts.periodEnd) segments.push(<span key="period">period ended {parts.periodEnd}</span>);
    if (parts.formFiled) segments.push(<span key="form">{parts.formFiled}</span>);
    if (parts.accession) segments.push(<span key="acc">accession <code>{parts.accession}</code></span>);
    body = segments.map((segment, index) => <span key={index}>{index > 0 ? " · " : ""}{segment}</span>);
  } else {
    body = passageBinding(citation, card);
  }
  return (
    <div className="binding">
      <div className="k">{BINDING_LABEL} · [{n}]</div>
      {body}
    </div>
  );
}

function Actions({ n, citation, card }: { n: string; citation: Citation; card: PresentationCitation }) {
  const [note, setNote] = useState<string | null>(null);
  const copy = async () => {
    try {
      const clipboard = navigator.clipboard;
      if (!clipboard || typeof clipboard.writeText !== "function") throw new Error("clipboard unavailable");
      await clipboard.writeText(copyText(citation, card, n));
      setNote(COPIED_NOTE);
    } catch {
      setNote(COPY_UNAVAILABLE_NOTE);
    }
  };
  return (
    <div className="eacts">
      {card.url && card.link_label && (
        <a href={card.url} target="_blank" rel="noopener noreferrer" aria-label={`${card.link_label} in a new tab`}>{card.link_label}</a>
      )}
      <button type="button" onClick={() => void copy()}>{COPY_LABEL}</button>
      {note && <span className="status" role="status">{note}</span>}
    </div>
  );
}

export function EvidencePane() {
  const evidence = useChatStore((state) => state.evidence);
  const messages = useChatStore((state) => state.messages);
  const openEvidence = useChatStore((state) => state.openEvidence);
  const stepEvidence = useChatStore((state) => state.stepEvidence);
  const focusPending = useChatStore((state) => state.evidenceFocusPending);
  const consumeEvidenceFocus = useChatStore((state) => state.consumeEvidenceFocus);
  const root = useRef<HTMLDivElement>(null);
  const selection = evidence ? findSelection(messages, evidence) : null;

  // A chip that opened a citation hands focus to the pane once, so the reader
  // lands on what they opened; switching to the Evidence tab by hand does not.
  useEffect(() => {
    if (!focusPending) return;
    root.current?.focus();
    consumeEvidenceFocus();
  }, [focusPending, consumeEvidenceFocus]);

  // [ and ] step through the latest answer's citations while the pane has
  // focus. The event stops here so a shell-wide binding does not step twice.
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.metaKey || event.ctrlKey || event.altKey || isTypingTarget(event.target)) return;
    if (event.key !== "[" && event.key !== "]") return;
    event.preventDefault();
    event.stopPropagation();
    stepEvidence(event.key === "]" ? 1 : -1);
  };

  if (!selection) {
    return (
      <div className="epane" data-testid="evidence" ref={root} role="region" tabIndex={0} aria-label="Evidence" onKeyDown={onKeyDown}>
        <div className="empty">{EMPTY_COPY}</div>
      </div>
    );
  }
  const { message, citation, card, presentation, n } = selection;
  const kind = evidenceKind(citation, card);
  const result = message.result;
  const report = result?.report ?? null;
  const factsTitle = report ? navigatorSummary(report, presentation.report?.facts_summary) : null;
  return (
    <div className="epane" data-testid="evidence" ref={root} role="region" tabIndex={0} aria-label="Evidence" onKeyDown={onKeyDown}>
      <Head n={n} citation={citation} card={card} />
      <Excerpt kind={kind} citation={citation} card={card} answerId={message.id} />
      <Binding kind={kind} n={n} citation={citation} card={card} answerId={message.id} />
      <Actions n={n} citation={citation} card={card} />
      {report && factsTitle && (
        <FactsTable
          report={report}
          answerId={message.id}
          summary={factsTitle}
          open
          anchors={false}
          current={n}
          canOpen={(id) => result !== null && evidenceCitation(result, id) !== null}
          onOpen={(id) => openEvidence(message.id, id)}
        />
      )}
    </div>
  );
}
