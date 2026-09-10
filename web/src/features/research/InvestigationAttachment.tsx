import { useId, useState } from "react";
import { openStandaloneEvidence } from "../evidence/open";
import { referenceText, savedAnswerEvidence } from "./answerSnapshot";
import type { InvestigationAttachment as Attachment, InvestigationStance } from "./investigationModels";
import { INVESTIGATION_TEXT_LIMIT } from "./investigationModels";
import { savedPinEvidence } from "./pinNavigation";
import { SavedReport } from "./SavedReport";
import { pinReferenceText } from "./export";
import { EconomicAttachment } from "./EconomicAttachment";
import { earningsCitationResolver } from "../financials/earningsMeaning";

export const INVESTIGATION_STANCES: Record<InvestigationStance, string> = {
  supports: "Supporting", challenges: "Opposing", context: "Context",
};

export function attachmentTitle(attachment: Attachment): string {
  if (attachment.snapshot.kind === "economic") return attachment.snapshot.economic.release.title;
  if (attachment.snapshot.kind === "answer") return attachment.snapshot.answer.question || "Saved answer";
  const { pin } = attachment.snapshot;
  const source = pin.bundle.citations.find((citation) => String(citation.n) === pin.rootId);
  return source?.header || source?.metric || "Saved evidence";
}

/** Classification and commentary belong to the investigator. Embedded source
 * snapshots are read-only and do not depend on the current saved-pin library. */
export function InvestigationAttachment({ attachment, onChange, onRemove }: {
  attachment: Attachment;
  onChange?: (patch: Partial<Pick<Attachment, "stance" | "note">>) => void;
  onRemove?: () => void;
}) {
  const [notice, setNotice] = useState<string | null>(null);
  const noteId = useId();
  const snapshot = attachment.snapshot;
  const pin = snapshot.kind === "pin" ? snapshot.pin : null;
  const answer = snapshot.kind === "answer" ? snapshot.answer : null;
  const economic = snapshot.kind === "economic" ? snapshot.economic : null;
  const title = attachmentTitle(attachment);
  // Economic publishers keep their own identity; an investigation's company
  // never becomes the owner of a macro release or a fabricated SEC citation.
  const owner = pin?.ticker ?? answer?.ticker ?? economic!.provenance.source;
  const savedAt = pin?.savedAt ?? answer?.savedAt ?? economic!.savedAt;
  const synthetic = pin ? pin.bundle.is_synthetic : answer ? answer.isSynthetic : economic!.provenance.is_synthetic;
  const source = pin?.bundle.citations.find((citation) => String(citation.n) === pin.rootId);
  const evidence = pin ? savedPinEvidence(pin) : null;
  const resolve = earningsCitationResolver(pin?.bundle.citations ?? answer?.references.map((entry) => entry.citation) ?? []);
  const openPin = () => {
    if (!pin || !evidence) return;
    try { openStandaloneEvidence(evidence, pin.rootId); }
    catch { setNotice("The source view could not open. The attached snapshot remains readable here."); }
  };
  return <article className="investigation-attachment" aria-label={`Attached ${pin ? "evidence" : economic ? "economic release" : "answer"}: ${title}`}>
    <div className="investigation-attachment-meta"><strong>{owner}</strong><span>{synthetic ? "Synthetic demo snapshot" : pin ? "Filing source snapshot" : economic ? "Economic publisher snapshot" : "Saved answer snapshot"}</span></div>
    <h5>{title}</h5>
    <p className="investigation-date">Snapshot created <time dateTime={savedAt}>{savedAt}</time></p>
    {onChange ? <label>How this relates to my question<select value={attachment.stance}
      onChange={(event) => onChange({ stance: event.target.value as InvestigationStance })}>
      {Object.entries(INVESTIGATION_STANCES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
    </select></label> : <p><strong>{INVESTIGATION_STANCES[attachment.stance]}</strong> · Your classification</p>}
    {onChange ? <><label>My explanation<textarea value={attachment.note} maxLength={INVESTIGATION_TEXT_LIMIT} rows={3} aria-describedby={noteId}
      onChange={(event) => onChange({ note: event.target.value })} placeholder="Explain why this source supports, challenges or adds context to your view." /></label>
      <p className="investigation-guidance" id={noteId}>{attachment.note.length.toLocaleString("en-US")} of {INVESTIGATION_TEXT_LIMIT.toLocaleString("en-US")} characters</p></>
      : attachment.note && <p className="investigation-user-text"><strong>My explanation</strong>{"\n"}{attachment.note}</p>}
    <details className="investigation-snapshot"><summary>Read complete attached snapshot</summary>
      {economic && <EconomicAttachment economic={economic} />}
      {source && <p className="investigation-date">{[source.form, source.accession, source.period_label ?? source.period_end ?? source.period].filter(Boolean).join(" · ")}</p>}
      {pin && pin.bundle.citations.map((citation, index) => <pre key={`${citation.n}-${index}`}>{pinReferenceText(citation, pin.ticker, resolve)}</pre>)}
      {answer && <>
        <p>{answer.trustLine}</p>
        {answer.requestTicker !== answer.ticker && <p>Originally asked with {answer.requestTicker} selected; this answer identifies {answer.ticker}.</p>}
        {answer.sourceScope && <p>Selected filing scope: {answer.sourceScope}</p>}
        <p className="investigation-user-text">{answer.text}</p>
        {answer.limitations.map((note, index) => <p className="source-note" key={index}>{note}</p>)}
        <SavedReport answer={answer} />
        <h6>Original answer references</h6>
        {!answer.references.length && <p>No source references were supplied for this answer.</p>}
        {answer.references.map((entry, index) => {
          const id = String(entry.citation.n), bundle = savedAnswerEvidence(answer, id);
          return <div key={`${id}-${index}`}><pre>{referenceText(entry, resolve)}</pre>{bundle
            ? <button type="button" onClick={() => {
              try { openStandaloneEvidence(bundle, id); }
              catch { setNotice("The source view could not open. The attached answer remains readable here."); }
            }}>Open attached answer source [{id}]</button>
            : <p>Source navigation unavailable: the original reference or its inputs are incomplete, conflicting or unreadable.</p>}</div>;
        })}
      </>}
      <details><summary>Exact original snapshot record</summary><pre>{JSON.stringify(snapshot, null, 2)}</pre></details>
    </details>
    {pin && <><button type="button" disabled={!evidence} onClick={openPin}>Open attached source</button>
      {!evidence && <p>Source navigation unavailable. Read the retained snapshot above.</p>}</>}
    {onRemove && <button type="button" onClick={onRemove}>Remove attachment from draft</button>}
    {notice && <p role="status">{notice}</p>}
  </article>;
}
