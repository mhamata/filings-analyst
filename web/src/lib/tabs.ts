import type { KeyboardEvent } from "react";

/** Activate and focus a neighboring tab while keeping one sequential Tab stop. */
export function navigateTablist(event: KeyboardEvent<HTMLElement>, select: (index: number) => void): void {
  if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
  const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>(":scope > button[role='tab']:not(:disabled)"));
  const target = event.target instanceof Element ? event.target.closest("button[role='tab']") : null;
  const current = buttons.findIndex((button) => button === target);
  if (current < 0) return;
  const next = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1 :
    (current + (event.key === "ArrowLeft" ? -1 : 1) + buttons.length) % buttons.length;
  event.preventDefault();
  select(next);
  buttons[next].focus();
}
