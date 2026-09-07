// Next-action buttons: switch the console and re-ask without charge, retry
// without charge, ask a clarified question, or ingest a company. The labels
// and captions are the presentation's; kinds decide what a click does.
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ingestStream, type Presentation, type PresentationAction } from "../../api/answers";
import { useRuntime } from "../../api/queries";
import { useChatStore, type AssistantMessage } from "../../state/chat";
import { useSettingsStore } from "../../state/settings";
import { INGEST_FAILED_MESSAGE, actionLabel } from "./fallbacks";

interface IngestProgress {
  state: "running" | "done" | "error";
  label: string;
  detail?: string;
}

export function NextActions({ message, presentation }: { message: AssistantMessage; presentation: Presentation }) {
  const runtime = useRuntime();
  const queryClient = useQueryClient();
  const streaming = useChatStore((state) => state.streaming);
  const ask = useChatStore((state) => state.ask);
  const retry = useChatStore((state) => state.retry);
  const switchTicker = useChatStore((state) => state.switchTicker);
  const apiKey = useSettingsStore((state) => state.apiKey);
  const [ingest, setIngest] = useState<IngestProgress | null>(null);
  const canIngest = runtime.data?.can_ingest ?? false;

  const runIngest = async (ticker: string) => {
    setIngest({ state: "running", label: `Ingesting ${ticker}` });
    try {
      for await (const event of ingestStream(ticker, { apiKey })) {
        if (event.event === "status") setIngest({ state: "running", label: event.data.label, detail: event.data.detail });
        else if (event.event === "done") {
          setIngest({ state: "done", label: event.data.label });
          await queryClient.invalidateQueries({ queryKey: ["company", ticker] });
          await queryClient.invalidateQueries({ queryKey: ["ingested"] });
        } else setIngest({ state: "error", label: event.data.message });
      }
    } catch {
      setIngest({ state: "error", label: INGEST_FAILED_MESSAGE });
    }
  };

  const onAction = (action: PresentationAction) => {
    const ticker = (action.ticker ?? "").toUpperCase();
    if (action.kind === "switch_ticker" && ticker) void switchTicker(ticker, message.id);
    else if (action.kind === "retry") void retry(message.id);
    else if (action.kind === "ask_instead" && action.question) void ask(action.question);
    else if (action.kind === "ingest" && ticker) void runIngest(ticker);
  };

  const actions = presentation.actions.filter((action) => action.kind !== "ingest" || canIngest);
  if (!actions.length && !presentation.actions_note) return null;
  return (
    <div className="actions">
      {presentation.actions_note && <div className="note">{presentation.actions_note}</div>}
      {actions.map((action, index) => {
        if (action.kind === "pending_filing") return action.caption ? <div className="note" key={index}>{action.caption}</div> : null;
        const label = action.label ?? actionLabel(action);
        if (!label) return null;
        const busy = streaming || (action.kind === "ingest" && ingest?.state === "running");
        return (
          <button type="button" key={index} disabled={busy} onClick={() => onAction(action)}>{label}</button>
        );
      })}
      {ingest && ingest.state === "running" && (
        <div className="stage" role="status" aria-live="polite">
          <span className="spin" aria-hidden="true" />
          <span className="lbl">{ingest.label}{ingest.detail ? ` · ${ingest.detail}` : ""}</span>
        </div>
      )}
      {ingest && ingest.state === "done" && <div className="note" role="status">{ingest.label}</div>}
      {ingest && ingest.state === "error" && <div className="error" role="alert">{ingest.label}</div>}
    </div>
  );
}
