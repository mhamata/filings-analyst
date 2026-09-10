import { create } from "zustand";
import { openCompanyResearch } from "./pinNavigation";

export interface InvestigationSelection {
  investigationId: string;
  draftId?: string;
  versionId?: string;
  inspectDraft?: boolean;
}

// Selection stays in this workspace session. Private research text and search
// terms never enter a URL or the public filing search request.
export const useInvestigationNavigation = create<{
  selection: InvestigationSelection | null;
  select: (selection: InvestigationSelection | null) => void;
}>((set) => ({ selection: null, select: (selection) => set({ selection }) }));

export function openInvestigation(ticker: string, selection: InvestigationSelection): void {
  useInvestigationNavigation.getState().select(selection);
  openCompanyResearch(ticker);
}
