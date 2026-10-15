import { create } from "zustand";

import { DEFAULT_CHANGE_SCOPE, type ChangeScopeId } from "./models";

// Reading a source or asking a summary must not reset the comparison filters
// or the chosen comparison scope.
export const useChangesView = create<{ showUnchanged: boolean; text: string; scope: ChangeScopeId }>()(() => ({
  showUnchanged: false, text: "", scope: DEFAULT_CHANGE_SCOPE,
}));
