import { useEffect, useRef, useState } from "react";
import { EconomicAttachment } from "./EconomicAttachment";
import { InvestigationAttachment } from "./InvestigationAttachment";
import { CalendarPreparationSection } from "./CalendarPreparationSection";
import { INVESTIGATION_FIELDS } from "./InvestigationEditor";
import { ResearchReadingView } from "./ResearchReadingView";
import { openInvestigation } from "./investigationNavigation";
import type { InvestigationDraft, InvestigationVersion } from "./investigationModels";
import { listEconomicSourceSaveIntents } from "./economicSourceSaveJournal";
import { reviewEconomicSourceSave, commitEconomicSourceSave, type EconomicSourceSaveReview, type EconomicSourceSaveResult } from "./economicSourceSaveRecovery";
import "./investigation-transfer.css";

function ReadAttemptRecord({ record }: { record: InvestigationDraft | InvestigationVersion }) {
  return <>
    <h3>{record.ticker} · {record.content.title || "Untitled investigation"}</h3>
    <p>Record {record.id} · Investigation {record.investigationId}</p>
    <p>Parent updates: {("baseVersionIds" in record ? record.baseVersionIds : record.parentVersionIds).join(", ") || "None"}</p>
    <dl className="investigation-record-fields">{INVESTIGATION_FIELDS.map(([field, label]) => <div key={field}>
      <dt>{label}</dt><dd>{record.content[field] || "Not recorded"}</dd>
    </div>)}</dl>
    {record.content.attachments.map((attachment) => <InvestigationAttachment key={attachment.id} attachment={attachment} />)}
    <CalendarPreparationSection content={record.content} />
  </>;
}

/** Opening the library makes no recovery or source request. The user explicitly
 * discovers a saved attempt, reviews it against current research, then resumes. */
