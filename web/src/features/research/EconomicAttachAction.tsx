import { useState } from "react";
import { useAppStore } from "../../state/store";
import type { EconomicRelease, EconomicReleasesOut } from "../economic-releases/models";
import { releasePublication } from "../economic-releases/models";
import { snapshotEconomicRelease } from "./economicSnapshot";
import { economicSourceSaveContext, investigationDestinationSignature, useEconomicSourceSave } from "./useEconomicSourceSave";
import { emptyInvestigationContent, investigationSchemaVersion, normalizeInvestigationDraft, investigationViews, INVESTIGATION_TITLE_LIMIT, INVESTIGATION_TEXT_LIMIT, type InvestigationAttachment, type InvestigationDraft } from "./investigationModels";
import { openInvestigation } from "./investigationNavigation";
import { useInvestigationStore } from "./investigationStore";
import "./investigations.css";

/** The user chooses an investigation and a particular draft/update. No sort
 * order or current-head heuristic is allowed to choose where research goes. */
export function EconomicAttachAction({ release, data }: { release: EconomicRelease; data: EconomicReleasesOut }) {
  const state = useInvestigationStore();
  const { ticker, watchlist } = useAppStore();
  const [company, setCompany] = useState(ticker);
  const [investigationId, setInvestigationId] = useState("");
  const [target, setTarget] = useState("");
  const [title, setTitle] = useState("");
  const [question, setQuestion] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [attachedDraft, setAttachedDraft] = useState<InvestigationDraft | null>(null);
  const views = investigationViews(state.drafts, state.versions);
  const companies = [...new Set([ticker, ...watchlist, ...views.map((view) => view.ticker)])].sort();
  const companyViews = views.filter((view) => view.ticker === company);
  const investigation = companyViews.find((view) => view.id === investigationId);
  const newInvestigation = investigationId === "new";
  const targetRecord = target.startsWith("draft:") ? state.drafts[target.slice(6)] : target.startsWith("version:") ? state.versions[target.slice(8)] : null;
  const targetValid = targetRecord?.ticker === company && targetRecord.investigationId === investigationId;
  const canAttach = company && (newInvestigation ? title.trim().length > 0 : targetValid);

  const destinationSignature = investigationDestinationSignature(state, investigationId);
  const sourceSave = useEconomicSourceSave(economicSourceSaveContext([release, data, company, investigationId, target, title, question, destinationSignature]), () => {
    useInvestigationStore.getState().hydrate();
    return destinationSignature === investigationDestinationSignature(useInvestigationStore.getState(), investigationId);
  }, setNotice, economicSourceSaveContext([release, data, company, investigationId, target, title, question]));
  const hasOriginals = Boolean(release.original_sources?.captures.length);

  function openDraft(draft: InvestigationDraft) {
    try { openInvestigation(draft.ticker, { investigationId: draft.investigationId, draftId: draft.id }); }
    catch { setNotice("The release is attached, but its investigation could not open. Use Open attached investigation to retry."); }
  }
  function attach(keepWithoutOriginals = false) {
    if (!canAttach || sourceSave.pending || attachedDraft) return;
    const economic = snapshotEconomicRelease(release, data);
    if (!economic) { setNotice("This complete release snapshot could not be preserved. Its source or response details are incomplete or inconsistent."); return; }
    state.hydrate();
    // Revalidate the exact selected target at click time; a changed library
    // cannot redirect this release into another investigation or company.
    const current = useInvestigationStore.getState();
    const selected = target.startsWith("draft:") ? current.drafts[target.slice(6)] : target.startsWith("version:") ? current.versions[target.slice(8)] : null;
    if (!newInvestigation && (!selected || selected.investigationId !== investigationId || selected.ticker !== company)) {
      setNotice("The selected target is no longer available. Choose its exact draft or update again."); return;
    }
    if (!newInvestigation && selected && targetRecord && JSON.stringify(selected) !== JSON.stringify(targetRecord)) {
      setNotice("The selected draft changed since it was displayed. Review its updated question and content, then attach again if this is the destination you intend. No release was attached yet.");
      return;
    }
    if (destinationSignature !== investigationDestinationSignature(current, investigationId)) {
      setNotice("The selected investigation's history or saved status changed since it was displayed. Review the current destination, then use the action again. No release was attached."); return;
    }
    // Validate the whole prospective record before requesting any files or
    // creating a working draft. A limit failure leaves the entered text here.
    const prospectiveAttachment: InvestigationAttachment = { id: `attachment-${crypto.randomUUID()}`, stance: "context", note: "", snapshot: { kind: "economic", economic } };
    const initial = newInvestigation ? { ...emptyInvestigationContent(), title: title.trim(), question } : selected!.content;
    const content = { ...initial, attachments: [...initial.attachments, prospectiveAttachment] };
    const candidate: InvestigationDraft = { schemaVersion: investigationSchemaVersion(content),
      id: selected && "baseVersionIds" in selected ? selected.id : `draft-${crypto.randomUUID()}`,
      investigationId: selected?.investigationId ?? `investigation-${crypto.randomUUID()}`, ticker: company, updatedAt: new Date().toISOString(),
      baseVersionIds: selected ? "baseVersionIds" in selected ? selected.baseVersionIds : [selected.id] : [], content };
    if (!normalizeInvestigationDraft(candidate)) {
      setNotice("The complete snapshot exceeds this investigation's limits or has incomplete linked research. Your title and question remain here; no investigation was created or changed."); return;
    }
    if (hasOriginals) {
      const existingEditor = selected && current.sourceSaveTarget(selected.id).reviewDraft;
      if (existingEditor) {
        setTarget(`draft:${existingEditor.id}`);
        setNotice("This editor already has a working draft with later edits. That draft is now selected; review its question, then attach if it is the target you intend. No release was attached yet."); return;
      }
      sourceSave.runIntent({ kind: "economic_attachment", source: economic, target: selected ?? null, content,
        ticker: company, investigationId: candidate.investigationId, baselineSignature: current.sourceSaveSignature(candidate.investigationId) }, keepWithoutOriginals, (result) => {
        if (!result.draft) return;
        setAttachedDraft(result.draft); setNotice(result.message); openDraft(result.draft);
      });
      return;
    }
    sourceSave.run(economic, keepWithoutOriginals, (frozen, sourceStatus) => {
      if (!frozen) return;
      const current = useInvestigationStore.getState();
      const selected = target.startsWith("draft:") ? current.drafts[target.slice(6)] : target.startsWith("version:") ? current.versions[target.slice(8)] : null;
      const attachment: InvestigationAttachment = { id: `attachment-${crypto.randomUUID()}`, stance: "context", note: "", snapshot: { kind: "economic", economic: frozen } };
      // New investigations validate and persist the complete initial content in
      // one operation. A size rejection must never leave an empty orphan draft.
      const id = newInvestigation ? current.createInvestigation(company, { title: title.trim(), question, attachments: [attachment] })
        : target.startsWith("draft:") ? current.resumeDraft(target.slice(6)) : current.reviseVersion(target.slice(8));
      if (!id) { setNotice(newInvestigation
        ? "The new investigation could not be created with this complete snapshot. Your title and question remain here; no investigation was created. Review its field or attachment limits."
        : "The selected investigation could not be opened for this attachment. Review its saved status and try again."); return; }
      const draft = useInvestigationStore.getState().drafts[id];
      if (!draft || draft.ticker !== company || !newInvestigation && draft.investigationId !== investigationId) {
        setNotice("The selected draft could not be confirmed. No release was attached."); return;
      }
      const retainedEdits = selected && id !== selected.id && JSON.stringify(selected.content) !== JSON.stringify(draft.content);
      if (retainedEdits) {
        setTarget(`draft:${id}`);
        setNotice("This editor already has a working draft with later edits. That draft is now selected; review its question, then attach if it is the target you intend. No release was attached yet.");
        return;
      }
      const accepted = newInvestigation || current.attachSnapshot(id, attachment);
      if (!accepted) { setNotice("The complete release could not be attached. Your draft remains available; review its field, attachment or storage limits."); return; }
      const attached = useInvestigationStore.getState().drafts[id];
      setAttachedDraft(attached);
      const saved = useInvestigationStore.getState().persistence[id] === "saved";
      setNotice(`${saved ? "Economic snapshot attached and saved in this browser." : "Economic snapshot attached in this tab; its save is not confirmed."} ${sourceStatus} Save update in the investigation to preserve a dated view.`);
      openDraft(attached);
    });
  }

  return <details className="economic-attach-action"><summary>Attach this release to an investigation</summary>
    <p><strong>{release.title}</strong> · {releasePublication(release).text}</p>
    {data.is_synthetic && <p className="source-note">Synthetic economic release. The attached snapshot will keep this demo label.</p>}
    <p>The complete displayed vintage and its source status will be copied as Context. Choose the company question it belongs with; the economic publisher stays separate.</p>
    <fieldset disabled={sourceSave.pending} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
    <label>Investigation company<select value={company} onChange={(event) => { setCompany(event.target.value); setInvestigationId(""); setTarget(""); setAttachedDraft(null); setNotice(null); }}>
      {companies.map((symbol) => <option key={symbol}>{symbol}</option>)}</select></label>
    <label>Target investigation<select value={investigationId} onChange={(event) => { setInvestigationId(event.target.value); setTarget(""); setAttachedDraft(null); setNotice(null); }}>
      <option value="">Choose an investigation</option><option value="new">New named investigation</option>
      {companyViews.map((view, index) => <option key={view.id} value={view.id}>{index + 1}. {(view.drafts[0] ?? view.versions[0])?.content.title || (view.drafts[0] ?? view.versions[0])?.content.question || "Untitled investigation"}</option>)}
    </select></label>
    {newInvestigation ? <>
      <label>New investigation title<input value={title} maxLength={INVESTIGATION_TITLE_LIMIT} onChange={(event) => setTitle(event.target.value)} /></label>
      <p className="investigation-guidance">{title.length} of {INVESTIGATION_TITLE_LIMIT} characters</p>
      <label>New research question<textarea value={question} maxLength={INVESTIGATION_TEXT_LIMIT} rows={3} onChange={(event) => setQuestion(event.target.value)} /></label>
      <p className="investigation-guidance">{question.length.toLocaleString("en-US")} of {INVESTIGATION_TEXT_LIMIT.toLocaleString("en-US")} characters</p>
    </> : investigation && <label>Target working draft<select value={target} onChange={(event) => { setTarget(event.target.value); setAttachedDraft(null); setNotice(null); }}>
      <option value="">Choose the exact draft or saved update</option>
      {investigation.drafts.map((draft, index) => <option key={draft.id} value={`draft:${draft.id}`}>Working draft {index + 1} · {draft.content.title || "Untitled"} · {draft.updatedAt}</option>)}
      {investigation.versions.map((version, index) => <option key={version.id} value={`version:${version.id}`} disabled={state.persistence[version.id] !== "saved"}>New draft from update {version.generation} · history entry {index + 1} · {version.createdAt}</option>)}
    </select></label>}
    {targetValid && targetRecord && <p className="economic-attach-question"><strong>Selected question:</strong> {targetRecord.content.question || "No question recorded in this target."}</p>}
    {hasOriginals && <p>The exact save attempt is retained before copying original files. The selected record is a starting point; a separate complete draft opens, with earlier work retained. Interrupted source saves are available in the research library.</p>}
    <button type="button" disabled={!canAttach || Boolean(attachedDraft)} onClick={() => attach()}>{sourceSave.failed ? "Retry saving originals" : hasOriginals ? "Attach research and save originals" : "Attach economic snapshot and open draft"}</button>
    {sourceSave.failed && <button type="button" onClick={() => attach(true)}>Keep readings without originals</button>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
    {attachedDraft && <button type="button" onClick={() => openDraft(attachedDraft)}>Open attached investigation</button>}
  </details>;
}
