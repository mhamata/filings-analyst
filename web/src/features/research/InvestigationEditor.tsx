import { useId, useState } from "react";
import { InvestigationAttachment, attachmentTitle } from "./InvestigationAttachment";
import {
  INVESTIGATION_ATTACHMENT_LIMIT, INVESTIGATION_TEXT_LIMIT, INVESTIGATION_TITLE_LIMIT,
  type InvestigationAttachment as Attachment, type InvestigationContent, type InvestigationDraft,
  type InvestigationPersistence, type InvestigationSnapshot, type InvestigationVersion,
} from "./investigationModels";
import { useResearchStore } from "./store";
import { CalendarPreparationSection } from "./CalendarPreparationSection";

// Structured preparation records have their own editor; treating them as a
// free-text investigation field would discard source identity and references.
export const INVESTIGATION_FIELDS: Array<[Exclude<keyof InvestigationContent, "attachments" | "title" | "calendarPreparations">, string, string]> = [
  ["question", "Research question", "What are you trying to understand?"],
  ["workingView", "My conclusion", "Your current view, including what remains uncertain."],
  ["assumptions", "My assumptions", "What needs to be true for your explanation to hold?"],
  ["openQuestions", "Open questions", "What still needs to be investigated?"],
  ["reviewTriggers", "What would make me reconsider", "What new evidence or development should prompt another review?"],
];
export const INVESTIGATION_SAVE_LABELS: Record<InvestigationPersistence, string> = {
  saved: "Draft saved in this browser", unsaved: "Draft has unsaved changes in this tab", unconfirmed: "Draft save status unavailable",
};

function snapshotIdentity(snapshot: InvestigationSnapshot): string {
  return `${snapshot.kind}:${snapshot.kind === "pin" ? snapshot.pin.id : snapshot.kind === "economic" ? snapshot.economic.id : snapshot.answer.id}`;
}

function AttachmentPicker({ ticker, attachments, onAttach }: {
  ticker: string; attachments: Attachment[]; onAttach: (attachment: Attachment) => void;
}) {
  const { pins, answers, storageError } = useResearchStore();
  const [company, setCompany] = useState(ticker);
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  // Economic vintages are captured directly from published releases; this
  // existing library remains the saved-pin and completed-answer picker.
  type LibrarySnapshot = Exclude<InvestigationSnapshot, { kind: "economic" }>;
  const snapshots: LibrarySnapshot[] = [...pins.map((pin): LibrarySnapshot => ({ kind: "pin", pin })),
    ...answers.map((answer): LibrarySnapshot => ({ kind: "answer", answer }))];
  const companies = [...new Set([ticker, ...pins.map((pin) => pin.ticker), ...answers.map((answer) => answer.ticker)])].sort();
  const search = query.trim().toLocaleLowerCase();
  const matches = snapshots.filter((snapshot) => {
    const owner = snapshot.kind === "pin" ? snapshot.pin.ticker : snapshot.answer.ticker;
    const text = snapshot.kind === "pin" ? snapshot.pin.bundle.citations.map((source) => `${source.header ?? ""} ${source.metric ?? ""} ${source.snippet ?? ""}`).join(" ")
      : `${snapshot.answer.question} ${snapshot.answer.text}`;
    return (!company || company === owner) && (!search || `${owner} ${text}`.toLocaleLowerCase().includes(search));
  });
  const pages = Math.max(1, Math.ceil(matches.length / 10));
  const selectedPage = Math.min(page, pages - 1);
  return <details className="investigation-library"><summary>Add saved evidence or answers</summary>
    <p>Attach a copy of saved research. Each source keeps its original company and evidence. Attachments start as Context; choose your classification below.</p>
    {storageError && <p className="source-note">Saved research has a storage warning: {storageError} Available snapshots may include unsaved work in this tab.</p>}
    <div className="investigation-library-filters"><label>Saved research company<select value={company} onChange={(event) => { setCompany(event.target.value); setPage(0); }}>
      <option value="">All saved companies</option>{companies.map((value) => <option key={value}>{value}</option>)}</select></label>
      <label>Find saved evidence or answers<input type="search" maxLength={300} value={query} onChange={(event) => { setQuery(event.target.value); setPage(0); }} /></label></div>
    {!matches.length && <p>No saved research matches this selection. Save a source or completed answer first.</p>}
    <ul className="investigation-library-list">{matches.slice(selectedPage * 10, selectedPage * 10 + 10).map((snapshot) => {
      const identity = snapshotIdentity(snapshot), attached = attachments.some((entry) => snapshotIdentity(entry.snapshot) === identity);
      const title = attachmentTitle({ id: "preview", stance: "context", note: "", snapshot });
      const owner = snapshot.kind === "pin" ? snapshot.pin.ticker : snapshot.answer.ticker;
      const synthetic = snapshot.kind === "pin" ? snapshot.pin.bundle.is_synthetic : snapshot.answer.isSynthetic;
      return <li key={identity}><div><strong>{owner} · {title}</strong><small>{synthetic ? "Synthetic demo snapshot" : snapshot.kind === "pin" ? "Filing source snapshot" : "Saved answer snapshot"}</small></div>
        <button type="button" disabled={attached || attachments.length >= INVESTIGATION_ATTACHMENT_LIMIT} aria-label={`Attach ${owner} ${title}`}
          onClick={() => onAttach({ id: `attachment-${crypto.randomUUID()}`, stance: "context", note: "", snapshot })}>{attached ? "Attached" : "Attach"}</button></li>;
    })}</ul>
    {pages > 1 && <nav className="investigation-actions" aria-label="Saved research pages"><button type="button" disabled={selectedPage === 0} onClick={() => setPage(selectedPage - 1)}>Previous saved research</button>
      <span>Page {selectedPage + 1} of {pages}</span><button type="button" disabled={selectedPage + 1 >= pages} onClick={() => setPage(selectedPage + 1)}>Next saved research</button></nav>}
    {attachments.length >= INVESTIGATION_ATTACHMENT_LIMIT && <p>This draft has {INVESTIGATION_ATTACHMENT_LIMIT} attachments. Remove an attachment from this draft before adding another.</p>}
  </details>;
}

