// One keydown handler for the workspace. Cmd/Ctrl+K and "/" stay with the
// symbol search, which owns its input; everything else is decided here and
// ignored while the visitor is typing, except Esc, which also blurs.
import { hasActiveDialog } from "../features/settings/useDialogFocus";

export interface HotkeyActions {
  toggleEvidence: () => void;
  toggleTheme: () => void;
  toggleDensity: () => void;
  newConversation: () => void;
  stepEvidence: (delta: 1 | -1) => void;
  toggleHelp: () => void;
  escape: () => void;
  selectWorkTab?: (index: number) => void;
}

export function isTypingTarget(target: EventTarget | null): boolean {
  const element = target as HTMLElement | null;
  if (!element || typeof element.tagName !== "string") return false;
  return /INPUT|TEXTAREA|SELECT/.test(element.tagName) || element.isContentEditable === true;
}

/** Returns true when the key was handled. */
export function handleHotkey(event: KeyboardEvent, actions: HotkeyActions): boolean {
  if (event.defaultPrevented || hasActiveDialog() || event.metaKey || event.ctrlKey || event.altKey) return false;
  const typing = isTypingTarget(event.target);
  if (event.key === "Escape") {
    actions.escape();
    if (typing) (event.target as HTMLElement).blur();
    return true;
  }
  if (typing) return false;
  if (/^[1-9]$/.test(event.key) && actions.selectWorkTab && !event.shiftKey) {
    actions.selectWorkTab(Number(event.key) - 1);
    return true;
  }
  switch (event.key) {
    case "?":
      actions.toggleHelp();
      return true;
    case "[":
      actions.stepEvidence(-1);
      return true;
    case "]":
      actions.stepEvidence(1);
      return true;
    case "e":
    case "E":
      actions.toggleEvidence();
      return true;
    case "N":
      if (!event.shiftKey) return false;
      actions.newConversation();
      return true;
    case "t":
    case "T":
      actions.toggleTheme();
      return true;
    case "d":
    case "D":
      actions.toggleDensity();
      return true;
    default:
      return false;
  }
}

export function bindHotkeys(actions: HotkeyActions): () => void {
  const listener = (event: KeyboardEvent) => {
    if (handleHotkey(event, actions)) event.preventDefault();
  };
  window.addEventListener("keydown", listener);
  return () => window.removeEventListener("keydown", listener);
}
