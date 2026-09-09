// The root-mounted controller replaces per-button paid runs. Closing a drawer,
// switching tabs or changing company leaves the started company and stream
// intact. Only leaving the app stops listening; it does not cancel server work.
import { useQueryClient, type QueryKey } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { ingestStream, toIngestEvent, type IngestDoneEvent, type IngestStatusEvent } from "../../api/answers";
import type { IngestionPolicy } from "../../api/models";
import { useSettingsStore } from "../../state/settings";
import { reviewedIngestionPolicy } from "./ingestionPolicy";
import { looksLikeKey } from "../settings/KeyPanel";

export interface IngestProgress {
  ticker: string;
  state: "running" | "done" | "partial" | "error";
  label: string;
  detail?: string;
  code?: string;
  policy: IngestionPolicy;
  statuses: IngestStatusEvent[];
  result?: IngestDoneEvent;
}

export function ingestedQueryKeys(ticker: string): readonly (readonly string[])[] {
  return [["company", ticker], ["overview", ticker], ["metrics", ticker], ["financials", ticker],
    ["filings", ticker], ["feed", ticker], ["feed", ""], ["ingested"]];
}

/** Only read APIs are invalidated: saved answers and paid research are never
 * rerun as a side effect of new filing coverage. */
export function ingestReadQuery(queryKey: QueryKey, ticker: string): boolean {
  if (!["workspace", "metric-comparison"].includes(String(queryKey[0])) || typeof queryKey[1] !== "string") return false;
  const path = queryKey[1];
  return path.startsWith(`/api/companies/${encodeURIComponent(ticker)}/`) ||
    path.startsWith(`/api/documents/${encodeURIComponent(ticker)}/`) ||
    path.startsWith("/api/search?") || path.startsWith("/api/calendar/earnings/reported?");
}

export function useIngest() {
  const queryClient = useQueryClient();
  const [progress, setProgress] = useState<IngestProgress | null>(null);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  const refreshCompany = useCallback((ticker: string) => Promise.allSettled([
    ...ingestedQueryKeys(ticker).map((queryKey) => queryClient.invalidateQueries({ queryKey })),
    queryClient.invalidateQueries({ predicate: (query) => ingestReadQuery(query.queryKey, ticker) }),
  ]), [queryClient]);

  const run = useCallback(async (rawTicker: string, reviewed: IngestionPolicy) => {
    const ticker = rawTicker.trim().toUpperCase();
    const policy = reviewedIngestionPolicy(reviewed);
    if (controller.current || !policy || !/^[A-Z0-9][A-Z0-9.-]{0,19}$/.test(ticker)) return;
    const apiKey = useSettingsStore.getState().apiKey;
    if (!apiKey || !looksLikeKey(apiKey)) return;
    const abort = new AbortController(); controller.current = abort;
    const statuses: IngestStatusEvent[] = [];
    const clean = (text: string) => text.replaceAll(apiKey, "[key hidden]");
    const base = { ticker, policy, statuses };
    let terminal = false;
    setProgress({ ...base, state: "running", label: `Starting ${ticker}` });
    try {
      for await (const raw of ingestStream(ticker, { policyId: policy.policy_id, apiKey, signal: abort.signal })) {
        if (abort.signal.aborted) return;
        const event = toIngestEvent(raw);
        if (!event) continue;
        if (event.event === "status") {
          const status = { label: clean(event.data.label), detail: clean(event.data.detail) };
          statuses.push(status);
          // Bound live history; the terminal attempts/counts remain separate.
          if (statuses.length > 500) statuses.shift();
          setProgress({ ...base, statuses: [...statuses], state: "running", ...status });
        } else if (event.event === "done") {
          if (event.data.ticker !== ticker || event.data.since_date !== policy.since_date) throw new Error("Ingestion response ownership differs");
          terminal = true;
          const result = event.data;
          const complete = result.failed === 0 && result.remaining_filings === 0 && result.scope_gaps === 0 &&
            !result.stopped_reason && result.scoped_filings !== undefined && result.indexed_filings === result.scoped_filings;
          const label = complete && result.scoped_filings === 0 ? "No supported filings found in this period." :
            complete && result.filings_ingested === 0 ? `Already up to date: ${result.indexed_filings} supported filings are indexed.` : clean(result.label);
          setProgress({ ...base, statuses: [...statuses], state: complete ? "done" : "partial", label, result });
          // The server's run is terminal; slow read-only cache refreshes must
          // not silently consume a subsequent explicitly reviewed Start.
          if (controller.current === abort) controller.current = null;
          await refreshCompany(ticker);
          break;
        } else {
          terminal = true;
          const label = event.data.status === 422 ? `The request was rejected. Refresh the scope and budget before starting. ${clean(event.data.message)}` : clean(event.data.message);
          setProgress({ ...base, statuses: [...statuses], state: "error", label, code: event.data.error_code });
          break;
        }
      }
      if (!terminal && !abort.signal.aborted) throw new Error("Stream ended before final confirmation");
    } catch {
      if (!abort.signal.aborted) setProgress({ ...base, statuses: [...statuses], state: "error", code: "unconfirmed",
        label: "Completion could not be confirmed. Work may still be running. Check company coverage before starting another run." });
    } finally {
      if (controller.current === abort) controller.current = null;
    }
  }, [refreshCompany]);

  return { progress, running: progress?.state === "running", run, refreshCompany };
}