export function InvestigationEditor({ draft, persistence, onChange, onAttach, onRemove, onSave, onExport }: {
  draft: InvestigationDraft; persistence: InvestigationPersistence;
  onChange: (patch: Partial<InvestigationContent>) => void; onAttach: (attachment: Attachment) => void;
  onRemove: (id: string) => void; onSave: () => void; onExport: () => void;
}) {
  const content = draft.content;
  const fieldId = useId();
  return <section className="investigation-editor" aria-label="Investigation working draft">
    <header><h4>Working draft</h4><div className="investigation-actions"><button type="button" onClick={onSave}>Save update</button><button type="button" onClick={onExport}>Export working draft</button></div></header>
    <p role="status">{INVESTIGATION_SAVE_LABELS[persistence]}</p>
    <p className="investigation-date">Draft recorded <time dateTime={draft.updatedAt}>{draft.updatedAt}</time>. Save update keeps a separate dated record.</p>
    <p>Your conclusion, assumptions, explanations and evidence classifications are personal judgment. They are separate from the attached source snapshots.</p>
    <label>Investigation title<input value={content.title} maxLength={INVESTIGATION_TITLE_LIMIT} aria-describedby={`${fieldId}-title-count`}
      onChange={(event) => onChange({ title: event.target.value })} placeholder="A short name for this investigation" /></label>
    <p className="investigation-guidance" id={`${fieldId}-title-count`}>{content.title.length.toLocaleString("en-US")} of {INVESTIGATION_TITLE_LIMIT.toLocaleString("en-US")} characters</p>
    {INVESTIGATION_FIELDS.map(([field, label, placeholder]) => <div key={field}><label>{label}<textarea value={content[field]} maxLength={INVESTIGATION_TEXT_LIMIT}
      aria-describedby={`${fieldId}-${field}-count`} rows={field === "workingView" ? 5 : 3} onChange={(event) => onChange({ [field]: event.target.value })} placeholder={placeholder} /></label>
      <p className="investigation-guidance" id={`${fieldId}-${field}-count`}>{content[field].length.toLocaleString("en-US")} of {INVESTIGATION_TEXT_LIMIT.toLocaleString("en-US")} characters</p></div>)}
    <p className="investigation-guidance">Review triggers are your notes about when to revisit this question. They do not schedule checks or notifications.</p>
    <h4>Attached research <span className="badge">{content.attachments.length}</span></h4>
    <AttachmentPicker ticker={draft.ticker} attachments={content.attachments} onAttach={onAttach} />
    {!content.attachments.length && <p>No research attached yet. You can keep an unanswered question and add evidence as you investigate.</p>}
    {content.attachments.map((attachment) => {
      const referenced = content.calendarPreparations?.some((preparation) => preparation.questions.some((question) => question.priorAttachmentIds.includes(attachment.id) || question.evidenceAttachmentIds.includes(attachment.id)));
      // A question's linked source must stay readable. Authors can explicitly
      // revise its links/status first; saved versions keep their original copy.
      return <div key={attachment.id}><InvestigationAttachment attachment={attachment}
        onRemove={referenced ? undefined : () => onRemove(attachment.id)} onChange={(patch) => onChange({ attachments: content.attachments.map((entry) => entry.id === attachment.id ? { ...entry, ...patch } : entry) })} />
        {referenced && <p className="source-note">This attachment is used by a preparation question. Revise that question’s source links before removing it from this draft.</p>}</div>;
    })}
    <CalendarPreparationSection content={content} onChange={onChange} />
  </section>;
}

