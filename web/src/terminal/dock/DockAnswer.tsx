// One turn of a dock thread: the question bubble with its stamp, the stream
// status while frames arrive (D11: label, word count and caret, never a
// simulated token reveal), then the verified answer at `answer`, the web
// background while it streams, and rating, follow-ups and actions at `done`.
// Grounded answers end with the coverage block (A8); refusals render as
// refusals. Classic pieces are hosted where they already take the message.
import { GROUNDED_ROUTES, type Presentation, type PresentationAction } from "../../api/answers";
import { AnswerActions } from "../../features/chat/AnswerActions";
import { routeColor } from "../../features/chat/AnswerCard";
import { Feedback } from "../../features/chat/Feedback";
import { SourcesList } from "../../features/chat/SourcesList";
import { actionLabel, presentationOf } from "../../features/chat/fallbacks";
import { ReportCard } from "../../features/report/ReportCard";
import { WebCard } from "../../features/webcard/WebCard";
import { useChatStore, type AssistantMessage, type UserMessage } from "../../state/chat";
import type { FnCode } from "../catalog";
import { askInDock, retryInDock, switchInDock } from "./actions";
import { coverageRows, FAILURE_ROUTES, REFUSAL_ROUTES, stampTime, type CoverageRow } from "./context";
import { CellDetail, DockAnswerBody, citationFor, openPassage } from "./DockCitations";
import type { QuestionStamp } from "./dockStore";

export function QuestionBubble({ question, stamp, ticker }: { question: UserMessage; stamp: QuestionStamp | undefined; ticker: string }) {
  const scope = stamp?.accessions.length ? ` · ${stamp.accessions.length === 1 ? "1 filing" : `${stamp.accessions.length} filings`}` : "";
  return (
    <div className="tm-q">
      <span className="tm-q-stamp mono">{ticker}{stamp?.fn ? ` · from ${stamp.fn}` : ""}{scope}{stamp ? ` · ${stampTime(stamp.at)}` : ""}</span>
      {question.text}
    </div>
  );
}

/** Status label, word count and caret while status and progress frames arrive. */
export function StreamStatus({ message }: { message: AssistantMessage }) {
  return (
    <div className="tm-ai-stage" role="status" aria-live="polite">
      <span className="tm-ai-stage-l">{message.label}</span>
      {message.words > 0 && <span className="tm-ai-words mono" data-testid="dock-words">{message.words} words drafted</span>}
      <span className="tm-ai-caret" aria-hidden="true" data-testid="dock-caret" />
    </div>
  );
}

export function Coverage({ rows }: { rows: CoverageRow[] }) {
  return (
    <div className="tm-cov" role="group" aria-label="Coverage">
      {rows.map((row) => (
        <div key={row.label} className={`tm-cov-row ${row.tone}`}>
          <span className="tm-cov-k">{row.label}</span>
          <span className="tm-cov-v">
            {row.text}
            {row.chip && <> <span className="tm-chip">{row.chip}</span></>}
            {row.items && row.items.length > 0 && (
              <details>
                <summary>Why</summary>
                <ul>{row.items.map((item, index) => <li key={index}>“{item.sentence}” <span className="tm-why">— {item.reason}</span></li>)}</ul>
              </details>
            )}
          </span>
        </div>
      ))}
    </div>
  );
}

function NextActions({ message, presentation, fn }: { message: AssistantMessage; presentation: Presentation; fn: FnCode | null }) {
  const streaming = useChatStore((state) => state.streaming);
  const actions = presentation.actions;
  if (!actions.length && !presentation.actions_note) return null;
  const run = (action: PresentationAction) => {
    const ticker = (action.ticker ?? "").toUpperCase();
    if (action.kind === "switch_ticker" && ticker) switchInDock(ticker, message, fn);
    else if (action.kind === "retry") retryInDock(message, fn);
    else if (action.kind === "ask_instead" && action.question) askInDock(action.question, { issuer: message.ticker, fn });
  };
  return (
    <div className="tm-a-next">
      {presentation.actions_note && <p className="tm-note">{presentation.actions_note}</p>}
      {actions.map((action, index) => {
        if (action.kind === "pending_filing") return action.caption ? <p className="tm-note" key={index}>{action.caption}</p> : null;
        const label = action.label ?? actionLabel(action);
        if (!label) return null;
        const ticker = (action.ticker ?? "").toUpperCase();
        // Ingestion review lives in the classic workspace, so the action opens it there.
        if (action.kind === "ingest") {
          return /^[A-Z0-9][A-Z0-9.-]{0,19}$/.test(ticker)
            ? <a key={index} className="tm-btn" href={`/?ticker=${encodeURIComponent(ticker)}`}>{label} · classic workspace</a>
            : null;
        }
        return <button type="button" className="tm-btn" key={index} disabled={streaming} onClick={() => run(action)}>{label}</button>;
      })}
    </div>
  );
}

