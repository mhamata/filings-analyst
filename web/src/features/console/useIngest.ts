// One ingest run, shared by the console's call to action and the answer
// card's "Ingest {T} now" next action. The hook drives the ingest stream,
// keeps its latest frame as progress, refreshes the company queries when the
// done frame arrives and opens the settings drawer when the server asks for
// a key. The visitor key rides on the request only when one is set.
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";

import { ingestStream } from "../../api/answers";
import { INGEST_FAILED_MESSAGE } from "../chat/fallbacks";
import { useSettingsStore } from "../../state/settings";
import { useAppStore } from "../../state/store";

export interface IngestProgress {
  state: "running" | "done" | "error";
  label: string;
  detail?: string;
  code?: string;
}

export interface IngestHandle {
  progress: IngestProgress | null;
  running: boolean;
  run: (ticker: string) => Promise<void>;
}

/** The query keys a finished ingest makes stale: everything the console
 *  reads for the company, plus the ingested list the navigator dots use. */
export function ingestedQueryKeys(ticker: string): readonly (readonly string[])[] {
  return [["company", ticker], ["overview", ticker], ["metrics", ticker], ["filings", ticker], ["ingested"]];
}

export function useIngest(): IngestHandle {
  const queryClient = useQueryClient();
  const apiKey = useSettingsStore((state) => state.apiKey);
  const [progress, setProgress] = useState<IngestProgress | null>(null);
  const controller = useRef<AbortController | null>(null);

  // A stream outlives nothing: leaving the view stops listening (the server
  // finishes the work either way, per the contract).
  useEffect(() => () => controller.current?.abort(), []);

  const run = useCallback(
    async (rawTicker: string) => {
      const ticker = rawTicker.toUpperCase();
      if (controller.current) return;
      const abort = new AbortController();
      controller.current = abort;
      setProgress({ state: "running", label: `Ingesting ${ticker}` });
      try {
        for await (const event of ingestStream(ticker, { apiKey, signal: abort.signal })) {
          if (abort.signal.aborted) return;
          if (event.event === "status") {
            setProgress({ state: "running", label: event.data.label, detail: event.data.detail });
          } else if (event.event === "done") {
            setProgress({ state: "done", label: event.data.label });
            await Promise.all(ingestedQueryKeys(ticker).map((queryKey) => queryClient.invalidateQueries({ queryKey })));
          } else {
            setProgress({ state: "error", label: event.data.message, code: event.data.error_code });
            if (event.data.error_code === "api_key_required") useAppStore.getState().setSettingsOpen(true);
          }
        }
      } catch {
        if (!abort.signal.aborted) setProgress({ state: "error", label: INGEST_FAILED_MESSAGE });
      } finally {
        if (controller.current === abort) controller.current = null;
      }
    },
    [apiKey, queryClient],
  );

  return { progress, running: progress?.state === "running", run };
}
