// D9 ticker seam: every window renders inside a WindowScope that carries its
// effective issuer (pin || groups[link]), its saved state and an updater.
// Window components read the issuer from here and pass it to query hooks
// explicitly; they never read the classic workspace's single ticker.
import { createContext, useContext, type ReactNode } from "react";

import { useAppStore } from "../state/store";

import type { FnCode, GroupId } from "./catalog";
import type { WindowState } from "./layout";

export interface WindowScopeValue {
  uid: string;
  fn: FnCode;
  /** The issuer this window shows: its pin, else its group's issuer. */
  issuer: string;
  /** Global windows (QM, CAL, ECO) list every issuer. */
  global: boolean;
  link: GroupId;
  pin: string | null;
  st: WindowState;
  setSt: (patch: WindowState) => void;
}

const WindowScopeContext = createContext<WindowScopeValue | null>(null);

export function WindowScope({ value, children }: { value: WindowScopeValue; children: ReactNode }) {
  return <WindowScopeContext.Provider value={value}>{children}</WindowScopeContext.Provider>;
}

export function useWindowScope(): WindowScopeValue {
  const scope = useContext(WindowScopeContext);
  if (!scope) throw new Error("useWindowScope must be used inside a terminal window.");
  return scope;
}

/** The window's scope, or null outside a terminal window (classic hosting). */
export function useOptionalWindowScope(): WindowScopeValue | null {
  return useContext(WindowScopeContext);
}

/** D9: the issuer a hosted classic component shows. Inside a terminal window it
 *  is the window's issuer; in the classic workspace it is the global ticker. */
export function useActiveTicker(): string {
  const scope = useContext(WindowScopeContext);
  const ticker = useAppStore((state) => state.ticker);
  return scope ? scope.issuer : ticker;
}
