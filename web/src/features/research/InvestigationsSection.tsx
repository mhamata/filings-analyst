import { useEffect, useRef, useState } from "react";
import { InvestigationAttachment } from "./InvestigationAttachment";
import { InvestigationDraftInspection, InvestigationEditor, InvestigationVersionView, INVESTIGATION_FIELDS } from "./InvestigationEditor";
import { InvestigationVersionHistory } from "./InvestigationVersionHistory";
import { downloadInvestigation } from "./investigationExport";
import { investigationSourceLabel, investigationViews, type InvestigationDraft, type InvestigationView, type InvestigationVersion } from "./investigationModels";
import { useInvestigationNavigation } from "./investigationNavigation";
import { useInvestigationStore } from "./investigationStore";
import { CalendarPreparationSection } from "./CalendarPreparationSection";
import { AccountCopyStatus } from "./AccountCopyStatus";
import { investigationRecordInput, mirrorInvestigationVersion } from "./accountSync";
import { MEMO_EXPORTS } from "../account/ExportButtons";
import "./investigations.css";

const sameIds = (left: string[], right: string[]) => [...left].sort().join("\n") === [...right].sort().join("\n");

function sourceLabel(view: InvestigationView): string {
  const records = [...view.drafts, ...view.versions];
  // A mixed investigation can contain economic and filing sources without
  // any synthetic material. Label the actual attachment kinds explicitly.
  return investigationSourceLabel({ ...records[0].content, attachments: records.flatMap((record) => record.content.attachments),
    calendarPreparations: records.flatMap((record) => record.content.calendarPreparations ?? []) });
}

function investigationTitle(view: InvestigationView): string {
  const content = (view.drafts[0] ?? view.versions[0])?.content;
  return content?.title || content?.question || "Untitled investigation";
}

/** Reviewing every current head only changes the draft's ancestry. The author
 * must decide what the combined conclusion and attachments should contain. */
function ReviewCurrentUpdates({ draft, heads, onCombine }: {
  draft: InvestigationDraft; heads: InvestigationVersion[]; onCombine: (ids: string[]) => boolean;
}) {
  const [reviewed, setReviewed] = useState<string[]>([]);
  return <aside className="investigation-conflict" aria-label="Review separate saved updates">
    <h4>Review the current saved updates</h4>
    <p>This draft began from different saved updates. Your text and the other updates are preserved. Review every current update, then edit this draft to reflect your decision.</p>
    {heads.map((version, index) => <div key={version.id}>
      <details><summary>Read current update {index + 1} · Update {version.generation} · {version.createdAt}</summary>
        <h5>{version.content.title || "Untitled investigation"}</h5>
        <dl className="investigation-record-fields">{INVESTIGATION_FIELDS.map(([field, label]) => <div key={field}><dt>{label}</dt><dd>{version.content[field] || "Not recorded in this update."}</dd></div>)}</dl>
        {version.content.attachments.map((attachment) => <InvestigationAttachment key={attachment.id} attachment={attachment} />)}
        <CalendarPreparationSection content={version.content} />
      </details>
      <label><input type="checkbox" checked={reviewed.includes(version.id)} onChange={(event) => setReviewed(event.target.checked
        ? [...reviewed, version.id] : reviewed.filter((id) => id !== version.id))} />I reviewed current update {index + 1}</label>
    </div>)}
    <p>Combine keeps this draft’s conclusion and attachments exactly as written. It records that your next saved update follows all the reviewed updates; it does not merge their text.</p>
    <button type="button" disabled={!heads.length || !sameIds(reviewed, heads.map((version) => version.id))}
      onClick={() => onCombine(reviewed)}>Use this draft after reviewing all updates</button>
    <small>Working draft: {draft.content.title || draft.content.question || "Untitled investigation"}</small>
  </aside>;
}

