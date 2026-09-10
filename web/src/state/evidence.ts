// Financial tables and saved sources open evidence without creating an answer
// or spending a question. The bundle preserves each source's original identity.
import { create } from "zustand";
import type { Citation } from "../api/answers";

export interface EvidenceBundle {
  id: string;
  title: string;
  ticker: string;
  is_synthetic: boolean;
  citations: Citation[];
}

export const useEvidenceStore = create<{ bundle: EvidenceBundle | null; setBundle: (bundle: EvidenceBundle | null) => void }>()((set) => ({
  bundle: null,
  setBundle: (bundle) => set({ bundle }),
}));
