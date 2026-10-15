// The public service status (phase 8, D8.6): GET /api/status needs no session
// or research account and is cacheable for 30 s. Each component reports its
// state, measured value, SLO target and measurement time; a value the server
// did not measure is the string "unmeasured" with measured_at null.
import { api } from "./client";
import type { components } from "./types";

export type ServiceStatus = components["schemas"]["StatusOut"];
export type StatusComponent = components["schemas"]["StatusComponentOut"];
export type ComponentState = StatusComponent["state"];

export const STATUS_PATH = "/api/status";

/** The server's component order (S8 server report §3); unknown names follow. */
export const COMPONENT_ORDER = [
  "api", "api_availability", "database", "freshness_8k", "freshness_periodic", "watcher",
  "alert_evaluator", "alert_cursor_lag", "alert_creation", "alert_display", "answer_capacity",
] as const;

export const fetchStatus = (signal?: AbortSignal) => api<ServiceStatus>(STATUS_PATH, { signal });
