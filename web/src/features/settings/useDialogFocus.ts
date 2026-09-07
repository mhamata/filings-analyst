// One shared modal owner keeps focus inside the top dialog, makes the rest of
// the workspace inert, and restores the opener when that dialog closes.
import { useEffect, useRef, type RefObject } from "react";

const FOCUSABLE = 'button, a[href], input, select, textarea, summary, [tabindex], [contenteditable="true"]';
const dialogs: HTMLElement[] = [];
let inertBackground: { element: HTMLElement; previous: boolean }[] = [];

function activeDialog(): HTMLElement | undefined {
  return dialogs.at(-1);
}

/** Shared by both workspace shortcuts and the command-bar focus shortcut. */
export function hasActiveDialog(): boolean {
  return Boolean(activeDialog());
}

function canFocus(element: HTMLElement): boolean {
  if (element.tabIndex < 0 || element.matches(":disabled") || element.closest("[hidden], [inert]")) return false;
  for (let parent: HTMLElement | null = element; parent; parent = parent.parentElement) {
    const style = window.getComputedStyle(parent);
    if (style.display === "none" || style.visibility === "hidden" || style.visibility === "collapse") return false;
    // Controls inside closed details are not keyboard stops; its summary is.
    if (parent instanceof HTMLDetailsElement && !parent.open) {
      const summary = parent.querySelector(":scope > summary");
      if (!summary?.contains(element)) return false;
    }
  }
  return true;
}

function focusableControls(dialog: HTMLElement): HTMLElement[] {
  const controls = Array.from(dialog.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(canFocus);
  return controls.filter((element) => {
    if (!(element instanceof HTMLInputElement) || element.type !== "radio" || !element.name) return true;
    const group = controls.filter((candidate): candidate is HTMLInputElement => candidate instanceof HTMLInputElement && candidate.type === "radio" && candidate.name === element.name && candidate.form === element.form);
    return element === (group.find((candidate) => candidate.checked) ?? group[0]);
  });
}

function updateInertBackground(): void {
  inertBackground.forEach(({ element, previous }) => element.toggleAttribute("inert", previous));
  inertBackground = [];
  // Walk the ancestor path, leaving the dialog and its containing elements
  // available. This also supports fullscreen charts mounted inside a pane.
  let branch = activeDialog();
  while (branch?.parentElement) {
    for (const sibling of branch.parentElement.children) {
      if (sibling === branch || !(sibling instanceof HTMLElement)) continue;
      inertBackground.push({ element: sibling, previous: sibling.hasAttribute("inert") });
      sibling.setAttribute("inert", "");
    }
    branch = branch.parentElement;
    if (branch === document.body) break;
  }
}

export function useDialogFocus(open: boolean, root: RefObject<HTMLElement | null>, onClose?: () => void): void {
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const dialog = root.current;
    if (!open || !dialog) return;
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const addedTabIndex = !dialog.hasAttribute("tabindex");
    if (addedTabIndex) dialog.tabIndex = -1;
    dialogs.push(dialog);
    updateInertBackground();
    let lastFocused: HTMLElement | null = null;
    const focusFirst = () => (focusableControls(dialog)[0] ?? dialog).focus();
    const onFocus = (event: FocusEvent) => {
      if (activeDialog() !== dialog) return;
      if (event.target instanceof HTMLElement && dialog.contains(event.target)) {
        lastFocused = event.target;
      } else if (lastFocused?.isConnected && dialog.contains(lastFocused) && canFocus(lastFocused)) {
        lastFocused.focus();
      } else focusFirst();
    };
    const onKey = (event: KeyboardEvent) => {
      if (activeDialog() !== dialog || event.defaultPrevented) return;
      if (event.key === "Escape" && close.current) {
        event.preventDefault();
        event.stopPropagation();
        close.current();
        return;
      }
      if (event.key !== "Tab" || event.ctrlKey || event.metaKey || event.altKey) return;
      const controls = focusableControls(dialog);
      const first = controls[0];
      const last = controls.at(-1);
      if (!first || !dialog.contains(document.activeElement) || document.activeElement === dialog ||
          (event.shiftKey ? document.activeElement === first : document.activeElement === last)) {
        event.preventDefault();
        event.stopPropagation();
        ((event.shiftKey ? last : first) ?? dialog).focus();
      }
    };
    document.addEventListener("focusin", onFocus);
    document.addEventListener("keydown", onKey);
    focusFirst();
    return () => {
      const wasActive = activeDialog() === dialog;
      document.removeEventListener("focusin", onFocus);
      document.removeEventListener("keydown", onKey);
      dialogs.splice(dialogs.lastIndexOf(dialog), 1);
      updateInertBackground();
      if (addedTabIndex && dialog.tabIndex === -1) dialog.removeAttribute("tabindex");
      if (!wasActive) return;
      const remaining = activeDialog();
      if (previous?.isConnected && (!remaining || remaining.contains(previous))) previous.focus();
      else if (remaining) (focusableControls(remaining)[0] ?? remaining).focus();
    };
  }, [open, root]);
}