export function InvestigationsSection({ ticker }: { ticker: string }) {
  const state = useInvestigationStore();
  const { selection, select } = useInvestigationNavigation();
  const [readyDraftId, setReadyDraftId] = useState<string | null>(null);
  const resumedSelection = useRef<{ requestedId: string; resumedId: string } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const views = investigationViews(state.drafts, state.versions).filter((view) => view.ticker === ticker);
  const investigation = views.find((view) => view.id === selection?.investigationId);
  const draft = investigation?.drafts.find((entry) => entry.id === selection?.draftId);
  const version = investigation?.versions.find((entry) => entry.id === selection?.versionId);
  const inspectDraft = Boolean(selection?.inspectDraft);

  useEffect(() => { setNotice(null); }, [ticker, selection?.investigationId]);

  // Editing a restored draft first resumes this editor's copy. Search opens
  // the original draft for inspection without substituting that separate copy.
  useEffect(() => {
    if (!draft || inspectDraft) return;
    const prior = resumedSelection.current;
    const priorId = prior && (prior.requestedId === draft.id || prior.resumedId === draft.id) ? prior.resumedId : null;
    const id = priorId && useInvestigationStore.getState().drafts[priorId] ? priorId : state.resumeDraft(draft.id);
    if (id) resumedSelection.current = { requestedId: draft.id, resumedId: id };
    setReadyDraftId(id);
    if (id && id !== draft.id) select({ investigationId: draft.investigationId, draftId: id });
    if (!id) setNotice("This working draft could not be reopened. Its retained content remains available for export.");
  }, [draft?.id, inspectDraft, state.resumeDraft, select]); // Draft text changes do not resume or clone it again.

  function selectDraft(id: string) {
    const resumed = state.resumeDraft(id);
    if (!resumed) { setNotice("This working draft could not be reopened. Review the storage message below."); return; }
    const record = useInvestigationStore.getState().drafts[resumed];
    if (!record || record.ticker !== ticker) return;
    resumedSelection.current = { requestedId: resumed, resumedId: resumed };
    setReadyDraftId(resumed); setNotice(null); select({ investigationId: record.investigationId, draftId: resumed });
    return record;
  }
  function selectVersion(id: string) {
    const record = state.versions[id];
    if (!record || record.ticker !== ticker) return;
    setNotice(null); select({ investigationId: record.investigationId, versionId: id });
  }
  function createInvestigation() {
    const id = state.createInvestigation(ticker);
    if (id) selectDraft(id);
    else setNotice("The investigation could not be created. Review the storage message below.");
  }
  function chooseInvestigation(view: InvestigationView) {
    if (view.drafts.length) selectDraft(view.drafts[0].id);
    else if (view.headVersionIds.length === 1) selectVersion(view.headVersionIds[0]);
    else { setNotice(null); select({ investigationId: view.id }); }
  }
  function saveUpdate() {
    if (!draft) return;
    const result = state.saveUpdate(draft.id);
    if (result.status === "saved" && result.versionId) {
      select({ investigationId: draft.investigationId, versionId: result.versionId });
      setNotice("Update saved in this browser. Your working draft remains available in the history.");
      // D7.6: mirror only after the local save and readback succeeded. The
      // account copy never blocks or alters the local result shown above.
      void mirrorInvestigationVersion(result.versionId);
    } else setNotice(result.message || "The update has not been confirmed as saved. Your working draft remains available.");
  }
  function exportRecord(record: InvestigationDraft | InvestigationVersion) {
    try { downloadInvestigation(record, state.persistence[record.id] ?? "unconfirmed"); }
    catch { setNotice("The export could not be downloaded. Your research remains available here; retry the export."); }
  }
  const confirmedVersions = Object.fromEntries(Object.entries(state.versions).filter(([id]) => state.persistence[id] === "saved"));
  const confirmedView = investigationViews({}, confirmedVersions).find((view) => view.id === investigation?.id);
  const heads = (confirmedView?.headVersionIds ?? []).map((id) => state.versions[id]);
  const requiresReview = Boolean(draft && !sameIds(draft.baseVersionIds, heads.map((entry) => entry.id)));
  const draftReady = draft && !inspectDraft && readyDraftId === draft.id;

  return <section className="investigations-section" aria-label={`Personal investigations for ${ticker}`}>
    <header><div><h3>Personal investigations</h3><p>Keep a question, your evolving view and its evidence together.</p></div>
      <button type="button" onClick={createInvestigation}>New investigation</button></header>
    <p className="source-note">Private work stored in this browser. Drafts save as you write; Save update preserves a dated version. This does not provide shared review or automatic monitoring.</p>
    {!views.length && <p>No investigations for {ticker} yet. Start with a question; evidence and conclusions can follow.</p>}
    <ul className="investigation-list">{views.map((view) => <li key={view.id}><button type="button" aria-current={investigation?.id === view.id ? "true" : undefined} onClick={() => chooseInvestigation(view)}>
      <strong>{investigationTitle(view)}</strong><span>{view.drafts.length} working {view.drafts.length === 1 ? "draft" : "drafts"} · {view.versions.length} update {view.versions.length === 1 ? "snapshot" : "snapshots"}</span>
      <small>{sourceLabel(view)}{view.hasConcurrentUpdates ? " · Separate updates need review" : ""}{view.hasIncompleteHistory ? " · History incomplete" : ""}</small>
    </button></li>)}</ul>
    {state.issues.length > 0 && <aside className="source-note" aria-label="Investigation storage messages">{state.issues.map((issue) => <p key={issue}>{issue}</p>)}
      <button type="button" onClick={() => { state.retryPersistence(); setNotice("Storage checked again. Each draft and update shows its current save status."); }}>Retry saving investigations</button></aside>}
    {notice && <p role="status">{notice}</p>}
    {investigation && <>
      <InvestigationVersionHistory investigation={investigation} persistence={state.persistence} selectedDraftId={draft?.id} selectedVersionId={version?.id} onDraft={selectDraft} onVersion={selectVersion} />
      {draftReady && <>
        {requiresReview && !investigation.hasIncompleteHistory && <ReviewCurrentUpdates key={`${draft.id}:${heads.map((entry) => entry.id).sort().join(",")}`} draft={draft} heads={heads}
          onCombine={(ids) => { const combined = state.combineDraft(draft.id, ids); setNotice(combined
            ? "This draft now follows the reviewed updates. Review its text, then Save update to preserve your decision."
            : "The updates could not be combined. Review the latest saved updates and storage messages."); return combined; }} />}
        <InvestigationEditor draft={draft} persistence={state.persistence[draft.id] ?? "unconfirmed"}
          onChange={(patch) => { if (!state.updateDraft(draft.id, patch)) setNotice("That edit could not be accepted. Review the storage or field-limit message."); }}
          onAttach={(attachment) => { if (!state.attachSnapshot(draft.id, attachment)) setNotice("The complete source snapshot could not be attached. Review the message above."); }}
          onRemove={(id) => { if (!state.removeAttachment(draft.id, id)) setNotice("The attachment could not be removed from this draft."); }} onSave={saveUpdate} onExport={() => exportRecord(draft)} />
      </>}
      {draft && inspectDraft && <InvestigationDraftInspection draft={draft} persistence={state.persistence[draft.id] ?? "unconfirmed"} onExport={() => exportRecord(draft)}
        onContinue={() => {
          const continued = selectDraft(draft.id);
          if (!continued) return;
          const laterEdits = continued.id !== draft.id && JSON.stringify(continued.content) !== JSON.stringify(draft.content);
          setNotice(laterEdits ? "Continued your existing working draft, which includes later edits. The inspected draft remains available in the history."
            : continued.id !== draft.id ? "Continued a separate working draft in this editor. The inspected draft remains available in the history."
              : "You are now editing the inspected working draft. Save update when you want to preserve a dated version.");
        }} />}
      {draft && !inspectDraft && !draftReady && <p>Reopening this working draft…</p>}
      {version && <InvestigationVersionView version={version} persistence={state.persistence[version.id] ?? "unconfirmed"} onExport={() => exportRecord(version)}
        onRevise={() => { const id = state.reviseVersion(version.id); if (id) selectDraft(id); else setNotice("A new draft could not be created from this update. Review its save status and the storage messages."); }} />}
      {version && state.persistence[version.id] === "saved" && <AccountCopyStatus key={version.id} recordId={version.id}
        build={() => investigationRecordInput(version.id)} exports={MEMO_EXPORTS} exportLabel="Exports from the account copy of this update" />}
      {!draft && !version && <p>Choose a working draft or a saved update above to inspect it.</p>}
    </>}
  </section>;
}
