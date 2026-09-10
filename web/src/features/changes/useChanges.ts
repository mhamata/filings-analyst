import { useWorkspaceQuery } from "../documents/queries";
import type { ChangesOut } from "./models";

export function useChanges(ticker: string, accession?: string) {
  const parameters = accession ? `?accession=${encodeURIComponent(accession)}` : "";
  return useWorkspaceQuery<ChangesOut>(`/api/companies/${encodeURIComponent(ticker)}/changes${parameters}`);
}
