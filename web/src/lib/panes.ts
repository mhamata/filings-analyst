import { useAppStore } from "../state/store";
import { useChatStore } from "../state/chat";

/** Phone panes have their own active view; the desktop visibility flag alone
 * cannot hide a pane selected by the responsive layout. */
export function toggleEvidencePane() {
  const app = useAppStore.getState();
  if (!window.matchMedia("(max-width: 960px)").matches) {
    app.toggleEvidence();
    return;
  }
  const chat = useChatStore.getState();
  const opening = chat.mobile !== "evid";
  app.setEvidenceOpen(opening);
  chat.setMobile(opening ? "evid" : "work");
}

export function hideEvidencePane() {
  useAppStore.getState().setEvidenceOpen(false);
  if (useChatStore.getState().mobile === "evid") useChatStore.getState().setMobile("work");
}
