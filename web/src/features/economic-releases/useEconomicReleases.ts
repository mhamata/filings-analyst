import { useWorkspaceQuery } from "../documents/queries";
import type { EconomicReleasesOut, ReleaseFamily } from "./models";

export const useEconomicReleases = (family: ReleaseFamily) => useWorkspaceQuery<EconomicReleasesOut>(`/api/calendar/economic/releases?${new URLSearchParams({ family })}`);
