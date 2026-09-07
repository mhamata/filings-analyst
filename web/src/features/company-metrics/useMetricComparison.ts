import { useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient, type QueryClient, type QueryKey } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useRuntime } from "../../api/queries";
import { batchObservations, mergeMetricPeers, peerBatches, unassessedPeer, validateMetricBatch, watchedPeers, type PeerObservations } from "./comparison";
import type { CompanyMetricsOut } from "./models";
import { companyMetricPath } from "./queries";

interface Run {
  scope: string;
  baseline: CompanyMetricsOut | null;
  observations: PeerObservations;
  running: boolean;
  error: Error | null;
}
const fresh = (scope: string): Run => ({ scope, baseline: null, observations: {}, running: false, error: null });

const requestOwners = new WeakMap<QueryClient, Map<string, { count: number }>>();
/** Cancel the query promise as well as its transport when the last reader leaves.
 * A separate cache namespace keeps these imperative lifetimes from cancelling
 * ordinary workspace observers. Concurrent comparison views share a lease. */
function ownRequest(client: QueryClient, queryKey: QueryKey): () => void {
  let requests = requestOwners.get(client);
  if (!requests) { requests = new Map(); requestOwners.set(client, requests); }
  const key = JSON.stringify(queryKey), owner = requests.get(key) ?? { count: 0 };
  requests.set(key, owner); owner.count += 1;
  let released = false;
  return () => {
    if (released) return;
    released = true; owner.count -= 1;
    if (owner.count) return;
    requests.delete(key);
    if (client.getQueryState(queryKey)?.fetchStatus === "fetching") void client.cancelQueries({ queryKey, exact: true });
  };
}

/** One request at a time, with first-snapshot figures and explicit incomplete peers. */
export function useMetricComparison(ticker: string, mode: "quarterly" | "ttm", watchlist: string[], enabled: boolean) {
  const runtime = useRuntime();
  const queryClient = useQueryClient();
  const peersKey = JSON.stringify(watchedPeers(ticker, watchlist));
  const peers = useMemo<string[]>(() => JSON.parse(peersKey), [peersKey]);
  const runtimeKey = JSON.stringify([runtime.data?.mode, runtime.data?.is_synthetic, runtime.data?.availability]);
  const scope = JSON.stringify([ticker, mode, peers, runtimeKey]);
  const [stored, setStored] = useState<Run>(() => fresh(scope));
  const latest = useRef(stored);
  const [retry, setRetry] = useState(0);
  const [restart, setRestart] = useState(0);
  const restartSeen = useRef(restart);
  // Old scopes never reach the screen, even before effect cleanup executes.
  const current = stored.scope === scope ? stored : fresh(scope);
  const ready = enabled && Boolean(runtime.data) && !runtime.isError;

  useEffect(() => {
    if (!ready) return;
    const controller = new AbortController();
    let releaseRequest: (() => void) | null = null;
    let run = latest.current.scope === scope && restartSeen.current === restart ? latest.current : fresh(scope);
    restartSeen.current = restart;
    const publish = (next: Run) => {
      if (controller.signal.aborted) return;
      run = next; latest.current = next; setStored(next);
    };
    const remaining = peers.filter((symbol) => !run.observations[symbol] || run.observations[symbol].status.status === "unassessed");
    const batches = peerBatches(remaining);
    if (!run.baseline && !batches.length) batches.push([]);
    publish({ ...run, running: batches.length > 0, error: null });
    const synthetic = runtime.data!.is_synthetic;
    const runtimeIdentity = JSON.parse(runtimeKey) as unknown[];
    void (async () => {
      for (const batch of batches) {
        if (controller.signal.aborted) return;
        const path = companyMetricPath(ticker, mode, batch);
        const queryKey = ["metric-comparison", path, ...runtimeIdentity];
        const release = ownRequest(queryClient, queryKey);
        releaseRequest = release;
        try {
          const data = await queryClient.fetchQuery({
            queryKey, staleTime: retry || restart ? 0 : 60_000, retry: false,
            queryFn: async ({ signal }) => {
              const value = await api<CompanyMetricsOut>(path, { signal });
              if (value.is_synthetic !== synthetic) throw new Error("Workspace mode changed. Reload the comparison to read its sources.");
              return value;
            },
          });
          if (controller.signal.aborted) return;
          validateMetricBatch(data, ticker, mode, batch, synthetic, run.baseline);
          publish({ ...run, baseline: run.baseline ?? data, observations: { ...run.observations, ...batchObservations(data) } });
        } catch (error) {
          if (controller.signal.aborted) return;
          const failure = error instanceof Error ? error : new Error("This comparison batch could not be read.");
          const failed = Object.fromEntries(batch.map((symbol) => [symbol, unassessedPeer(symbol, failure.message)]));
          publish({ ...run, observations: { ...run.observations, ...failed }, error: run.baseline ? null : failure });
          // The first successful response owns the primary snapshot. A failed
          // initial read requires an explicit retry before starting peer work.
          if (!run.baseline) break;
        } finally {
          release();
          if (releaseRequest === release) releaseRequest = null;
        }
      }
      publish({ ...run, running: false });
    })();
    return () => { controller.abort(); releaseRequest?.(); };
  }, [scope, ready, retry, restart, queryClient, ticker, mode, peers, runtimeKey]);

  const data = !runtime.isError && current.baseline ? mergeMetricPeers(current.baseline, peers, current.observations) : null;
  const statuses = data?.peer_statuses ?? peers.map((symbol) => unassessedPeer(symbol, "Waiting for this comparison batch.").status);
  const unassessed = statuses.filter((status) => status.status === "unassessed").length;
  return {
    data, peers, unassessed, assessed: peers.length - unassessed,
    isLoading: runtime.isLoading || (ready && !data && !current.error),
    isFetching: ready && current.running,
    isError: runtime.isError || (!data && Boolean(current.error)), error: runtime.error ?? current.error,
    refetch: () => setRetry((value) => value + 1),
    restart: () => setRestart((value) => value + 1),
  };
}
