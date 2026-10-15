// NOTE thesis checklist: checks grade only from server metrics with their
// evidence, checks on missing sources say "cannot grade", the list and the
// notes stay in this browser (checks in their own store, notes in the
// existing research store).
import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/features/documents/queries", async () => ({ useWorkspaceQuery: (await import("./terminal-windows-b.harness")).resolve }));
vi.mock("../src/api/queries", () => ({ useRuntime: () => ({ data: { mode: "live", is_synthetic: false }, isError: false, isLoading: false }) }));

import { useDocumentStore } from "../src/features/documents/state";
import { useResearchStore } from "../src/features/research/store";
import { defaultPrefs } from "../src/terminal/layout";
import { useTerminalStore } from "../src/terminal/store";
import { NOTEWindow } from "../src/terminal/windows/NOTE";
import { THESIS_STORAGE_KEY, gradeCheck, useThesisStore, validThesis } from "../src/terminal/windows/thesis";
import { loadingEverywhere, metricsOut, renderWindow, resetRoutes, route, errorBox } from "./terminal-windows-b.harness";

const METRICS = /^\/api\/companies\/AAPL\/metrics\?mode=quarterly/;

beforeEach(() => {
  resetRoutes();
  localStorage.clear();
  useThesisStore.setState({ checks: {} });
  useResearchStore.getState().hydrate();
  useTerminalStore.setState({ ...defaultPrefs(), undo: [], history: [], toasts: [], helpOpen: false, flash: null });
  useDocumentStore.setState({ target: null });
});
afterEach(() => cleanup());

describe("gradeCheck", () => {
  const metrics = metricsOut("AAPL", "quarterly", { epsYoy: -0.02 }) as unknown as Parameters<typeof gradeCheck>[1];

  it("meets a percent threshold from the server ratio and cites its evidence", () => {
    expect(gradeCheck({ id: "a", metric: "revenue_yoy", op: ">=", threshold: 5 }, metrics)).toMatchObject({ state: "met", evidenceId: "DR", text: "Filed: 5.92% · Q3 FY2026" });
  });

  it("misses when the server value is on the wrong side", () => {
    expect(gradeCheck({ id: "a", metric: "eps_yoy", op: ">=", threshold: 0 }, metrics).state).toBe("missed");
    expect(gradeCheck({ id: "a", metric: "revenue_yoy", op: "<=", threshold: 5 }, metrics).state).toBe("missed");
  });

  it("compares percentage points and dollars directly", () => {
    expect(gradeCheck({ id: "a", metric: "gross_margin_yoy", op: ">=", threshold: 1 }, metrics).state).toBe("missed");
    expect(gradeCheck({ id: "a", metric: "eps", op: ">=", threshold: 1.5 }, metrics).state).toBe("met");
  });

  it("cannot grade a check whose source the product lacks", () => {
    expect(gradeCheck({ id: "a", metric: "eps_vs_consensus", op: ">=", threshold: 0 }, metrics)).toMatchObject({ state: "na", text: expect.stringContaining("Cannot grade: source not available") });
  });

  it("refuses to grade when the server declares a different unit than the threshold", () => {
    const relabelled = structuredClone(metrics)!;
    relabelled.rows.find((row) => row.key === "revenue")!.yoy.unit = "pp";
    expect(gradeCheck({ id: "a", metric: "revenue_yoy", op: ">=", threshold: 5 }, relabelled)).toMatchObject({
      state: "pend", evidenceId: null, text: 'Cannot grade: the server reports this value in "pp", not the ratio (shown as a percent) this check expects.' });
  });

  it("stays pending without metrics or without a filed value", () => {
    expect(gradeCheck({ id: "a", metric: "revenue_yoy", op: ">=", threshold: 0 }, undefined).state).toBe("pend");
    expect(gradeCheck({ id: "a", metric: "gross_margin", op: ">=", threshold: 40 }, metrics)).toMatchObject({ state: "pend", text: expect.stringContaining("Not filed for this quarter.") });
    expect(gradeCheck({ id: "a", metric: "op_margin", op: ">=", threshold: 0 }, metrics).state).toBe("pend");
  });
});

