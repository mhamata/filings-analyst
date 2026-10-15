// FA · Financial statements: GAAP values from /financials with start–end
// column dates (A12), per-cell evidence id, derived flag and formula on
// hover, focus or selection, the server's data notes, the ADJ notice (A4),
// and loading, error, empty and unavailable states.
import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useDocumentStore } from "../src/features/documents/state";
import { FAWindow } from "../src/terminal/windows/FA";
import { useTerminalStore } from "../src/terminal/store";
import { ACCESSION, fail, financials, installApi, PENDING, renderWindow, runtime, storeWindow } from "./terminal-windows-a-fixtures";

beforeEach(() => { localStorage.clear(); useDocumentStore.setState({ target: null }); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("FA window", () => {
  it("shows quarterly GAAP columns newest first with start–end dates and the server's notes", async () => {
    installApi({ "/api/runtime": runtime, "/api/companies/AAPL/financials": financials() });
    renderWindow(<FAWindow />, { fn: "FA", st: { per: "Q", stmt: "IS" } });
    const table = await screen.findByRole("table");
    const headers = within(table).getAllByRole("columnheader").map((cell) => cell.textContent);
    expect(headers).toEqual(["Line item", "Q3 FY20262026-03-29 to 2026-06-27", "Q2 FY20262025-12-28 to 2026-03-28"]);
    expect(within(table).getByRole("button", { name: /Revenue, Q3 FY2026: 94,040\. Evidence F-2026-06-27/ })).toBeInTheDocument();
    expect(screen.getByText(/Data notes from the server \(2\)/)).toBeInTheDocument();
    expect(screen.getByText("Annual columns are separate filed observations, never sums of quarters.")).toBeInTheDocument();
    expect(screen.queryByText(/Adjusted basis not available/)).not.toBeInTheDocument();
  });

  it("keeps each cell's evidence id, derived flag and formula on hover, focus and selection", async () => {
    installApi({ "/api/runtime": runtime, "/api/companies/AAPL/financials": financials() });
    storeWindow("FA", "company");
    renderWindow(<FAWindow />, { fn: "FA" });
    const derived = await screen.findByRole("button", { name: /Gross profit, Q3 FY2026: 43,880, derived\. Evidence D-gp-q3/ });
    expect(derived).toHaveAttribute("title", expect.stringContaining("derived: Revenue − cost of revenue"));
    expect(derived).toHaveAttribute("title", expect.stringContaining("evidence D-gp-q3"));
    fireEvent.focus(derived);
    expect(screen.getByText("Revenue − cost of revenue")).toBeInTheDocument();
    expect(screen.getByText(/evidence D-gp-q3 · derived/)).toBeInTheDocument();
    expect(screen.getByText("F-2026-06-27, F-cost-q3")).toBeInTheDocument();

    const revenue = screen.getByRole("button", { name: /Revenue, Q3 FY2026/ });
    fireEvent.click(revenue);
    expect(revenue).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "Open filing in CF" }));
    expect(useDocumentStore.getState().target).toMatchObject({ ticker: "AAPL", accession: ACCESSION });
    const state = useTerminalStore.getState();
    expect(state.pages.company.wins.some((win) => win.fn === "CF")).toBe(true);
    expect(screen.getByTitle("Cost of revenue was not filed for this quarter.")).toHaveTextContent("—");
  });

  it("keeps a keyboard-focused cell's evidence id visible when the pointer moves away (A12)", async () => {
    installApi({ "/api/runtime": runtime, "/api/companies/AAPL/financials": financials() });
    renderWindow(<FAWindow />, { fn: "FA" });
    const derived = await screen.findByRole("button", { name: /Gross profit, Q3 FY2026: 43,880, derived\. Evidence D-gp-q3/ });
    fireEvent.focus(derived);
    const inspector = document.getElementById(derived.getAttribute("aria-describedby")!)!;
    expect(inspector).toHaveTextContent("evidence D-gp-q3 · derived");
    fireEvent.mouseEnter(screen.getByRole("button", { name: /Revenue, Q2 FY2026/ }));
    fireEvent.mouseLeave(screen.getByRole("region", { name: "Income statement table" }));
    expect(inspector).toHaveTextContent("evidence D-gp-q3 · derived");
  });

  it("opens annual columns and passes statement and period choices to the window state", async () => {
    installApi({ "/api/runtime": runtime, "/api/companies/AAPL/financials": financials() });
    const { scope } = renderWindow(<FAWindow />, { fn: "FA", st: { per: "A" } });
    const table = await screen.findByRole("table");
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(["Line item", "FY20252024-09-29 to 2025-09-27"]);
    fireEvent.click(within(screen.getByRole("group", { name: "Statement" })).getByRole("button", { name: "Balance sheet" }));
    expect(scope.setSt).toHaveBeenCalledWith({ stmt: "BS" });
    fireEvent.click(within(screen.getByRole("group", { name: "Basis" })).getByRole("button", { name: "Adjusted" }));
    expect(scope.setSt).toHaveBeenCalledWith({ basis: "ADJ" });
  });

  it("shows GAAP with a visible adjusted-basis notice when ADJ is requested (A4)", async () => {
    installApi({ "/api/runtime": runtime, "/api/companies/AAPL/financials": financials() });
    renderWindow(<FAWindow />, { fn: "FA", st: { per: "Q", basis: "ADJ" } });
    const notice = screen.getByRole("note");
    expect(notice).toHaveTextContent("Adjusted basis not available.");
    expect(notice).toHaveTextContent("Showing GAAP as reported.");
    expect(within(screen.getByRole("group", { name: "Basis" })).getByRole("button", { name: "Adjusted" })).toHaveAttribute("aria-pressed", "true");
    expect(await screen.findByText(/Income statement · GAAP as reported/)).toBeInTheDocument();
  });

  it("shows the empty state for a statement the source does not have", async () => {
    installApi({ "/api/runtime": runtime, "/api/companies/AAPL/financials": financials() });
    renderWindow(<FAWindow />, { fn: "FA", st: { stmt: "CF" } });
    expect(await screen.findByText("No cash flow statement for AAPL.")).toBeInTheDocument();
  });

  it("shows loading, error and unavailable states", async () => {
    installApi({ "/api/runtime": runtime, "/api/companies/AAPL/financials": PENDING });
    renderWindow(<FAWindow />, { fn: "FA" });
    expect(await screen.findByText("Loading AAPL statements…")).toBeInTheDocument();
    cleanup();

    installApi({ "/api/runtime": runtime, "/api/companies/AAPL/financials": fail(500, "Statement store offline.") });
    renderWindow(<FAWindow />, { fn: "FA" });
    expect(await screen.findByText("AAPL statements could not load.")).toBeInTheDocument();
    // Window failures are polite (role="status"); role="alert" is for command refusals.
    expect(screen.getByText("AAPL statements could not load.").closest("[role=status]")).toHaveTextContent("Statement store offline.");
    expect(screen.queryByRole("alert")).toBeNull();
    cleanup();

    installApi({ "/api/runtime": runtime, "/api/companies/AAPL/financials": { ...financials(), availability: "unavailable", message: "No XBRL facts are filed for this company.", statements: [] } });
    renderWindow(<FAWindow />, { fn: "FA" });
    expect(await screen.findByText("Statements for AAPL are unavailable.")).toBeInTheDocument();
    expect(screen.getByText("No XBRL facts are filed for this company.")).toBeInTheDocument();
  });
});