/** A saved-research search hit must remain the exact selected draft. Resuming
 * an editor-owned copy is a separate, explicit action because it may be newer. */
export function InvestigationDraftInspection({ draft, persistence, onContinue, onExport }: {
  draft: InvestigationDraft; persistence: InvestigationPersistence; onContinue: () => void; onExport: () => void;
}) {
  return <section className="investigation-version" aria-label="Inspected investigation draft">
    <header><h4>Working draft · Read-only inspection</h4><div className="investigation-actions"><button type="button" onClick={onContinue}>Continue working draft</button>
      <button type="button" onClick={onExport}>Export inspected draft</button></div></header>
    <p>{INVESTIGATION_SAVE_LABELS[persistence]} · Recorded <time dateTime={draft.updatedAt}>{draft.updatedAt}</time></p>
    <p>This is the exact draft selected from your saved research. Continue working draft may reopen a separate draft with later edits; this inspected draft remains available.</p>
    <p>Your conclusion and classifications are personal judgment, separate from the attached sources.</p>
    {draft.content.title && <h4>{draft.content.title}</h4>}
    <dl className="investigation-record-fields">{INVESTIGATION_FIELDS.map(([field, label]) => <div key={field}><dt>{label}</dt><dd>{draft.content[field] || "Not recorded in this draft."}</dd></div>)}</dl>
    <p className="investigation-guidance">Review triggers record your intentions; no automatic monitoring is implied.</p>
    <h4>Research attached to this draft <span className="badge">{draft.content.attachments.length}</span></h4>
    {!draft.content.attachments.length && <p>No source snapshots were attached to this draft.</p>}
    {draft.content.attachments.map((attachment) => <InvestigationAttachment key={attachment.id} attachment={attachment} />)}
    <CalendarPreparationSection content={draft.content} />
  </section>;
}

export function InvestigationVersionView({ version, persistence, onRevise, onExport }: {
  version: InvestigationVersion; persistence: InvestigationPersistence; onRevise: () => void; onExport: () => void;
}) {
  return <section className="investigation-version" aria-label="Saved investigation update">
    <header><h4>Update {version.generation} · Read-only snapshot</h4><div className="investigation-actions"><button type="button" disabled={persistence !== "saved"} onClick={onRevise}>Start a new draft from this update</button>
      <button type="button" onClick={onExport}>Export this update</button></div></header>
    <p className="investigation-date">Created <time dateTime={version.createdAt}>{version.createdAt}</time> · {persistence === "saved" ? "Saved in this browser" : persistence === "unsaved" ? "Not yet saved in this browser" : "Save status unavailable"}</p>
    <p>Personal judgment and its original attached research. This snapshot stays unchanged when a later update is saved.</p>
    {version.content.title && <h4>{version.content.title}</h4>}
    <dl className="investigation-record-fields">{INVESTIGATION_FIELDS.map(([field, label]) => <div key={field}><dt>{label}</dt><dd>{version.content[field] || "Not recorded in this update."}</dd></div>)}</dl>
    <p className="investigation-guidance">Review triggers record your intentions; no automatic monitoring is implied.</p>
    <h4>Research attached to this update <span className="badge">{version.content.attachments.length}</span></h4>
    {!version.content.attachments.length && <p>No source snapshots were attached to this update.</p>}
    {version.content.attachments.map((attachment) => <InvestigationAttachment key={attachment.id} attachment={attachment} />)}
    <CalendarPreparationSection content={version.content} />
  </section>;
}
