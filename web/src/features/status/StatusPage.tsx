// The public status page at /status (phase 8, D8.6). It renders every
// component GET /api/status reports, in the server's order, with its state,
// measured value, SLO target and measurement time. A component the server did
// not measure stays visible and says "unmeasured"; nothing is filled in here.
import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";

import { COMPONENT_ORDER, fetchStatus, STATUS_PATH, type ComponentState, type StatusComponent } from "../../api/status";
import { useAppStore } from "../../state/store";
import { useAppearance } from "../../theme/useAppearance";
import "./status.css";

export const COMPONENT_LABEL: Readonly<Record<string, string>> = {
  api: "API",
  api_availability: "API availability (monthly, external probe)",
  database: "Database",
  freshness_8k: "8-K freshness",
  freshness_periodic: "10-Q and 10-K freshness",
  watcher: "Filing watcher",
  alert_evaluator: "Alert evaluator",
  alert_cursor_lag: "Alert evaluation backlog",
  alert_creation: "Alert creation (SEC accepted → alert created)",
  alert_display: "Alert display (alert created → shown)",
  answer_capacity: "Answer capacity",
};

export const STATE_LABEL: Readonly<Record<ComponentState, string>> = {
  ok: "Meeting target",
  breached: "Target breached",
  saturated: "Saturated",
  unavailable: "Unavailable",
  unmeasured: "Unmeasured",
};

const humanKey = (key: string) => key.replace(/_/g, " ");

/** A measured value or target as plain text, exactly as the server sent it. */
export function valueText(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) return value.map(valueText).join(", ");
  if (typeof value === "object") {
    return Object.entries(value as Record<string, unknown>)
      .map(([key, entry]) => `${humanKey(key)}: ${entry !== null && typeof entry === "object" ? JSON.stringify(entry) : valueText(entry)}`)
      .join(" · ");
  }
  return String(value);
}

/** Server order first, then any component this page does not know yet. */
export function orderedComponents(components: Record<string, StatusComponent>): [string, StatusComponent][] {
  const known = COMPONENT_ORDER.filter((name) => name in components).map((name) => [name, components[name]] as [string, StatusComponent]);
  const extra = Object.entries(components).filter(([name]) => !(COMPONENT_ORDER as readonly string[]).includes(name));
  return [...known, ...extra];
}

const utc = (value: string | null | undefined) => (value ? `${value.replace("T", " ").replace(/\.\d+/, "").replace(/Z$|\+00:00$/, "")} UTC` : null);

function ComponentCard({ name, component }: { name: string; component: StatusComponent }) {
  const unmeasured = component.value === "unmeasured" || component.state === "unmeasured";
  return (
    <li className={`st-card ${component.state}`} aria-label={`${COMPONENT_LABEL[name] ?? humanKey(name)}: ${STATE_LABEL[component.state] ?? component.state}`}>
      <div className="st-card-h">
        <h2>{COMPONENT_LABEL[name] ?? humanKey(name)}</h2>
        <span className={`st-state ${component.state}`}>{STATE_LABEL[component.state] ?? component.state}</span>
      </div>
      <dl>
        <dt>Value</dt><dd className={unmeasured ? "st-unmeasured" : undefined}>{unmeasured ? "unmeasured" : valueText(component.value)}</dd>
        <dt>Target</dt><dd>{valueText(component.target)}</dd>
        <dt>Measured at</dt><dd>{utc(component.measured_at) ?? "not measured"}</dd>
      </dl>
      {component.detail && <p className="st-detail">{component.detail}</p>}
    </li>
  );
}

export default function StatusPage() {
  const theme = useAppStore((state) => state.theme);
  const density = useAppStore((state) => state.density);
  useAppearance(theme, density);
  useEffect(() => {
    const previous = document.title;
    document.title = "Filings Analyst · Status";
    return () => { document.title = previous; };
  }, []);
  const status = useQuery({ queryKey: ["status"], queryFn: ({ signal }) => fetchStatus(signal), refetchInterval: 30_000, retry: false });
  const data = status.data;

  return (
    <main className="st-page">
      <header className="st-top">
        <div>
          <h1>Filings Analyst status</h1>
          <p className="st-note">Each component is held to a written service target. Values come from the server&apos;s own measurements; a component that is
            not measured says so.</p>
        </div>
        <nav aria-label="Status page links" className="st-links"><a href="/">Workspace</a><a href="/terminal">Terminal</a></nav>
      </header>
      {status.isLoading && <p role="status" className="st-note">Loading the service status…</p>}
      {status.isError && (
        <div role="alert" className="st-error">
          The status could not be loaded from {STATUS_PATH}. {status.error instanceof Error ? status.error.message : ""}{" "}
          <button type="button" onClick={() => void status.refetch()}>Retry</button>
        </div>
      )}
      {data && (
        <>
          <section aria-label="Summary" className="st-summary">
            <p><b className={`st-overall ${data.overall}`}>{data.overall === "ok" ? "All measured targets met" : "Degraded"}</b>
              {" "}· mode {data.mode} · generated {utc(data.generated_at)}</p>
            <p className="st-note">Targets, measurement sources, windows and error budgets: <span className="st-mono">{data.slo_document}</span>.
              Refreshes every 30 seconds.</p>
          </section>
          <ul className="st-grid" aria-label="Service components">
            {orderedComponents(data.components).map(([name, component]) => <ComponentCard key={name} name={name} component={component} />)}
          </ul>
        </>
      )}
    </main>
  );
}
