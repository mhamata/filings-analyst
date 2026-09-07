import type { EvidenceBundle } from "../../state/evidence";
import { useAppStore } from "../../state/store";
import { useChatStore } from "../../state/chat";
import { openStandaloneEvidence } from "../evidence/open";
import { savedAnswerEvidence } from "./answerSnapshot";
import { normalizeCitation } from "./citations";
import { useResearchStore, type ResearchPin } from "./store";

/** Pins use the same complete, unambiguous graph guard as saved answers.
 * The original snapshot is opened unchanged; this check never repairs it. */
export function savedPinEvidence(pin: ResearchPin): EvidenceBundle | null {
  if (pin.bundle.id !== pin.id || pin.bundle.ticker !== pin.ticker) return null;
  const root = normalizeCitation(pin.bundle.citations.find((citation) => String(citation.n) === pin.rootId));
  if (root?.ticker !== pin.ticker) return null;
  const hasContent = Boolean(root.snippet || root.evidence_span?.text || root.formula) || root.value != null;
  if (!hasContent) return null;
  const verified = savedAnswerEvidence({ id: pin.id, ticker: pin.ticker, isSynthetic: pin.bundle.is_synthetic,
    references: pin.bundle.citations.map((citation) => ({ citation })) }, pin.rootId);
  return verified ? pin.bundle : null;
}

export function openCompanyResearch(ticker: string): void {
  useAppStore.getState().setTicker(ticker);
  useAppStore.getState().setEvidenceOpen(true);
  useChatStore.getState().setEtab("research");
  useChatStore.getState().setMobile("evid");
}

/** Re-read at click time: a stale rendered row must not resurrect a record
 * removed in another tab. Hydration retains existing pending-edit protection. */
export function openIndexedPin(id: string, destination: "evidence" | "notes"): string | null {
  useResearchStore.getState().hydrate();
  const pin = useResearchStore.getState().pins.find((candidate) => candidate.id === id);
  if (!pin) return "This pin is no longer available. It may have been removed or its saved record may be unreadable.";
  try {
    if (destination === "notes") { openCompanyResearch(pin.ticker); return null; }
    const bundle = savedPinEvidence(pin);
    if (!bundle) return "This snapshot has missing or conflicting source details. Open its company notes to inspect or export the retained record.";
    openStandaloneEvidence(bundle, pin.rootId);
    return null;
  } catch {
    // Shared workspace preferences may also hit a browser storage limit.
    // Never consume or discard the pin because its destination could not open.
    return "The source view could not be opened. Your pin remains available here; retry after browser storage is available.";
  }
}
