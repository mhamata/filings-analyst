// Keyboard access to scrolling areas inside a window (A11, axe rule
// "scrollable-region-focusable"). A window body or a wide table wrapper that
// overflows and holds nothing focusable joins the tab order, named after its
// table or window, so arrow keys can scroll it. It leaves the tab order again
// once it fits or gains focusable content. Only attributes this module set
// are ever removed (data-scroll-focus marks them).
import { useEffect, type RefObject } from "react";

/** Scroll containers used by window bodies and hosted components. */
const SCROLLERS = ".wb-tw, .wa-tw, .document-table-scroll, .calendar-week";
const FOCUSABLE = "a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex='-1'])";

function overflows(element: HTMLElement): boolean {
  const style = getComputedStyle(element);
  const x = /auto|scroll/.test(style.overflowX) && element.scrollWidth - element.clientWidth > 1;
  const y = /auto|scroll/.test(style.overflowY) && element.scrollHeight - element.clientHeight > 1;
  return x || y;
}

function hasFocusable(element: HTMLElement): boolean {
  return [...element.querySelectorAll<HTMLElement>(FOCUSABLE)].some((node) => !node.dataset.scrollFocus);
}

/** Adds or removes the tab stop on `root` and every scroller inside it. */
export function syncScrollFocus(root: HTMLElement, windowLabel: string): void {
  for (const element of [root, ...root.querySelectorAll<HTMLElement>(SCROLLERS)]) {
    const needs = overflows(element) && !hasFocusable(element);
    if (needs && !element.dataset.scrollFocus) {
      if (element.hasAttribute("tabindex")) continue; // the component manages it
      const table = element.querySelector("table")?.getAttribute("aria-label");
      element.dataset.scrollFocus = "1";
      element.tabIndex = 0;
      element.setAttribute("role", "group");
      element.setAttribute("aria-label", `${table ?? windowLabel} (scrollable)`);
    } else if (!needs && element.dataset.scrollFocus) {
      delete element.dataset.scrollFocus;
      element.removeAttribute("tabindex");
      element.removeAttribute("role");
      element.removeAttribute("aria-label");
    }
  }
}

/** Keeps a window body's scrollers keyboard-reachable as content and size change. */
export function useScrollFocus(ref: RefObject<HTMLElement | null>, windowLabel: string): void {
  useEffect(() => {
    const root = ref.current;
    if (!root) return;
    let frame = 0;
    const schedule = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => syncScrollFocus(root, windowLabel));
    };
    schedule();
    const resize = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(schedule);
    resize?.observe(root);
    const mutation = typeof MutationObserver === "undefined" ? null : new MutationObserver(schedule);
    mutation?.observe(root, { childList: true, subtree: true });
    return () => { cancelAnimationFrame(frame); resize?.disconnect(); mutation?.disconnect(); };
  }, [ref, windowLabel]);
}
