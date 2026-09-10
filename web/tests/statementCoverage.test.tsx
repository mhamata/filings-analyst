import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { StatementCoverageNotice } from "../src/features/financials/StatementCoverageNotice";
import { COVERAGE_NOTE, normalizeStatementCoverage, type StatementCoverage } from "../src/features/financials/statementCoverage";

const open = vi.hoisted(() => vi.fn());
vi.mock("../src/features/documents/state", () => ({ openDocument: open }));
const context: StatementCoverage = { schema_version: 1, ticker: "F", cik: 37996, checked_at: "2026-09-08T08:00:00Z",
  indexed_originals: [{ accession: "0000037996-26-000156", form: "10-Q", report_date: "2026-06-30", filed: "2026-07-29" }],
  periods: [{ scope: "income", latest_period_end: "2026-03-31", newer_indexed_accessions: ["0000037996-26-000156"] },
    { scope: "balance", latest_period_end: "2026-06-30", newer_indexed_accessions: [] },
    { scope: "cash_flow", latest_period_end: null, newer_indexed_accessions: [] }], status: "indexed_ahead", note: COVERAGE_NOTE };
afterEach(() => { cleanup(); open.mockReset(); });

describe("financial period coverage", () => {
  it("shows the older income period with the exact newer indexed original", () => {
    render(<StatementCoverageNotice value={context} ticker="F" cik={37996} scope="income" />);
    expect(screen.getByText(/Income: normalized periods extend to 2026-03-31/)).toHaveTextContent("10-Q period ended 2026-06-30 (filed 2026-07-29; accession 0000037996-26-000156)");
  });
  it("does not promote an aligned balance date into complete statement coverage", () => {
    render(<StatementCoverageNotice value={context} ticker="F" cik={37996} scope="balance" />);
    expect(screen.getByText(/Balance sheet: normalized periods/)).toHaveTextContent("No newer indexed original period was observed.");
    expect(screen.queryByText("Newer original filing periods are indexed")).not.toBeInTheDocument();
  });
  it("keeps an unknown cash flow period unassessed without borrowing the income date", () => {
    render(<StatementCoverageNotice value={context} ticker="F" cik={37996} scope="cash_flow" />);
    expect(screen.getByText(/Cash flow: normalized period unavailable/)).toHaveTextContent("Period comparison is unassessed.");
  });
  it("opens the exact indexed accession through ordinary document navigation", () => {
    render(<StatementCoverageNotice value={context} ticker="F" cik={37996} />);
    fireEvent.click(screen.getByRole("button", { name: "Inspect indexed 10-Q · 0000037996-26-000156" }));
    expect(open).toHaveBeenCalledExactlyOnceWith({ ticker: "F", accession: "0000037996-26-000156" });
  });
  it("labels the observation clock without claiming the source was saved then", () => {
    render(<StatementCoverageNotice value={context} ticker="F" cik={37996} saved />);
    expect(screen.getByText("Coverage recorded with this evidence")).toBeInTheDocument();
    expect(screen.getByText(/Observed 2026-09-08T08:00:00Z/)).toHaveTextContent(COVERAGE_NOTE);
  });
  it("leaves records without the optional context unchanged", () => {
    const view = render(<StatementCoverageNotice value={undefined} ticker="F" cik={37996} />);
    expect(view.container).toBeEmptyDOMElement();
  });
  it("retains useful figures while explaining a foreign coverage owner cannot be verified", () => {
    render(<StatementCoverageNotice value={context} ticker="MSFT" cik={789019} />);
    expect(screen.getByRole("note")).toHaveTextContent("The original figures and sources remain available.");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
  it("does not execute an accessor in an optional stored annotation", () => {
    const getter = vi.fn(() => "F"), value = { ...context };
    Object.defineProperty(value, "ticker", { enumerable: true, get: getter });
    expect([normalizeStatementCoverage(value, context), getter.mock.calls.length]).toEqual([null, 0]);
  });
  it("rejects impossible observation clocks and duplicate filing identities", () => {
    expect([normalizeStatementCoverage({ ...context, checked_at: "2026-09-08T24:00:00Z" }, context),
      normalizeStatementCoverage({ ...context, indexed_originals: [...context.indexed_originals, context.indexed_originals[0]] }, context)]).toEqual([null, null]);
  });
});
