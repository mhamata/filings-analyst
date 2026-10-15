// The research-account owner state this browser knows about (D7.1). The
// owner cookie is HttpOnly, so the state always comes from GET /api/work/owner.
// Nothing here is persisted: the recovery key is never stored by the app.
import { create } from "zustand";

import { getOwner, type OwnerStatus } from "../../api/work";

interface OwnerState {
  status: OwnerStatus | null;
  /** True after a refresh failed (no server, network error). */
  unavailable: boolean;
  refresh: () => Promise<OwnerStatus | null>;
  setStatus: (status: OwnerStatus | null) => void;
}

let inFlight: Promise<OwnerStatus | null> | null = null;

export const useOwnerStore = create<OwnerState>((set) => ({
  status: null,
  unavailable: false,
  refresh: () => {
    // Concurrent callers share one request.
    inFlight ??= getOwner()
      .then((status) => { set({ status, unavailable: false }); return status; })
      .catch(() => { set({ status: null, unavailable: true }); return null; })
      .finally(() => { inFlight = null; });
    return inFlight;
  },
  setStatus: (status) => set({ status, unavailable: false }),
}));

/** The known owner state, fetched once when nothing is known yet. */
export async function ensureOwner(): Promise<OwnerStatus | null> {
  const known = useOwnerStore.getState().status;
  return known ?? useOwnerStore.getState().refresh();
}

/** Whether records can be saved to an account from this device now. */
export const accountReady = (status: OwnerStatus | null): boolean => Boolean(status?.enabled && status.linked);
