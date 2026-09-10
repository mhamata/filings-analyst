import { useChatStore, isAssistant } from "../../state/chat";
import { useAppStore } from "../../state/store";

export function canPrintConversation(): boolean {
  const state = useChatStore.getState();
  return !state.streaming && state.messages.some((message) => isAssistant(message) && Boolean(message.result));
}

/** Let React show the complete conversation before the browser captures it. */
export function printConversation(): void {
  if (!canPrintConversation()) return;
  useAppStore.getState().setWorkTab("ask");
  useChatStore.getState().setMobile("work");
  requestAnimationFrame(() => requestAnimationFrame(() => window.print()));
}
