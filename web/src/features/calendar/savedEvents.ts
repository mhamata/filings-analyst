import { create } from "zustand";
import { persist } from "zustand/middleware";

interface SavedEvents {
  ids: string[];
  toggle: (id: string) => void;
}

// Saving is deliberately a browser bookmark. Notification delivery requires
// the accounts/scheduler stage; a saved event must not claim to send alerts.
export const useSavedEvents = create<SavedEvents>()(persist((set) => ({
  ids: [],
  toggle: (id) => set((state) => ({
    ids: state.ids.includes(id) ? state.ids.filter((value) => value !== id) : [...state.ids, id],
  })),
}), { name: "fa-calendar-saved-v1", partialize: (state) => ({ ids: state.ids }) }));
