// D7.7 in the NOTE window: the server grader is used when the server has a
// work store; the browser grader is the fallback when it cannot be reached.
import { cleanup, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/features/documents/queries", async () => ({ useWorkspaceQuery: (await import("./terminal-windows-b.harness")).resolve }));
vi.mock("../src/api/queries", () => ({ useRuntime: () => ({ data: { mode: "live", is_synthetic: false }, isError: false, isLoading: false }) }));

import { useOwnerStore } from "../src/features/account/ownerStore";
import { useResearchStore } from "../src/features/research/store";
import { defaultPrefs } from "../src/terminal/layout";
import { useTerminalStore } from "../src/terminal/store";
import { NOTEWindow } from "../src/terminal/windows/NOTE";
import { serverChecks, SUGGESTED_CHECKS, useThesisStore } from "../src/terminal/windows/thesis";
import { metricsOut, renderWindow, resetRoutes, route } from "./terminal-windows-b.harness";

const METRICS = /^\/api\/companies\/AAPL\/metrics\?mode=quarterly/;
let OWNER = { enabled: true, durable: false, linked: false, created_at: null, record_count: 0, stored_chars: 0 };
let gradeReply: () => Response = () => new Response("{}", { status: 500 });
let gradeBodies: unknown[] = [];

function result(id: string, metric: string, state: "met" | "missed" | "na" | "pend", text: string) {
  return { id, metric, label: metric, comparator: ">=", threshold: 0, verdict: state === "na" ? "cannot_grade" : state, state, text, value: 0.1, unit: "ratio",
    period: "2026-04-01 to 2026-06-30", period_label: "Q3 FY2026", period_end: "2026-06-30", accession: "0000320193-26-000070", form: "10-Q", filed_at: "2026-07-31",
    evidence_id: state === "na" ? null : "DR", reason: null };
}

beforeEach(() => {
  resetRoutes();
  localStorage.clear();
  gradeBodies = [];
  OWNER = { ...OWNER, enabled: true };
  useThesisStore.setState({ checks: {} });
  useResearchStore.getState().hydrate();
  useOwnerStore.setState({ status: null, unavailable: false });
  useTerminalStore.setState({ ...defaultPrefs(), undo: [], history: [], toasts: [], helpOpen: false, flash: null });
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/work/owner") return new Response(JSON.stringify(OWNER), { status: 200 });
    if (url === "/api/work/thesis/grade") { gradeBodies.push(JSON.parse(init!.body as string)); return gradeReply(); }
    return new Response("{}", { status: 404 });
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("NOTE server grading", () => {
  it("shows the server grader's verdicts for the current checks", async () => {
    gradeReply = () => new Response(JSON.stringify({ graded_at: "2026-10-15T12:30:00Z", ticker: "AAPL", is_synthetic: false, results: [
      result("s1", "revenue_yoy", "missed", "Filed: 1.00% · server"), result("s2", "gross_margin_yoy", "met", "Filed: +1.00 pp · server"),
      result("s3", "eps_yoy", "met", "Filed: 2.00% · server"), result("s4", "revenue_vs_consensus", "na", "Cannot grade: source not available (server)."),
    ] }), { status: 200 });
    route(METRICS, { data: metricsOut("AAPL", "quarterly", { epsYoy: -0.02 }) });
    renderWindow(NOTEWindow, { fn: "NOTE" });
    expect(await screen.findByText("Graded on the server at 2026-10-15 12:30 UTC.")).toBeInTheDocument();
    expect(screen.getAllByRole("status")[0]).toHaveTextContent("2 met · 1 missed · 0 pending · 1 cannot grade");
    expect(screen.getByText("Filed: 1.00% · server")).toBeInTheDocument();
    expect(gradeBodies[0]).toStrictEqual({ ticker: "AAPL", checks: serverChecks(SUGGESTED_CHECKS) });
  });

  it("falls back to the browser grader when the server grader fails", async () => {
    gradeReply = () => new Response(JSON.stringify({ error: { code: "internal", message: "down" } }), { status: 500 });
    route(METRICS, { data: metricsOut("AAPL", "quarterly", { epsYoy: -0.02 }) });
    renderWindow(NOTEWindow, { fn: "NOTE" });
    expect(await screen.findByText(/Server grading unavailable; graded in this browser/)).toBeInTheDocument();
    expect(screen.getAllByRole("status")[0]).toHaveTextContent("2 met · 1 missed · 0 pending · 1 cannot grade");
    expect(screen.getByText("Filed: 5.92% · Q3 FY2026")).toBeInTheDocument();
  });

  it("grades in the browser when the server has no work store", async () => {
    OWNER = { ...OWNER, enabled: false };
    route(METRICS, { data: metricsOut() });
    renderWindow(NOTEWindow, { fn: "NOTE" });
    await waitFor(() => expect(screen.getByText("Filed: 5.92% · Q3 FY2026")).toBeInTheDocument());
    expect(gradeBodies).toHaveLength(0);
  });
});
