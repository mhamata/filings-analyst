// The desktop app's offline marker (docs/desktop/PHASE-6-SPEC.md, D6.4). The
// desktop proxy serves a saved copy of a read-only page when the service cannot
// be reached and marks it `X-FA-Desktop-Cache: offline; fetched-at=<RFC 3339>`.
// In the browser the header never appears, so this state stays online.

import { useSyncExternalStore } from "react";

export const DESKTOP_CACHE_HEADER = "X-FA-Desktop-Cache";

export interface OfflineState {
  offline: boolean;
  /** The oldest save time among the copies shown while offline (RFC 3339 UTC). */
  fetchedAt: string | null;
}

const ONLINE: OfflineState = { offline: false, fetchedAt: null };
let state: OfflineState = ONLINE;
const listeners = new Set<() => void>();

function publish(next: OfflineState): void {
  if (next.offline === state.offline && next.fetchedAt === state.fetchedAt) return;
  state = next;
  listeners.forEach((listener) => listener());
}

/** Parse `offline; fetched-at=2026-10-15T08:00:00Z`; anything else is null. */
export function parseOfflineMarker(value: string | null): string | null | undefined {
  if (!value) return undefined;
  const [kind, ...attributes] = value.split(";").map((part) => part.trim());
  if (kind !== "offline") return undefined;
  const fetched = attributes.find((part) => part.startsWith("fetched-at="));
  return fetched ? fetched.slice("fetched-at=".length) : null;
}

/** Record one API response: an offline copy marks the app offline; any other
 *  successful response means the service answered, so the marker clears. */
export function noteDesktopCacheResponse(response: Pick<Response, "ok" | "headers">): void {
  const fetchedAt = parseOfflineMarker(response.headers.get(DESKTOP_CACHE_HEADER));
  if (fetchedAt !== undefined) {
    const oldest = state.fetchedAt && fetchedAt && state.fetchedAt < fetchedAt ? state.fetchedAt : fetchedAt ?? state.fetchedAt;
    publish({ offline: true, fetchedAt: oldest });
    return;
  }
  if (response.ok) publish(ONLINE);
}

export function getOfflineState(): OfflineState {
  return state;
}

export function resetOfflineState(): void {
  publish(ONLINE);
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useOfflineState(): OfflineState {
  return useSyncExternalStore(subscribe, getOfflineState, getOfflineState);
}