describe("thesis storage", () => {
  it("accepts only well-formed records", () => {
    expect(validThesis({ checks: { AAPL: [{ id: "c1", metric: "revenue_yoy", op: ">=", threshold: 3 }] } })).toBe(true);
    expect(validThesis({ checks: { AAPL: [{ id: "c1", metric: "made_up", op: ">=", threshold: 3 }] } })).toBe(false);
    expect(validThesis({ checks: { aapl: [] } })).toBe(false);
    expect(validThesis({ other: 1 })).toBe(false);
  });
});

describe("NOTE window", () => {
  it("grades the suggested checks and tallies them", () => {
    route(METRICS, { data: metricsOut("AAPL", "quarterly", { epsYoy: -0.02 }) });
    renderWindow(NOTEWindow, { fn: "NOTE" });
    expect(screen.getAllByRole("status")[0]).toHaveTextContent("2 met · 1 missed · 0 pending · 1 cannot grade");
    expect(screen.getByText(/Cannot grade: source not available \(consensus estimates/)).toBeInTheDocument();
  });

  it("opens a graded check's evidence in CF", () => {
    route(METRICS, { data: metricsOut() });
    renderWindow(NOTEWindow, { fn: "NOTE" });
    const check = screen.getByText("Revenue growth, latest quarter vs year-ago ≥ 0%").closest("li")!;
    fireEvent.click(within(check).getByRole("button", { name: /Open evidence DR in CF/ }));
    expect(useDocumentStore.getState().target).toMatchObject({ ticker: "AAPL", accession: "0000320193-26-000070", chunkId: 1207 });
  });

  it("adds, removes and resets checks, saved in this browser only", () => {
    route(METRICS, { data: metricsOut() });
    renderWindow(NOTEWindow, { fn: "NOTE" });
    fireEvent.change(screen.getByRole("combobox", { name: "Metric" }), { target: { value: "fcf_margin" } });
    fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "20" } });
    fireEvent.click(screen.getByRole("button", { name: "Add check" }));
    expect(screen.getByText("FCF margin, latest quarter ≥ 20%")).toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem(THESIS_STORAGE_KEY)!).state.checks.AAPL).toHaveLength(5);
    fireEvent.click(screen.getByRole("button", { name: "Remove check: FCF margin, latest quarter ≥ 20%" }));
    expect(screen.queryByText("FCF margin, latest quarter ≥ 20%")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Reset" }));
    expect(useThesisStore.getState().checks.AAPL).toBeUndefined();
  });

  it("refuses a check without a numeric threshold", () => {
    route(METRICS, { data: metricsOut() });
    renderWindow(NOTEWindow, { fn: "NOTE" });
    fireEvent.click(screen.getByRole("button", { name: "Add check" }));
    expect(screen.getByText("Enter a number for the threshold.")).toBeInTheDocument();
    expect(useThesisStore.getState().checks.AAPL).toBeUndefined();
  });

  it("keeps notes per issuer in the existing research store", () => {
    route(METRICS, { data: metricsOut() });
    renderWindow(NOTEWindow, { fn: "NOTE" });
    fireEvent.change(screen.getByRole("textbox", { name: "Research notes for AAPL" }), { target: { value: "Services margin carries the thesis." } });
    expect(useResearchStore.getState().notes.AAPL).toBe("Services margin carries the thesis.");
  });

  it("shows pending grades while loading and an error when the metrics fail", () => {
    loadingEverywhere();
    renderWindow(NOTEWindow, { fn: "NOTE" });
    expect(screen.getByText("Loading AAPL filed metrics to grade the checks…")).toBeInTheDocument();
    expect(screen.getAllByRole("status")[0]).toHaveTextContent("0 met · 0 missed · 3 pending · 1 cannot grade");
    cleanup();
    resetRoutes();
    route(METRICS, { isError: true });
    renderWindow(NOTEWindow, { fn: "NOTE" });
    expect(errorBox()).toHaveTextContent("AAPL filed metrics could not be loaded.");
  });
});
