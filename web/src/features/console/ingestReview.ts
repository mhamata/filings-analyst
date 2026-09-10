// Only the public ticker and whether the review is open live here. No key,
// paid-operation authority or progress is persisted to browser storage.
import { create } from "zustand";

export const useIngestReview = create<{
  ticker: string | null;
  open: (ticker: string) => void;
  close: () => void;
}>((set) => ({
  ticker: null,
  open: (rawTicker) => {
    const ticker = rawTicker.trim().toUpperCase();
    if (/^[A-Z0-9][A-Z0-9.-]{0,19}$/.test(ticker)) set({ ticker });
  },
  close: () => set({ ticker: null }),
}));
