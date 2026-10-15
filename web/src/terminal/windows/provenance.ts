// Compact provenance text for server figures built from dated inputs (A12
// check 1). A multiple such as P/E is one number, but its source is every
// input: the market observation time and each filed input's evidence id and
// period. These helpers only format what the server sent; nothing here
// computes a financial value.
import type { ValuationPerformanceOut } from "../../features/company-metrics/models";

type Input = ValuationPerformanceOut["valuations"][number]["inputs"][number];

const NEW_YORK = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York", month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short",
});

/** A server timestamp in New York time, or "time unavailable". */
export function observedText(value: string | null | undefined): string {
  if (!value || !Number.isFinite(Date.parse(value))) return "time unavailable";
  return NEW_YORK.format(new Date(value));
}

/** A filed input's period: "start to end", "as of end", or "period unavailable". */
export function periodText(start: string | null | undefined, end: string | null | undefined): string {
  if (start && end) return `${start} to ${end}`;
  return end ? `as of ${end}` : "period unavailable";
}

/**
 * One line naming every input behind a figure, e.g.
 * "quote Oct 14, 2026, 4:00 PM EDT · F7 2024-09-29 to 2025-09-27".
 * Market inputs that share one observation time are named once.
 */
export function inputsProvenance(inputs: readonly Input[]): string {
  const parts: string[] = [];
  const seen = new Set<string>();
  for (const input of inputs) {
    const part = input.source_kind === "market"
      ? `quote ${input.observed_at ? observedText(input.observed_at) : "observation time unavailable"}`
      : `${input.evidence_id ?? "no evidence id"} ${periodText(input.period_start, input.period_end)}`;
    if (seen.has(part)) continue;
    seen.add(part);
    parts.push(part);
  }
  return parts.length ? parts.join(" · ") : "no inputs supplied";
}

/** The host of an https source URL, used as its visible name. */
export function sourceHost(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" ? parsed.hostname.replace(/^www\./, "") : null;
  } catch {
    return null;
  }
}
