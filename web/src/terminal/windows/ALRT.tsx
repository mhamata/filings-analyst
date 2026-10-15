// ALRT · Alerts (global, phase 8 D8.5). The research account's server inbox
// and rules: each alert names its rule, the filing with its SEC acceptance
// time, when it was discovered and created, what matched and what was
// checked, with a link to the filing. The inbox polls every 60 s while the
// page is visible and records "shown" (web) the first time a row is rendered
// on a visible page. Without a research account the browser-local rules from
// the classic workspace keep working, and this window says so.
import { useRuntime } from "../../api/queries";
import { MoveLocalRules, OwnerNote, ServerInbox, ServerRules, ServerWatchlists, useServerReady } from "../../features/alerts/ServerAlerts";
import { useAlertStore } from "../../features/alerts/store";
import { useTerminalStore } from "../store";
import { useWindowScope } from "../WindowScope";
import { Empty } from "./sharedB";
import type { AlertEvent } from "../../api/alerts";

const unreadEvent = (event: AlertEvent) => !event.read_at;

export function ALRTWindow() {
  const scope = useWindowScope();
  const runtime = useRuntime();
  const ready = useServerReady();
  const groupIssuer = useTerminalStore((state) => state.groups[scope.link]);
  const synthetic = runtime.data?.is_synthetic;
  const local = useAlertStore((state) => state.rules).filter((rule) => rule.synthetic === synthetic);
  const unreadOnly = scope.st.unread === true;

  return (
    <div className="wb">
      <OwnerNote />
      {ready ? (
        <>
          <label className="sa-check">
            <input type="checkbox" checked={unreadOnly} onChange={(event) => scope.setSt({ unread: event.target.checked })} />
            Unread alerts only
          </label>
          <ServerInbox heading="h2" filter={unreadOnly ? unreadEvent : undefined} />
          <ServerRules heading="h2" defaultTicker={groupIssuer ?? scope.issuer ?? ""} />
          <ServerWatchlists heading="h2" />
          <MoveLocalRules synthetic={synthetic} />
        </>
      ) : (
        <Empty>
          {local.length
            ? `${local.length} browser rule${local.length === 1 ? "" : "s"} keep running in the classic workspace while it is open.`
            : "No browser rules are saved for this data mode."}
          <a href="/">Manage browser alerts in the classic workspace</a>
        </Empty>
      )}
      <p className="wb-note">
        Server rules match filings accepted after the rule was created; nothing is back-filled. Delivery is this inbox (and desktop
        notifications in the desktop app); email and push are not connected. Service targets and measurements: <a href="/status">status</a>.
      </p>
    </div>
  );
}
