import { create } from "zustand";
import { useAppStore } from "../../state/store";
import { useChatStore } from "../../state/chat";

export const companySections = ["overview", "metrics", "ownership", "disclosures", "activity"] as const;
export type CompanySection = typeof companySections[number];
export const useCompanyView = create<{ section: CompanySection; setSection: (section: CompanySection) => void }>((set) => ({
  section: "overview", setSection: (section) => set({ section }),
}));

/** A research shortcut preserves its destination when the company pane reopens. */
export function openCompanySection(section: CompanySection, ticker = useAppStore.getState().ticker): void {
  useAppStore.getState().setTicker(ticker);
  useCompanyView.getState().setSection(section);
  useAppStore.getState().setEvidenceOpen(true);
  useChatStore.getState().setEtab("company");
  useChatStore.getState().setMobile("evid");
}
