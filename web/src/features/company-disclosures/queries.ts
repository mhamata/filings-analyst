import { useWorkspaceQuery } from "../documents/queries";
import type { CompanyDisclosuresOut } from "./models";

export const useCompanyDisclosures = (ticker: string) =>
  useWorkspaceQuery<CompanyDisclosuresOut>(`/api/companies/${encodeURIComponent(ticker)}/disclosures`);
