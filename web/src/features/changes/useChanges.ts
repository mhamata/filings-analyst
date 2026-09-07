import { useWorkspaceQuery } from "../documents/queries";
import type { ChangesOut } from "./models";

export function useChanges(ticker: string) {
  return useWorkspaceQuery<ChangesOut>(`/api/companies/${encodeURIComponent(ticker)}/changes`);
}
