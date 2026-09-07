// Calendar schedules are display context. They never become filing evidence.
import type { CalendarMetricEvidence } from "./CalendarContextDetails";
import type { components } from "../../api/types";

export interface EarningsAnnouncement {
  source: components["schemas"]["FilingIdentity"]; chunk_id: number; source_excerpt: string; source_sha256: string;
  release_date: string; release_session: "Before open" | "After close" | "Time unannounced";
  fiscal_period: string | null; checked_at: string; date_note: string;
}

export interface EarningsEvent {
  id: string;
  ticker: string;
  company: string;
  date: string;
  time: "Before open" | "After close" | "Reported" | "Time unannounced";
  fiscal_period: string;
  context_period: string | null;
  status: "confirmed" | "expected" | "reported";
  revenue_b: number | null;
  revenue_yoy: number | null;
  eps: number | null;
  growth_streak: number | null;
  new_risks: number | null;
  expected_filings: string | null;
  source_url: string | null;
  source_name?: string | null;
  retrieved_at?: string | null;
  data_note?: string | null;
  date_end?: string | null;
  context_source_url?: string | null;
  context_source_name?: string | null;
  context_evidence?: CalendarMetricEvidence[];
  growth_streak_basis?: "exact" | "at_least" | "unavailable";
  growth_streak_note?: string | null;
  announcement?: EarningsAnnouncement | null;
  provider_estimate?: { date: string; date_end: string | null; source_url: string | null; source_name: string | null; retrieved_at: string | null } | null;
}

export interface EconomicEvent {
  id: string;
  date: string;
  time: string;
  title: string;
  agency: string;
  importance: "high" | "medium" | "low";
  previous: string | null;
  description: string;
  topic: string;
  exposed_tickers: string[];
  source_url: string | null;
  source_name?: string | null;
  retrieved_at?: string | null;
  data_note?: string | null;
  importance_basis?: "editorial";
  previous_reason?: string | null;
  actual?: string | null;
  actual_reason?: string | null;
}

export interface CalendarOut {
  earnings: EarningsEvent[];
  economic: EconomicEvent[];
  source: string;
  availability: "healthy" | "degraded" | "unavailable";
  is_synthetic: boolean;
  message: string;
  as_of: string;
  timezone: string;
  feeds?: { id: string; name: string; source_url: string; availability: "healthy" | "degraded" | "unavailable"; event_count: number; checked_at: string; message: string; source_updated_at?: string | null }[];
  coverage_start?: string | null;
  coverage_end?: string | null;
}

export type CalendarKind = "earnings" | "economic";

// Date-only schedules must not move a day when viewed west of UTC, or when
// daylight-saving time changes. Arithmetic is on UTC calendar dates only.
export function addDays(date: string, count: number): string {
  const value = new Date(`${date}T12:00:00Z`);
  value.setUTCDate(value.getUTCDate() + count);
  return value.toISOString().slice(0, 10);
}

export function mondayOf(date: string): string {
  const day = new Date(`${date}T12:00:00Z`).getUTCDay();
  return addDays(date, -((day + 6) % 7));
}

export function dateLabel(date: string, weekday = false): string {
  return new Date(`${date}T12:00:00Z`).toLocaleDateString("en-US", {
    timeZone: "UTC", month: "short", day: "numeric",
    ...(weekday ? { weekday: "short" as const } : { year: "numeric" as const }),
  });
}

export function inWeek(date: string, monday: string): boolean {
  return date >= monday && date < addDays(monday, 7);
}