export function EconomicSourceSaveRecoveryPanel() {
  const [attempts, setAttempts] = useState<Awaited<ReturnType<typeof listEconomicSourceSaveIntents>> | null>(null);
  const [review, setReview] = useState<EconomicSourceSaveReview | null>(null);
  const [result, setResult] = useState<EconomicSourceSaveResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const sequence = useRef(0);
  useEffect(() => () => { sequence.current += 1; }, []);

  async function discover() {
    if (busy) return;
    const current = ++sequence.current;
    setBusy(true); setReview(null); setResult(null); setNotice("Checking saved source attempts in this browser…");
    try {
      const found = await listEconomicSourceSaveIntents();
      if (current !== sequence.current) return;
      setAttempts(found); setNotice(found.length ? `${found.length} saved source attempts. Choose one to review.` : "No saved source attempts were found in this browser.");
    } catch (error) {
      if (current === sequence.current) setNotice(error instanceof Error ? error.message : "Saved source attempts could not be checked. Existing research remains available.");
    } finally { if (current === sequence.current) setBusy(false); }
  }

  async function inspect(id: string) {
    if (busy) return;
    const current = ++sequence.current;
    setBusy(true); setReview(null); setResult(null); setNotice("Checking the exact saved attempt and current research…");
    try {
      const next = await reviewEconomicSourceSave(id);
      if (current !== sequence.current) return;
      setReview(next); setNotice(next.message);
    } catch (error) {
      if (current === sequence.current) setNotice(error instanceof Error ? error.message : "This saved attempt could not be verified. Nothing was attached.");
    } finally { if (current === sequence.current) setBusy(false); }
  }

  async function resume(mode: "with_originals" | "readings_only", allowArchive: boolean) {
    if (busy || !review?.canCommit) return;
    const current = ++sequence.current;
    setBusy(true); setResult(null); setNotice(allowArchive ? "Retrieving the exact recorded originals and saving the reviewed draft…" : "Saving the reviewed draft…");
    try {
      const outcome = await commitEconomicSourceSave(review, { mode, allowArchive, isCurrent: () => current === sequence.current });
      if (current !== sequence.current) return;
      setResult(outcome); setNotice(outcome.message);
    } catch (error) {
      if (current === sequence.current) setNotice(error instanceof Error ? error.message : "The save could not be confirmed. The exact attempt remains available for review.");
    } finally { if (current === sequence.current) setBusy(false); }
  }

  const confirmed = result?.status === "saved";
  return <details className="investigation-transfer"><summary>Interrupted source saves</summary>
    <p>Review an interrupted economic attachment or publication association, including its original question and destination. Recovery requires your selection and review.</p>
    <button type="button" disabled={busy} onClick={() => void discover()}>Check saved source attempts</button>
    {notice && <p role="status">{notice}</p>}
    {attempts && <ul className="investigation-transfer-rows">{attempts.map((attempt) => <li key={attempt.id}>
      <strong>{attempt.ticker} · {attempt.title || "Untitled investigation"}</strong>
      <p>{attempt.kind === "calendar_publication" ? "Publication association" : "Economic attachment"} · Started {attempt.createdAt}</p>
      <p>{attempt.status === "complete" ? "Earlier save acknowledged. Review checks its current state again." : "Save awaiting confirmation."}</p>
      <button type="button" disabled={busy} onClick={() => void inspect(attempt.id)}>Review source save: {attempt.id}</button>
    </li>)}</ul>}
    {review && <section aria-label="Interrupted source save review" className="investigation-transfer-preview">
      <h3>{confirmed ? "Reviewed source save" : "Review the exact source save"}</h3>
      <p><strong>{review.intent.candidate.ticker} · {review.intent.candidate.content.title || "Untitled investigation"}</strong></p>
      <p className="investigation-transfer-text">Research question: {review.intent.candidate.content.question || "No question recorded"}</p>
      <p>{review.intent.target ? `Starting record: ${review.intent.target.id}. A separate complete draft preserves the starting record.` : "This attempt creates its original new named investigation."}</p>
      <p>Result draft: <code>{review.intent.candidate.id}</code></p>
      {review.destinationChanged && <p role="alert">Research has changed since this attempt began. Inspect the original starting record and its current state before saving the separate proposed draft.</p>}
      {review.alreadySaved && <p>The exact result draft is already saved. Rechecking this attempt does not create another copy.</p>}
      {review.sourceCompleteness !== "complete" && <p className="source-note">{review.sourceCompleteness === "partial" ? "This source has an incomplete original-file set. Available files do not make the full source set complete." : "This older source has no retained original files. Its readings and excerpts remain useful."}</p>}
      {review.missingCaptureIds.length > 0 && <p>{review.missingCaptureIds.length} recorded originals are missing locally. Exact archive retrieval is a separate action below; the publisher's current page cannot replace them.</p>}
      {review.unreadableCaptureIds.length > 0 && <p role="alert">{review.unreadableCaptureIds.length} recorded originals could not be verified or read in this browser. They remain untouched. You can inspect the complete proposal and save its readings without confirming original files.</p>}
      <ResearchReadingView title="Proposed source-save draft" buttonLabel="Read complete proposed draft"><ReadAttemptRecord record={review.intent.candidate} /></ResearchReadingView>
      {review.intent.target && <ResearchReadingView title="Original starting record" buttonLabel="Read original starting record"><ReadAttemptRecord record={review.intent.target} /></ResearchReadingView>}
      {review.currentTarget && <ResearchReadingView title="Current starting record" buttonLabel="Read current starting record"><ReadAttemptRecord record={review.currentTarget} /></ResearchReadingView>}
      <ResearchReadingView title={review.intent.source.release.title} buttonLabel="Inspect the exact attempted publication"><EconomicAttachment economic={review.intent.source} /></ResearchReadingView>
      {!confirmed && <div className="investigation-actions">
        {review.sourceCompleteness !== "legacy" && <button type="button" disabled={busy || !review.canCommit || review.missingCaptureIds.length > 0 || review.unreadableCaptureIds.length > 0}
          onClick={() => void resume("with_originals", false)}>Save reviewed draft with local originals</button>}
        {review.missingCaptureIds.length > 0 && <button type="button" disabled={busy || !review.canCommit || review.unreadableCaptureIds.length > 0}
          onClick={() => void resume("with_originals", true)}>Retrieve exact originals and save reviewed draft</button>}
        <button type="button" disabled={busy || !review.canCommit} onClick={() => void resume("readings_only", false)}>Save reviewed readings without confirming originals</button>
      </div>}
      {!review.canCommit && <p>This destination cannot currently accept the attempt. The saved source and proposed research remain available to inspect.</p>}
      <button type="button" disabled={busy} onClick={() => void inspect(review.intent.id)}>Review current state again</button>
      {result?.draft && <button type="button" onClick={() => {
        const draft = result.draft!;
        try { openInvestigation(draft.ticker, { investigationId: draft.investigationId, draftId: draft.id, inspectDraft: true }); }
        catch { setNotice("The saved draft could not open. It remains available in investigation search."); }
      }}>{confirmed ? "Inspect saved source draft" : "Inspect retained draft; completion unconfirmed"}</button>}
    </section>}
  </details>;
}
