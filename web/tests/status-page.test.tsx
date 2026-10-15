// D8.6 /status: every component from GET /api/status renders with its state,
// value, target and measurement time; "unmeasured" stays visible as
// unmeasured; a breach is named; a failed read says so.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ServiceStatus } from "../src/api/status";
import StatusPage, { orderedComponents, valueText } from "../src/features/status/StatusPage";
import { isStatusPath } from "../src/features/status/route";

const unmeasured = { state: "unmeasured" as const, measured_at: null, value: "unmeasured", target: { availability_percent: 99.5 }, detail: "Needs an external probe (G10)." };

function status(): ServiceStatus {
  return {
    generated_at: "2026-10-15T21:00:00Z", mode: "demo", overall: "degraded", slo_document: "docs/monitoring/SLO.md",
    components: {
      answer_capacity: { state: "ok", measured_at: "2026-10-15T21:00:00Z", value: { available_slots: 3, max_concurrency: 4 }, target: { available_slots_min: 1 } },
      api: { state: "ok", measured_at: "2026-10-15T21:00:00Z", value: "responding", target: { responding: true } },
      api_availability: unmeasured,
      freshness_8k: { state: "breached", measured_at: "2026-10-15T20:59:00Z", value: { p50_minutes: 30, p95_minutes: 95 }, target: { p95_minutes: 60 } },
      alert_display: { state: "unavailable", measured_at: null, value: "unmeasured", target: null, detail: "Alert tables are not migrated." },
      future_component: { state: "ok", measured_at: "2026-10-15T21:00:00Z", value: 1, target: 1 },
    },
  };
}

let response: () => Response;

beforeEach(() => {
  response = () => new Response(JSON.stringify(status()), { status: 200, headers: { "Content-Type": "application/json" } });
  vi.stubGlobal("fetch", vi.fn(async () => response()));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const renderPage = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><StatusPage /></QueryClientProvider>);
const card = (name: RegExp) => screen.getByRole("listitem", { name });

describe("/status", () => {
  it("answers /status only", () => {
    expect(isStatusPath("/status")).toBe(true);
    expect(isStatusPath("/status/")).toBe(true);
    expect(isStatusPath("/statuses")).toBe(false);
    expect(isStatusPath("/terminal/status")).toBe(false);
  });

  it("renders every component in the server's order, unknown ones last", async () => {
    renderPage();
    const list = await screen.findByRole("list", { name: "Service components" });
    expect(within(list).getAllByRole("listitem").map((item) => item.querySelector("h2")?.textContent)).toEqual([
      "API", "API availability (monthly, external probe)", "8-K freshness", "Alert display (alert created → shown)", "Answer capacity", "future component",
    ]);
  });

  it("shows state, value, target and measured time for a measured component", async () => {
    renderPage();
    await screen.findByRole("list", { name: "Service components" });
    const item = card(/^Answer capacity: Meeting target/);
    expect(item).toHaveTextContent("available slots: 3 · max concurrency: 4");
    expect(item).toHaveTextContent("available slots min: 1");
    expect(item).toHaveTextContent("2026-10-15 21:00:00 UTC");
  });

  it("keeps an unmeasured component visible as unmeasured with no measurement time", async () => {
    renderPage();
    await screen.findByRole("list", { name: "Service components" });
    const item = card(/^API availability .*: Unmeasured/);
    expect(item).toHaveTextContent("Valueunmeasured");
    expect(item).toHaveTextContent("Measured atnot measured");
    expect(item).toHaveTextContent("availability percent: 99.5");
    expect(item).toHaveTextContent("Needs an external probe (G10).");
  });

  it("names a breached target and an unavailable component", async () => {
    renderPage();
    await screen.findByRole("list", { name: "Service components" });
    expect(card(/^8-K freshness: Target breached/)).toHaveTextContent("p95 minutes: 95");
    expect(card(/^Alert display .*: Unavailable/)).toHaveTextContent("Valueunmeasured");
    expect(screen.getByText("Degraded")).toBeInTheDocument();
    expect(screen.getByText(/mode demo/)).toBeInTheDocument();
  });

  it("says the status could not be loaded when the read fails", async () => {
    response = () => new Response(JSON.stringify({ error: { code: "down", message: "Service unavailable" } }), { status: 503 });
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("The status could not be loaded from /api/status.");
  });

  it("formats values exactly as sent", () => {
    expect(valueText("unmeasured")).toBe("unmeasured");
    expect(valueText({ age_minutes: 1.5, last_finished_at: "2026-10-15T20:58:30Z" })).toBe("age minutes: 1.5 · last finished at: 2026-10-15T20:58:30Z");
    expect(valueText(null)).toBe("—");
    expect(orderedComponents({ zeta: unmeasured, api: unmeasured }).map(([name]) => name)).toEqual(["api", "zeta"]);
  });
});
