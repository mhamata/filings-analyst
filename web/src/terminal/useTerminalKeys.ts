// The terminal's keyboard (D6, prototype inventory §6.5). One window-level
// listener reads the store at key time. Classic workspace hotkeys are never
// bound here; modal dialogs silence everything.
import { useEffect, useRef, type RefObject } from "react";

import { isTypingTarget } from "../lib/hotkeys";
import { hasActiveDialog } from "../features/settings/useDialogFocus";
import { PAGE_IDS } from "./catalog";
import { windowTarget } from "./dock/context";
import { useDockStore } from "./dock/dockStore";
import { focusedWindow, useTerminalStore } from "./store";

const ARROWS: Record<string, readonly [number, number]> = {
  ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1],
};
const DOUBLE_ESC_MS = 450;

export function useTerminalKeys(commandLine: RefObject<HTMLInputElement | null>, narrow: boolean): void {
  const narrowNow = useRef(narrow);
  narrowNow.current = narrow;

  useEffect(() => {
    let lastEscape = 0;
    const focusCommandLine = () => {
      commandLine.current?.focus();
      commandLine.current?.select();
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || hasActiveDialog()) return;
      const store = useTerminalStore.getState();
      const typing = isTypingTarget(event.target);
      const focused = focusedWindow(store);
      const mod = event.ctrlKey || event.metaKey;
      const key = event.key.toLowerCase();

      if (event.key === "Escape") {
        if (typing) { (event.target as HTMLElement).blur(); return; }
        if (!focused) return;
        const now = Date.now();
        if (now - lastEscape < DOUBLE_ESC_MS) {
          lastEscape = 0;
          store.closeWindow(focused.uid);
        } else {
          lastEscape = now;
          store.toast("Press Esc again to close the focused window.", { ttl: 1200 });
        }
        return;
      }
      if (mod && !event.shiftKey && !event.altKey && key === "z" && !typing) {
        event.preventDefault();
        store.undoLast();
        return;
      }
      if (mod && !event.shiftKey && !event.altKey && key === "j") {
        event.preventDefault();
        useDockStore.getState().askAbout(focused ? windowTarget(focused, store.groups) : null);
        return;
      }
      if (mod && !event.shiftKey && !event.altKey && key === "k") {
        event.preventDefault();
        focusCommandLine();
        return;
      }
      // Ctrl only: Cmd+M minimizes the browser window on macOS.
      if (event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey && key === "m") {
        event.preventDefault();
        if (focused && !narrowNow.current) store.toggleMaximize(focused.uid);
        return;
      }
      // event.code, because Alt+digit types a symbol on macOS layouts.
      const digit = /^Digit([1-5])$/.exec(event.code);
      if (event.altKey && !mod && !event.shiftKey && digit) {
        event.preventDefault();
        store.switchPage(PAGE_IDS[Number(digit[1]) - 1]);
        return;
      }
      if (event.key === "F6") {
        event.preventDefault();
        const uid = store.cycleFocus(event.shiftKey);
        if (uid) document.getElementById(uid)?.querySelector<HTMLElement>(".tm-linkbtn")?.focus();
        return;
      }
      if (typing) return;
      if ((event.key === "`" || event.key === "/") && !mod && !event.altKey) {
        event.preventDefault();
        focusCommandLine();
        return;
      }
      if (event.key === "?" && !mod && !event.altKey) {
        event.preventDefault();
        store.setHelpOpen(true);
        return;
      }
      const arrow = ARROWS[event.key];
      if (arrow && event.shiftKey && !event.altKey && focused && !focused.max && !narrowNow.current) {
        event.preventDefault();
        store.nudge(focused.uid, arrow[0], arrow[1], mod);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [commandLine]);
}
