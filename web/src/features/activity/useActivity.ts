import { useRuntime } from "../../api/queries";
import { useWorkspaceQuery } from "../documents/queries";
import type { ActivityKind, ActivityOut } from "./models";

export function useActivity(ticker: string, kind: ActivityKind) {
  const runtime = useRuntime();
  const query = useWorkspaceQuery<ActivityOut>(`/api/companies/${encodeURIComponent(ticker)}/activity/${kind}`);
  const mismatch = query.data && (query.data.ticker !== ticker || query.data.kind !== kind);
  return { ...query, isError: query.isError || Boolean(mismatch), runtimeSynthetic: runtime.data?.is_synthetic,
    error: mismatch ? new Error("Activity source does not match the selected company or feed.") : query.error };
}
