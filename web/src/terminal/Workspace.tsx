// The 24 x 12 workspace of the current page: windows placed in percent of its
// size, a snap ghost and a dot grid that exist only while dragging, and the
// link-group menu. A ResizeObserver keeps the cell size for the dot grid and
// for choosing the split axis.
import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";

import { FUNCTIONS, GROUPS, GROUP_NAME } from "./catalog";
import { COLS, ROWS, effectiveIssuer } from "./layout";
import { useTerminalStore } from "./store";
import { WindowFrame } from "./WindowFrame";

interface MenuState { uid: string; left: number; top: number; anchor: HTMLElement }

export function Workspace({ narrow, tabId }: { narrow: boolean; tabId: string }) {
  const area = useRef<HTMLDivElement>(null);
  const ghost = useRef<HTMLDivElement>(null);
  const [dragging, setDragging] = useState<string | null>(null);
  const [menu, setMenu] = useState<MenuState | null>(null);
  const page = useTerminalStore((state) => state.page);
  const layout = useTerminalStore((state) => state.pages[state.page]);
  const groups = useTerminalStore((state) => state.groups);

  useLayoutEffect(() => {
    const element = area.current;
    if (!element) return;
    const measure = () => {
      const cw = element.clientWidth / COLS;
      const ch = element.clientHeight / ROWS;
      element.style.setProperty("--cw", `${cw}px`);
      element.style.setProperty("--ch", `${ch}px`);
      if (cw > 0 && ch > 0) useTerminalStore.getState().setCellAspect(cw / ch);
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    let frame = 0;
    const observer = new ResizeObserver(() => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(measure);
    });
    observer.observe(element);
    return () => { cancelAnimationFrame(frame); observer.disconnect(); };
  }, []);

  // A page change closes any open menu.
  useEffect(() => { setMenu(null); }, [page]);

  const openMenu = (uid: string, anchor: HTMLElement) => {
    if (menu?.uid === uid) { setMenu(null); return; }
    const box = anchor.getBoundingClientRect();
    setMenu({ uid, anchor, left: Math.max(8, Math.min(window.innerWidth - 248, box.left)), top: box.bottom + 4 });
  };

  return (
    <div
      ref={area}
      id="tm-ws"
      className={`tm-ws${dragging ? " dragging" : ""}`}
      role="tabpanel"
      aria-labelledby={tabId}
    >
      <div ref={ghost} className="tm-ghost" hidden aria-hidden="true" />
      {layout.wins.map((win) => (
        <WindowFrame
          key={win.uid}
          win={win}
          issuer={effectiveIssuer(win, groups)}
          focused={win.uid === layout.focus}
          narrow={narrow}
          menuOpen={menu?.uid === win.uid}
          workspace={area}
          ghost={ghost}
          onDragging={setDragging}
          onLinkMenu={openMenu}
        />
      ))}
      {layout.wins.length === 0 && (
        <p className="tm-empty">No windows on this page. Type a function such as <b className="mono">DES</b> in the command line, or press Undo.</p>
      )}
      {menu && <LinkMenu menu={menu} onClose={(restoreFocus) => {
        const anchor = menu.anchor;
        setMenu(null);
        if (restoreFocus && anchor.isConnected) anchor.focus();
      }} />}
    </div>
  );
}

function LinkMenu({ menu, onClose }: { menu: MenuState; onClose: (restoreFocus: boolean) => void }) {
  const root = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  const win = useTerminalStore((state) => state.pages[state.page].wins.find((candidate) => candidate.uid === menu.uid));
  const groups = useTerminalStore((state) => state.groups);

  useEffect(() => {
    root.current?.querySelector<HTMLButtonElement>("button")?.focus();
    const onPointer = (event: PointerEvent) => {
      if (root.current?.contains(event.target as Node) || menu.anchor.contains(event.target as Node)) return;
      close.current(false);
    };
    document.addEventListener("pointerdown", onPointer);
    return () => document.removeEventListener("pointerdown", onPointer);
  }, [menu.anchor]);

  if (!win) return null;
  const def = FUNCTIONS[win.fn];
  const issuer = effectiveIssuer(win, groups);
  const store = useTerminalStore.getState;

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const items = Array.from(root.current?.querySelectorAll<HTMLButtonElement>("button") ?? []);
    const index = items.indexOf(document.activeElement as HTMLButtonElement);
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); onClose(true); return; }
    if (event.key === "Tab") { onClose(false); return; }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      items[(index + step + items.length) % items.length]?.focus();
    }
    if (event.key === "Home") { event.preventDefault(); items[0]?.focus(); }
    if (event.key === "End") { event.preventDefault(); items.at(-1)?.focus(); }
  };

  return (
    <div ref={root} className="tm-menu" role="menu" aria-label={`Link ${win.fn} to a group`} style={{ left: menu.left, top: menu.top }} onKeyDown={onKeyDown}>
      <div className="tm-mh" aria-hidden="true">Link {win.fn} to a group</div>
      {GROUPS.map((group) => {
        const checked = !win.pin && win.link === group;
        return (
          <button key={group} type="button" role="menuitemradio" aria-checked={checked} tabIndex={-1}
            onClick={() => { store().setLink(win.uid, group); onClose(true); }}>
            <span className={`tm-dot ${group}`} aria-hidden="true" /> {GROUP_NAME[group]} · <b>{groups[group]}</b>{checked ? <span aria-hidden="true"> ✓</span> : null}
          </button>
        );
      })}
      {!def.global && <>
        <div className="tm-sep" role="separator" />
        <button type="button" role="menuitemcheckbox" aria-checked={Boolean(win.pin)} tabIndex={-1}
          onClick={() => { store().togglePin(win.uid); onClose(true); }}>
          {win.pin ? `Pinned to ${issuer} · unpin` : `Pin to ${issuer} (stop following)`}
        </button>
      </>}
    </div>
  );
}
