import { useState } from "react";
import { useAppStore } from "../../state/store";
import { downloadMemo, researchMemo } from "./export";
import { NOTE_LIMIT, useResearchStore } from "./store";
import { AlertsPane } from "../alerts/AlertsPane";
import "./research.css";
import { SavedAnswerCard } from "./SavedAnswerCard";
import { openIndexedPin, savedPinEvidence } from "./pinNavigation";
import { InvestigationsSection } from "./InvestigationsSection";

export function ResearchPane() {
  const ticker = useAppStore((state) => state.ticker);
  const { notes, pins, answers, unsavedAnswers, unconfirmedAnswers, removeAnswer, noteSavedAt, unsavedNotes, unconfirmedNotes, storageError, noteConflicts, setNote, removePin, resolveNoteConflict, retryPersistence } = useResearchStore();
  const [notice, setNotice] = useState<string | null>(null);
  const note = notes[ticker] ?? "";
  const savedAt = noteSavedAt[ticker];
  const saveStatus = unconfirmedNotes[ticker] ? "Save status unavailable"
    : noteConflicts[ticker] ? "Unsaved changes · Conflict with another tab"
    : unsavedNotes[ticker] ? "Unsaved changes in this tab"
    : ticker in notes ? "Saved in this browser"
    : storageError ? "Save status unavailable" : "No saved note yet";
  const companyPins = pins.filter((pin) => pin.ticker === ticker);
  const companyAnswers = answers.filter((answer) => answer.ticker === ticker);
  const exportMemo = () => {
    try { downloadMemo(ticker, researchMemo(ticker, note, companyPins, companyAnswers, {
      savedAt: savedAt ?? null,
      status: unconfirmedNotes[ticker] ? "unconfirmed" : noteConflicts[ticker] ? "conflict" : unsavedNotes[ticker] ? "unsaved" : "saved",
    })); setNotice("Research memo downloaded with source details."); }
    catch { setNotice("The memo could not be downloaded. Copy your notes before closing."); }
  };
  return <div className="research-pane" aria-label="Company notes and pins">
    <div className="research-heading"><h2>{ticker} research</h2><button onClick={exportMemo} aria-describedby="research-memo-scope">Export memo</button></div>
    <p className="muted">Personal notes, answer snapshots and evidence saved in this browser. Notes are separate from verified filing answers.</p>
    <p className="muted" id="research-memo-scope">The company memo includes the note, saved evidence and saved answers. Each investigation has its own version export.</p>
    <InvestigationsSection ticker={ticker} />
    {storageError && <div role="alert" className="source-note"><p>{storageError}</p><button onClick={retryPersistence}>Retry saving</button></div>}
    {noteConflicts[ticker] && <div role="alert" className="research-conflict"><p>These notes also changed in another tab. Your current text is preserved.</p><details><summary>View the other saved version</summary><p>{noteConflicts[ticker].savedText || "Empty note"}</p></details><div className="document-controls"><button onClick={() => resolveNoteConflict(ticker, "keep-local")}>Keep my text</button><button onClick={() => resolveNoteConflict(ticker, "use-saved")}>Use the other saved version</button></div></div>}
    {notice && <p role="status">{notice}</p>}
    <label className="research-notes">Notes for {ticker}<textarea value={note} maxLength={NOTE_LIMIT} onChange={(event) => setNote(ticker, event.target.value)} placeholder="Your thesis, open questions, and things to verify…" /></label>
    <p className="research-saved"><span role="status">{saveStatus}{savedAt
      ? <> · Last saved <time dateTime={savedAt} title={savedAt}>{new Date(savedAt).toLocaleString()}</time></>
      : ticker in notes ? " · Save time unknown" : ""}</span> · {note.length.toLocaleString()} / {NOTE_LIMIT.toLocaleString()} characters</p>
    <h3>Saved evidence <span className="badge">{companyPins.length}</span></h3>
    {!companyPins.length && <p className="document-empty">Open a citation or financial figure, then choose Save source to pin the evidence here.</p>}
    {companyPins.map((pin) => {
      const source = pin.bundle.citations.find((citation) => String(citation.n) === pin.rootId);
      const canOpen = Boolean(savedPinEvidence(pin));
      return <article className="research-pin" key={pin.id}>
        <span className="chip">{pin.bundle.is_synthetic ? "Synthetic demo snapshot" : "Filing source snapshot"}</span>
        <h4>{source?.header ?? source?.metric ?? "Saved evidence"}</h4>
        <p>{source?.snippet || "Open the source to inspect its exact value and inputs."}</p>
        <small className="muted">{source?.form} · {source?.period_label ?? source?.period_end ?? source?.period} · Saved {pin.savedAt.slice(0, 10)}</small>
        {!canOpen && <p>Missing or conflicting source details. The snapshot is retained in your memo export.</p>}
        <div className="document-controls"><button disabled={!canOpen} onClick={() => setNotice(openIndexedPin(pin.id, "evidence"))}>Open saved source</button><button onClick={() => removePin(pin.id)} aria-label={`Remove saved source ${source?.header ?? pin.rootId}`}>Remove pin</button></div>
      </article>;
    })}
    <h3>Saved answers <span className="badge">{companyAnswers.length}</span></h3>
    {!companyAnswers.length && <p className="document-empty">Choose Save answer below a completed answer to keep its text and source references here.</p>}
    {companyAnswers.map((answer) => <SavedAnswerCard key={answer.id} answer={answer} unsaved={Boolean(unsavedAnswers[answer.id])} unconfirmed={Boolean(unconfirmedAnswers[answer.id])} remove={() => removeAnswer(answer.id)} />)}
    <AlertsPane ticker={ticker} />
  </div>;
}
