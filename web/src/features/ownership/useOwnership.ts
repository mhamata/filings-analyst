import { useWorkspaceQuery } from "../documents/queries";
import type { OwnershipOut } from "./models";

export const useOwnership = (ticker: string) => useWorkspaceQuery<OwnershipOut>(`/api/companies/${encodeURIComponent(ticker)}/ownership`);
