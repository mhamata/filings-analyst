import type { CSSProperties } from "react";

import { useOfflineState } from "./offlineState";

/** Says when the desktop app is showing pages saved on this computer. Figures
 *  keep their own as-of dates; this only names when the saved copy was fetched.
 *  Fixed-position, so it never shifts either shell's layout. */
export function OfflineBanner() {
  const { offline, fetchedAt } = useOfflineState();
  if (!offline) return null;
  const when = fetchedAt ? formatFetchedAt(fetchedAt) : "an earlier time";
  return (
    <div className="desktop-offline-banner" role="status" style={BANNER_STYLE}>
      Offline. Showing data saved on this computer at <time dateTime={fetchedAt ?? undefined}>{when}</time>.
    </div>
  );
}

function formatFetchedAt(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

const BANNER_STYLE: CSSProperties = {
  position: "fixed",
  top: 8,
  left: "50%",
  transform: "translateX(-50%)",
  zIndex: 1000,
  maxWidth: "calc(100vw - 32px)",
  padding: "6px 12px",
  borderRadius: 6,
  background: "#7A4B00",
  color: "#FFF8EC",
  font: "500 12px/1.4 system-ui, sans-serif",
  boxShadow: "0 2px 8px rgba(0, 0, 0, 0.3)",
};
