import { create } from "zustand";

// Company choices survive visiting another workspace in this tab. Source
// values remain owned by the query cache and are never copied into this store.
export const useGridSelection = create<{ selected: string[] | null }>()(() => ({ selected: null }));
