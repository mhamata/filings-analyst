import { useState } from "react";
import { openStandaloneEvidence } from "../evidence/open";
import { answerText, referenceText, savedAnswerEvidence, type SavedAnswer } from "./answerSnapshot";
import { SavedReport } from "./SavedReport";
import { earningsCitationResolver } from "../financials/earningsMeaning";
import { ANSWER_EXPORTS } from "../account/ExportButtons";
import { AccountCopyStatus } from "./AccountCopyStatus";
import { answerRecordInput } from "./accountSync";

export function SavedAnswerCard({ answer, unsaved, unconfirmed, remove }: {
  answer: SavedAnswer; unsaved: boolean; unconfirmed: boolean; remove: () => void;
}) {
  const [notice, setNotice] = useState("");
  const resolve = earningsCitationResolver(answer.references.map((entry) => entry.citation));
  const copy = async () => {
    try { await navigator.clipboard.writeText(answerText(answer)); setNotice("Saved answer and source references copied."); }
    catch { setNotice("Clipboard unavailable. Export the company memo to keep this answer and its sources."); }
  };
  return <article className="research-pin saved-answer">
    <span className="chip">{answer.isSynthetic ? "Synthetic demo answer snapshot" : "Answer snapshot"}</span>
    <h4>{answer.question || "Saved answer"}</h4>
    <p>{answer.trustLine}</p>
    {answer.requestTicker !== answer.ticker && <p>Originally asked with {answer.requestTicker} selected; this answer identifies {answer.ticker}.</p>}
    <small className="muted">{answer.ticker} · Answer {answer.answerId} · Snapshot created {answer.savedAt.slice(0, 10)} · {unconfirmed ? "Save status unavailable" : unsaved ? "Unsaved in this tab" : "Saved in this browser"}</small>
    <details><summary>Read saved answer and sources</summary>
      {answer.sourceScope && <p>Selected filing scope: {answer.sourceScope}</p>}
      <p>{answer.text}</p>
      {answer.limitations.map((note, index) => <p className="source-note" key={index}>{note}</p>)}
      <SavedReport answer={answer} />
      <h5>{answer.isSynthetic ? "Synthetic demo references" : "Source references"}</h5>
      {!answer.references.length && <p>No source references were supplied for this answer.</p>}
      {answer.references.map((entry, index) => {
        const rootId = String(entry.citation.n);
        const bundle = savedAnswerEvidence(answer, rootId);
        return <div className="saved-answer-reference" key={`${rootId}-${index}`}>
          <pre>{referenceText(entry, resolve)}</pre>
          {bundle ? <button type="button" onClick={() => openStandaloneEvidence(bundle, rootId)}>Open saved source [{rootId}]</button>
            : <p className="muted">Source navigation unavailable: this reference or its formula inputs are missing, conflicting or unreadable.</p>}
        </div>;
      })}
    </details>
    <div className="document-controls"><button type="button" onClick={() => void copy()}>Copy saved answer with citations</button><button type="button" onClick={remove} aria-label={`Remove saved answer ${answer.question || answer.answerId}`}>Remove saved answer</button></div>
    {notice && <p role="status">{notice}</p>}
    {!unsaved && !unconfirmed && <AccountCopyStatus recordId={answer.id} build={() => answerRecordInput(answer.id)} localLabel="Answer saved on this device"
      exports={ANSWER_EXPORTS} exportLabel={`Exports from the account copy of ${answer.question || "this answer"}`} />}
  </article>;
}
