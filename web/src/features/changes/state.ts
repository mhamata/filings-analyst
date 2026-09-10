import { create } from "zustand";

// Reading a source or asking a summary must not reset the comparison filters.
export const useChangesView = create<{ showUnchanged: boolean; text: string }>()(() => ({
  showUnchanged: false, text: "",
}));
