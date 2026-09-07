import { useChatStore } from "../../state/chat";
import { useEvidenceStore, type EvidenceBundle } from "../../state/evidence";

export function openStandaloneEvidence(bundle: EvidenceBundle, citationId: string): void {
  if (!bundle.citations.some((citation) => String(citation.n) === citationId)) return;
  useEvidenceStore.getState().setBundle(bundle);
  useChatStore.getState().openEvidence(bundle.id, citationId);
}