export function DockAnswer({ message, isLast, stamp, fn }: { message: AssistantMessage; isLast: boolean; stamp: QuestionStamp | undefined; fn: FnCode | null }) {
  const streaming = useChatStore((state) => state.streaming);
  const result = message.result;
  if (!result) return null;
  const presentation = presentationOf(result);
  const pending = message.pending;
  const route = result.route;
  const refusal = REFUSAL_ROUTES.has(route);
  const failed = FAILURE_ROUTES.has(route);
  const queryId = typeof result.query_id === "number" ? result.query_id : null;
  const canRate = !pending && result.can_rate !== false && queryId !== null && route !== "service_error";
  const showReport = Boolean(result.report) && !result.error_code && !result.verification_failed;
  const showStreamingWeb = pending && message.enrich && !result.is_synthetic && GROUNDED_ROUTES.has(route);
  const showFinalWeb = !pending && (result.enrichment != null || presentation.web !== null);
  const rows = coverageRows({ result, presentation, ticker: message.ticker, pending, enrich: message.enrich, stamp });
  const firstPassage = presentation.citations.find((card) => card.kind === "passage");
  const suggestions = result.suggestions ?? [];
  const sources = rows ? presentation.citations.length : 0;
  return (
    <article className={`tm-a${refusal ? " refusal" : ""}${failed ? " failed" : ""}`} data-answer={message.id} data-route={route} aria-label={`Answer · ${presentation.badge.label}`}>
      <div className="tm-ahead">
        <span className="tm-route-dot" style={{ background: routeColor(presentation.route_tone) }} aria-hidden="true" />
        <span className="tm-ahead-t">{presentation.trust_line}</span>
        <span className="tm-abadge">{presentation.badge.label}</span>
      </div>
      {(presentation.ticker_chips.length > 0 || presentation.tier_chip || rows) && (
        <div className="tm-a-chips">
          {presentation.ticker_chips.map((ticker) => <span className="tm-chip mono" key={ticker}>{ticker}</span>)}
          {rows && <span className="tm-chip">{sources} {sources === 1 ? "source" : "sources"}</span>}
          {presentation.tier_chip && <span className="tm-chip subtle">{presentation.tier_chip}</span>}
        </div>
      )}
      <DockAnswerBody answerId={message.id} result={result} presentation={presentation} />
      <CellDetail answerId={message.id} result={result} presentation={presentation} />
      {showReport && result.report && <ReportCard report={result.report} presentation={presentation} answerId={message.id} />}
      {rows && <Coverage rows={rows} />}
      <NextActions message={message} presentation={presentation} fn={fn} />
      {showStreamingWeb && <WebCard enrichment={message.background} presentation={presentation} answerId={message.id} queryId={null} streaming
        onAsk={(question) => askInDock(question, { issuer: message.ticker, fn })} />}
      {showFinalWeb && <WebCard enrichment={result.enrichment} presentation={presentation} answerId={message.id} queryId={queryId} streaming={false}
        onAsk={(question) => askInDock(question, { issuer: message.ticker, fn })} />}
      {rows && <SourcesList result={result} presentation={presentation} answerId={message.id} />}
      {!pending && !refusal && !failed && (
        <div className="tm-a-acts">
          {firstPassage && (
            <button type="button" className="tm-btn" onClick={() => {
              const found = citationFor(result, presentation, firstPassage.n);
              if (found) openPassage(found.citation);
            }}>Open first source</button>
          )}
          <AnswerActions message={message} />
        </div>
      )}
      {canRate && queryId !== null && <Feedback message={message} queryId={queryId} rating={presentation.rating} />}
      {!pending && isLast && suggestions.length > 0 && (
        <div className="tm-a-follow" role="group" aria-label="Follow-up questions">
          {suggestions.map((question) => (
            <button type="button" key={question} disabled={streaming}
              onClick={() => askInDock(question, { issuer: message.ticker, fn, accessions: message.filingScope?.accessions ?? [] })}>{question}</button>
          ))}
        </div>
      )}
    </article>
  );
}
