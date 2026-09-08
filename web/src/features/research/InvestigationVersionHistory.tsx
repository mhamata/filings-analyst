import type { InvestigationPersistence, InvestigationView } from "./investigationModels";

export function InvestigationVersionHistory({ investigation, persistence, selectedDraftId, selectedVersionId, onDraft, onVersion }: {
  investigation: InvestigationView; persistence: Record<string, InvestigationPersistence>; selectedDraftId?: string; selectedVersionId?: string;
  onDraft: (id: string) => void; onVersion: (id: string) => void;
}) {
  return <nav className="investigation-history" aria-label="Investigation drafts and saved updates">
    <h4>Drafts and saved updates</h4>
    {investigation.drafts.length > 0 && <ul>{investigation.drafts.map((draft, index) => <li key={draft.id}>
      <button type="button" aria-pressed={draft.id === selectedDraftId} onClick={() => onDraft(draft.id)}>
        Working draft{investigation.drafts.length > 1 ? ` ${index + 1}` : ""}<small>Recorded {draft.updatedAt}</small></button>
    </li>)}</ul>}
    {!investigation.versions.length && <p>No saved updates yet. Save an update when you want to retain this view.</p>}
    <ul>{investigation.versions.map((version, index) => <li key={version.id}><button type="button" aria-label={`Open update ${version.generation}, history entry ${index + 1}`} aria-pressed={version.id === selectedVersionId} onClick={() => onVersion(version.id)}>
      Update {version.generation}<small>{version.createdAt}</small>{persistence[version.id] !== "saved"
        ? <small>{persistence[version.id] === "unsaved" ? "Unsaved snapshot" : "Save status unavailable"}</small>
        : investigation.headVersionIds.includes(version.id) && <small>{investigation.hasConcurrentUpdates ? "Separate current update" : "Current saved update"}</small>}
    </button></li>)}</ul>
    {investigation.hasIncompleteHistory && <p className="source-note">Some earlier history is missing or inconsistent. Available snapshots remain readable; this view cannot establish a complete update history.</p>}
  </nav>;
}
