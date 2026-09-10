// Next-action buttons: switch the console and re-ask without charge, retry
// without charge, ask a clarified question, or ingest a company. The labels
// and captions are the presentation's; kinds decide what a click does.
import type { Presentation, PresentationAction } from "../../api/answers";
import { useChatStore, type AssistantMessage } from "../../state/chat";
import { useIngestReview } from "../console/ingestReview";
import { useAppStore } from "../../state/store";
import { actionLabel } from "./fallbacks";

export function NextActions({ message, presentation }: { message: AssistantMessage; presentation: Presentation }) {
  const streaming = useChatStore((state) => state.streaming);
  const ask = useChatStore((state) => state.ask);
  const retry = useChatStore((state) => state.retry);
  const switchTicker = useChatStore((state) => state.switchTicker);
  const reviewIngest = useIngestReview((state) => state.open);

  const onAction = (action: PresentationAction) => {
    const ticker = (action.ticker ?? "").toUpperCase();
    if (action.kind === "switch_ticker" && ticker) void switchTicker(ticker, message.id);
    else if (action.kind === "retry") void retry(message.id);
    else if (action.kind === "ask_instead" && action.question) void ask(action.question);
    else if (action.kind === "ingest" && /^[A-Z0-9][A-Z0-9.-]{0,19}$/.test(ticker)) { useAppStore.getState().setTicker(ticker); reviewIngest(ticker); }
  };

  // Maintenance does not hide the recovery path; its reason appears in review.
  const actions = presentation.actions;
  if (!actions.length && !presentation.actions_note) return null;
  return (
    <div className="actions">
      {presentation.actions_note && <div className="note">{presentation.actions_note}</div>}
      {actions.map((action, index) => {
        if (action.kind === "pending_filing") return action.caption ? <div className="note" key={index}>{action.caption}</div> : null;
        const label = action.label ?? actionLabel(action);
        if (!label) return null;
        const busy = streaming;
        return (
          <button type="button" key={index} disabled={busy} onClick={() => onAction(action)}>{label}</button>
        );
      })}
    </div>
  );
}
