// One window's chrome: 32px header (link pill, function chip, title, AI,
// maximize, close), the body inside its WindowScope, and eight resize handles.
// Dragging follows the pointer directly on the element and commits a snapped
// rect to the store on release; React never re-renders mid-drag.
import { Component, useEffect, useMemo, useRef, type PointerEvent as ReactPointerEvent, type ReactNode, type RefObject } from "react";

import { FUNCTIONS, GROUP_NAME } from "./catalog";
import {
  COLS, RESIZE_EDGES, ROWS, dragRect, placeStyle, snapRect, swapTargetAt,
  type DragMode, type PixelRect, type Rect, type TermWindow, type WindowState,
} from "./layout";
import { WINDOW_COMPONENTS } from "./registry";
import { useScrollFocus } from "./scrollFocus";
import { useDockStore } from "./dock/dockStore";
import { useTerminalStore } from "./store";
import { WindowScope, type WindowScopeValue } from "./WindowScope";

interface DragState {
  mode: DragMode;
  pointerId: number;
  target: Element;
  sx: number;
  sy: number;
  start: PixelRect;
  width: number;
  height: number;
  cw: number;
  ch: number;
  left: number;
  top: number;
  snap: Rect | null;
  swap: string | null;
}

export interface WindowFrameProps {
  win: TermWindow;
  issuer: string;
  focused: boolean;
  narrow: boolean;
  menuOpen: boolean;
  workspace: RefObject<HTMLDivElement | null>;
  ghost: RefObject<HTMLDivElement | null>;
  onDragging: (uid: string | null) => void;
  onLinkMenu: (uid: string, anchor: HTMLElement) => void;
}

const LockIcon = () => (
  <svg viewBox="0 0 12 12" aria-hidden="true"><rect x="2" y="5.5" width="8" height="5.5" fill="currentColor" /><path d="M3.8 5.5V4a2.2 2.2 0 0 1 4.4 0v1.5" fill="none" stroke="currentColor" strokeWidth="1.3" /></svg>
);
const MaxIcon = ({ max }: { max: boolean }) => max
  ? <svg viewBox="0 0 12 12" aria-hidden="true"><rect x="1.5" y="3.5" width="7" height="7" fill="none" stroke="currentColor" strokeWidth="1.3" /><path d="M3.5 3.5V1.5h7v7h-2" fill="none" stroke="currentColor" strokeWidth="1.3" /></svg>
  : <svg viewBox="0 0 12 12" aria-hidden="true"><rect x="1.5" y="1.5" width="9" height="9" fill="none" stroke="currentColor" strokeWidth="1.3" /></svg>;
const CloseIcon = () => <svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 2.5l7 7M9.5 2.5l-7 7" stroke="currentColor" strokeWidth="1.4" /></svg>;

class WindowBoundary extends Component<{ fn: string; children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  render() {
    if (!this.state.error) return this.props.children;
    // Polite like every window state; role="alert" is kept for command refusals.
    return <div className="tm-placeholder" role="status"><p><b>{this.props.fn} failed to render.</b></p><p className="tm-placeholder-note mono">{this.state.error.message}</p></div>;
  }
}

