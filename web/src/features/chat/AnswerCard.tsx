// One answer card in the contract's fixed order: trust line, body, report,
// withheld note, next actions, web background, sources, feedback, follow-ups.
// The words are the presentation's; a result without one still renders.
import { GROUNDED_ROUTES, type Tone } from "../../api/answers";
import { useChatStore, type AssistantMessage } from "../../state/chat";
import { ReportCard } from "../report/ReportCard";
import { WebCard } from "../webcard/WebCard";
import { AnswerBody } from "./AnswerBody";
import { Feedback } from "./Feedback";
import { NextActions } from "./NextActions";
import { SourcesList } from "./SourcesList";
import { SuggestionChips } from "./SuggestionChips";
import { WithheldNote } from "./WithheldNote";
import { PrintSources } from "./PrintSources";
import { presentationOf } from "./fallbacks";
import { AnswerActions } from "./AnswerActions";

/** The token behind a route tone; the trust dot and the card edge share it. */
export function routeColor(tone: Tone): string {
  if (tone === "muted") return "var(--muted)";
  const token = tone === "service_error" ? "refusal" : tone.replace(/_/g, "-");
  return `var(--route-${token})`;
}

export function AnswerCard({ message, isLast }: { message: AssistantMessage; isLast: boolean }) {
  const ask = useChatStore((state) => state.ask);
  const streaming = useChatStore((state) => state.streaming);
  const result = message.result;
  if (!result) return null;
  const presentation = presentationOf(result);
  const pending = message.pending;
  const citations = result.citations ?? [];
  const queryId = typeof result.query_id === "number" ? result.query_id : null;
  // A report is only shown for a verified answer; an error result keeps its
  // words and drops the tables, as answer_card does.
  const showReport = Boolean(result.report) && !result.error_code && !result.verification_failed;
  // Thumbs need a persisted query and a rateable route; never while pending.
  const canRate = !pending && result.can_rate !== false && queryId !== null && result.route !== "service_error";
  // The background card streams under a grounded answer while the search runs;
  // once done, the final enrichment (or its empty note) takes its place.
  const showStreamingWeb = pending && message.enrich && !result.is_synthetic && GROUNDED_ROUTES.has(result.route);
  // != null: an older server's frame may leave enrichment out altogether.
  const showFinalWeb = !pending && (result.enrichment != null || presentation.web !== null);
  const suggestions = result.suggestions ?? [];
  return (
    <article className={`answer route-${presentation.route_tone}`} data-answer={message.id}>
      <div className="trust">
        <span className="dot" style={{ background: routeColor(presentation.route_tone) }} aria-hidden="true" />
        {presentation.trust_line}
        <span className="badge">{presentation.badge.label}</span>
        {presentation.ticker_chips.map((ticker) => <span className="chip" key={ticker}>{ticker}</span>)}
        {presentation.tier_chip && <span className="chip subtle">{presentation.tier_chip}</span>}
      </div>
      {result.filing_scope && <div className="source-note" role="note"><strong>Selected filing scope · {result.filing_scope.ticker}</strong><p>{result.filing_scope.accessions.join(" · ")}</p><p>{result.filing_scope.message}</p></div>}
      <AnswerBody text={result.answer} answerId={message.id} markers={citations.map((citation) => String(citation.n))} />
      {showReport && result.report && <ReportCard report={result.report} presentation={presentation} answerId={message.id} />}
      <WithheldNote presentation={presentation} />
      <NextActions message={message} presentation={presentation} />
      {showStreamingWeb && <WebCard enrichment={message.background} presentation={presentation} answerId={message.id} queryId={null} streaming />}
      {showFinalWeb && <WebCard enrichment={result.enrichment} presentation={presentation} answerId={message.id} queryId={queryId} streaming={false} />}
      <SourcesList result={result} presentation={presentation} answerId={message.id} />
      {/* Printed references retain all raw facts and formula inputs, including
          cells hidden from the compact on-screen source list. */}
      <PrintSources citations={citations} synthetic={Boolean(result.is_synthetic)} report={showReport ? result.report : null} />
      <AnswerActions message={message} />
      {canRate && queryId !== null && <Feedback message={message} queryId={queryId} rating={presentation.rating} />}
      {!pending && isLast && suggestions.length > 0 && (
        <SuggestionChips questions={suggestions} disabled={streaming} onPick={(question) => { if (message.filingScope) void ask(question, { ticker: message.ticker, filingScope: message.filingScope }); else void ask(question); }} label="Follow-up questions" />
      )}
    </article>
  );
}
