// Next-action buttons: switch the console and re-ask without charge, retry
// without charge, ask a clarified question, or ingest a company. The labels
// and captions are the presentation's; kinds decide what a click does.
import type { Presentation, PresentationAction } from "../../api/answers";
import { useRuntime } from "../../api/queries";
import { useChatStore, type AssistantMessage } from "../../state/chat";
import { IngestProgressView } from "../console/IngestButton";
import { useIngest } from "../console/useIngest";
import { actionLabel } from "./fallbacks";

export function NextActions({ message, presentation }: { message: AssistantMessage; presentation: Presentation }) {
  const runtime = useRuntime();
  const streaming = useChatStore((state) => state.streaming);
  const ask = useChatStore((state) => state.ask);
  const retry = useChatStore((state) => state.retry);
  const switchTicker = useChatStore((state) => state.switchTicker);
  // The ingest run is the console's hook, so both entry points behave alike.
  const { progress: ingest, running: ingesting, run: runIngest } = useIngest();
  const canIngest = runtime.data?.can_ingest ?? false;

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
        const busy = streaming || (action.kind === "ingest" && ingesting);
        return (
          <button type="button" key={index} disabled={busy} onClick={() => onAction(action)}>{label}</button>
        );
      })}
      <IngestProgressView progress={ingest} />
    </div>
  );
}