export function WindowFrame({ win, issuer, focused, narrow, menuOpen, workspace, ghost, onDragging, onLinkMenu }: WindowFrameProps) {
  const def = FUNCTIONS[win.fn];
  const frame = useRef<HTMLElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const drag = useRef<DragState | null>(null);
  const flash = useTerminalStore((state) => (state.flash?.uid === win.uid ? state.flash.n : 0));
  const target = def.global ? "ALL" : issuer;
  const Body = WINDOW_COMPONENTS[win.fn];

  // Replay the flash animation whenever this window is asked to flash.
  useEffect(() => {
    const element = frame.current;
    if (!flash || !element) return;
    element.classList.remove("flash");
    void element.offsetWidth;
    element.classList.add("flash");
  }, [flash]);

  const scope = useMemo<WindowScopeValue>(() => ({
    uid: win.uid, fn: win.fn, issuer, global: def.global, link: win.link, pin: win.pin, st: win.st,
    setSt: (patch: WindowState) => useTerminalStore.getState().setWindowState(win.uid, patch),
  }), [win.uid, win.fn, issuer, def.global, win.link, win.pin, win.st]);

  const store = () => useTerminalStore.getState();
  const restorePlacement = () => {
    const element = frame.current;
    if (element) Object.assign(element.style, placeStyle(win, win.max));
  };

  const begin = (event: ReactPointerEvent<HTMLElement>, mode: DragMode) => {
    if (narrow || win.max || event.button !== 0) return;
    if (mode === "move" && (event.target as Element).closest("button")) return;
    const element = frame.current;
    const area = workspace.current;
    if (!element || !area) return;
    event.preventDefault();
    const box = area.getBoundingClientRect();
    const width = area.clientWidth;
    const height = area.clientHeight;
    drag.current = {
      mode, pointerId: event.pointerId, target: event.currentTarget, sx: event.clientX, sy: event.clientY,
      start: { l: element.offsetLeft, t: element.offsetTop, w: element.offsetWidth, h: element.offsetHeight },
      width, height, cw: width / COLS, ch: height / ROWS, left: box.left, top: box.top, snap: null, swap: null,
    };
    try { event.currentTarget.setPointerCapture(event.pointerId); } catch { /* capture is an enhancement */ }
    store().focusWindow(win.uid);
    onDragging(win.uid);
  };

  const move = (event: ReactPointerEvent<HTMLElement>) => {
    const state = drag.current;
    const element = frame.current;
    if (!state || !element || event.pointerId !== state.pointerId) return;
    const rect = dragRect(state.start, event.clientX - state.sx, event.clientY - state.sy, state.mode, state.width, state.height, state.cw, state.ch);
    Object.assign(element.style, { left: `${rect.l}px`, top: `${rect.t}px`, width: `${rect.w}px`, height: `${rect.h}px` });
    state.snap = snapRect(rect, state.cw, state.ch, state.mode);
    const { pages, page } = store();
    const swap = state.mode === "move" ? swapTargetAt(pages[page].wins, win.uid, event.clientX - state.left, event.clientY - state.top, state.cw, state.ch) : null;
    state.swap = swap?.uid ?? null;
    const shown = swap ?? state.snap;
    const marker = ghost.current;
    if (marker) {
      marker.hidden = false;
      marker.classList.toggle("swap", Boolean(swap));
      Object.assign(marker.style, { left: `${shown.x * state.cw}px`, top: `${shown.y * state.ch}px`, width: `${shown.w * state.cw}px`, height: `${shown.h * state.ch}px` });
    }
  };

  const end = (event: ReactPointerEvent<HTMLElement>, cancelled: boolean) => {
    const state = drag.current;
    if (!state || event.pointerId !== state.pointerId) return;
    drag.current = null;
    try { state.target.releasePointerCapture(state.pointerId); } catch { /* already released */ }
    if (ghost.current) ghost.current.hidden = true;
    onDragging(null);
    // Back to the stored rect first: a rejected or unchanged drop returns
    // to its origin, an accepted one is re-placed by the store update.
    restorePlacement();
    if (cancelled || !state.snap) return;
    if (state.swap) store().swapWindows(win.uid, state.swap);
    else store().placeWindow(win.uid, state.snap, state.mode === "move" ? "move" : "resize");
  };

  const label = `${win.fn} ${def.title}${def.global ? "" : ` · ${issuer}`}`;
  useScrollFocus(body, label);
  const linkTitle = win.pin
    ? `Pinned to ${issuer}. Change link group or unpin`
    : def.global ? `Global list; rows load into the ${GROUP_NAME[win.link]} group. Change link group`
      : `${GROUP_NAME[win.link]} link group, ${issuer}. Change link group or pin`;

  return (
    <section
      ref={frame}
      id={win.uid}
      className={`tm-win${focused ? " focused" : ""}${win.max ? " max" : ""}`}
      role="region"
      aria-label={label}
      style={{ ...placeStyle(win, win.max), zIndex: win.z }}
      onPointerDown={(event) => { if (!(event.target as Element).closest("[data-close]")) store().focusWindow(win.uid); }}
      onFocus={() => { if (!focused) store().focusWindow(win.uid); }}
      onPointerMove={move}
      onPointerUp={(event) => end(event, false)}
      onPointerCancel={(event) => end(event, true)}
      onLostPointerCapture={(event) => end(event, false)}
    >
      <header className="tm-win-h" onPointerDown={(event) => begin(event, "move")} onDoubleClick={(event) => {
        if (!narrow && !(event.target as Element).closest("button")) store().toggleMaximize(win.uid);
      }}>
        <button
          type="button"
          className={`tm-linkbtn${win.pin ? " pinned" : ` g-${win.link}`}`}
          aria-haspopup="menu"
          aria-expanded={menuOpen}
          aria-label={linkTitle}
          title={linkTitle}
          onClick={(event) => onLinkMenu(win.uid, event.currentTarget)}
        >
          {win.pin ? <LockIcon /> : <span className={`tm-dot ${win.link}`} aria-hidden="true" />}
          {target}
        </button>
        <span className="tm-fn">{win.fn}</span>
        <span className="tm-win-t">{def.title}</span>
        <span className="tm-hb">
          <button type="button" className="tm-ask" aria-label={`Ask AI about ${win.fn}`} title="Ask AI about this window (Ctrl+J)"
            onClick={() => { store().focusWindow(win.uid); useDockStore.getState().askAbout({ uid: win.uid, fn: win.fn, issuer }); }}>AI</button>
          <button type="button" className="tm-mx" aria-label={`${win.max ? "Restore" : "Maximize"} ${win.fn}`} title={`${win.max ? "Restore" : "Maximize"} (Ctrl+M)`}
            onClick={() => store().toggleMaximize(win.uid)}><MaxIcon max={win.max} /></button>
          <button type="button" data-close aria-label={`Close ${win.fn}`} title="Close (Esc Esc)" onClick={() => store().closeWindow(win.uid)}><CloseIcon /></button>
        </span>
      </header>
      <div ref={body} className="tm-win-b">
        <WindowScope value={scope}>
          <WindowBoundary fn={win.fn}><Body /></WindowBoundary>
        </WindowScope>
      </div>
      {!narrow && !win.max && RESIZE_EDGES.map((edge) => (
        <span key={edge} className={`tm-rz ${edge}`} aria-hidden="true" onPointerDown={(event) => { event.stopPropagation(); begin(event, edge); }} />
      ))}
    </section>
  );
}
