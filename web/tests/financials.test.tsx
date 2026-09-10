// Source-bearing statement cells, period selection, honest gaps, and exports
// are useful without starting a model-backed question.
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { financialStatementForView, type FinancialCell, type FinancialLine, type FinancialsOut } from "../src/features/financials/models";

const financialQuery = vi.hoisted(() => ({ value: {
  data: undefined as FinancialsOut | undefined, isLoading: false, isError: false,
  error: null as Error | null, refetch: vi.fn().mockResolvedValue(undefined),
} }));
vi.mock("../src/features/financials/useFinancials", () => ({ useFinancials: () => financialQuery.value }));
const disclosureQuery = vi.hoisted(() => vi.fn());
vi.mock("../src/features/company-disclosures/queries", () => ({ useCompanyDisclosures: disclosureQuery }));

import { FinancialsTab } from "../src/features/financials/FinancialsTab";
import * as exports from "../src/features/financials/export";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";
import { useCompanyView } from "../src/features/console/state";
import { DEFAULT_FINANCIAL_VIEW, useFinancialView } from "../src/features/financials/state";

const openEvidence = vi.fn();

function cell(evidenceId: string, value: number, end: string, unit = "USD"): FinancialCell {
  return { evidence_id: evidenceId, value, unit, concept: "Revenues", start: "2026-04-01", end,
    form: "10-Q", filed: "2026-07-31", accession: "0000320193-26-000020", primary_doc: "aapl.htm",
    frame: null, derived: false, derived_from: null, derivation_sources: [], formula: null,
    inputs: [], source_url: "https://www.sec.gov/Archives/edgar/data/320193/aapl.htm" };
}

function fixture(): FinancialsOut {
  const periods = [
    { key: "Q:2026-03-31", kind: "quarter" as const, label: "Q1 2026", start: "2026-01-01", end: "2026-03-31" },
    { key: "Q:2026-06-30", kind: "quarter" as const, label: "Q2 2026", start: "2026-04-01", end: "2026-06-30" },
    { key: "FY:2025-12-31", kind: "annual" as const, label: "FY2025", start: "2025-01-01", end: "2025-12-31" },
  ];
  const revenue: FinancialLine = { key: "revenue", label: "Revenue", unit: "USD", kind: "duration", flow: "inflow", tagged: true,
    cells: { "Q:2026-03-31": cell("F1", 90000000000, "2026-03-31"), "Q:2026-06-30": cell("F2", 100000000000, "2026-06-30"), "FY:2025-12-31": { ...cell("F3", 350000000000, "2025-12-31"), start: "2025-01-01" } } };
  const eps: FinancialLine = { ...revenue, key: "eps_diluted", label: "Diluted EPS", unit: "USD/shares", cells: {
    "Q:2026-03-31": null, "Q:2026-06-30": cell("F4", 2.51, "2026-06-30", "USD/shares"), "FY:2025-12-31": null } };
  const missing: FinancialLine = { ...revenue, key: "gross_profit", label: "Gross profit", tagged: false, cells: {
    "Q:2026-03-31": null, "Q:2026-06-30": null, "FY:2025-12-31": null } };
  return {
    ticker: "AAPL", company: "Apple example", cik: 320193, source: "SEC XBRL · FILED FACTS", is_synthetic: false,
    availability: "healthy", message: "Filed financial statements.", disclosed_tables: [], notes: ["Missing values are unavailable, never zero."],
    statements: [
      { statement: "income", label: "Income statement", cik: 320193, year_end_month: 12, periods, lines: [revenue, eps, missing], flags: {} },
      { statement: "balance", label: "Balance sheet", cik: 320193, year_end_month: 12, periods: periods.map((period) => ({ ...period, start: null })),
        lines: [{ ...revenue, key: "total_assets", label: "Total assets", kind: "instant" }], flags: {} },
      { statement: "cash_flow", label: "Cash flow statement", cik: 320193, year_end_month: 12, periods,
        lines: [{ ...revenue, key: "operating_cash_flow", label: "Operating cash flow", cells: { ...revenue.cells,
          "Q:2026-06-30": { ...cell("F5", 30000000000, "2026-06-30"), derived: true, derived_from: "year_to_date", formula: "F6 − F7", inputs: ["F6", "F7"] } } }], flags: {} },
    ],
    calculations: [{ evidence_id: "D1", key: "net_margin", label: "Net margin", kind: "margin", value: 0.25, unit: "ratio",
      formula: "Net income ÷ Revenue", op: "ratio", inputs: ["F8", "F2"], period_key: "Q:2026-06-30", end: "2026-06-30", start: "2026-04-01",
      period_label: "Q2 2026", line: "net_income", note: null, display: "percent", params: {} }],
    citations: [{ n: "F2", value: 100000000000, unit: "USD", period_end: "2026-06-30", accession: "0000320193-26-000020" },
      { n: "D1", value: 0.25, unit: "ratio", formula: "Net income ÷ Revenue", inputs: ["F8", "F2"], derived: true }],
  };
}

function withTrailing(data = fixture()): FinancialsOut {
  const period = { key: "TTM:2026-06-30", kind: "ttm" as const, label: "TTM · Q2 2026", start: "2025-07-01", end: "2026-06-30" };
  const source = { ...cell("D-TTM", 400000000000, period.end), start: period.start,
    concept: null, form: "derived", filed: null, accession: null, primary_doc: null, source_url: null,
    derived: true, derived_from: "trailing_four_quarters", formula: "Sum of four normalized revenue quarters",
    inputs: ["F1", "F2", "D-Q4", "F9"] };
  data.ttm_statements = [{ ...data.statements[0], periods: [period], lines: data.statements[0].lines.map((line) => ({ ...line,
    cells: { [period.key]: line.key === "revenue" ? source : null },
    missing_reasons: line.key === "eps_diluted" ? { [period.key]: "No directly filed annual EPS matches this trailing window." } : {},
  })) }, { ...data.statements[1], periods: [{ ...period, start: null, label: "Latest · Q2 2026" }],
    lines: data.statements[1].lines.map((line) => ({ ...line, cells: { [period.key]: { ...line.cells["Q:2026-06-30"]!, start: "" } } })) }];
  data.ttm_calculations = [{ ...data.calculations[0], evidence_id: "D-TTM", key: "revenue_ttm", label: "Revenue, trailing twelve months",
    kind: "ttm", value: source.value, unit: "USD", formula: source.formula, op: "sum", inputs: source.inputs,
    period_key: period.key, period_label: period.label, start: period.start, display: "amount" }];
  data.citations.push({ n: "D-TTM", value: source.value, unit: "USD", derived: true, formula: source.formula, inputs: source.inputs },
    { n: "D-Q4", value: 110000000000, unit: "USD", derived: true, formula: "Annual minus prior quarters", inputs: ["F10", "F11", "F12", "F13"] },
    ...Object.entries({ F1: 90e9, F3: 350e9, F9: 100e9, F10: 400e9, F11: 90e9, F12: 100e9, F13: 100e9 })
      .map(([n, value]) => ({ n, value, unit: "USD", accession: `source-${n}`, source_url: "https://www.sec.gov/example.htm" })));
  return data;
}

beforeEach(() => {
  useFinancialView.setState({ ...DEFAULT_FINANCIAL_VIEW });
  useAppStore.setState({ ticker: "AAPL", workTab: "financials" });
  useChatStore.getState().reset();
  useCompanyView.setState({ section: "overview" });
  financialQuery.value = { data: fixture(), isLoading: false, isError: false, error: null, refetch: vi.fn().mockResolvedValue(undefined) };
  disclosureQuery.mockReturnValue({ data: { ticker: "AAPL", company: "Apple example", source: "Indexed disclosures", is_synthetic: false,
    availability: "degraded", coverage: "indexed_passages", message: "Historical source passages are available separately from statements.",
    versions: [], tables: [], notes: [] }, isLoading: false, isError: false, error: null, refetch: vi.fn() });
  openEvidence.mockClear();
});

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("Financials workspace", () => {
  it("restores statement period and amount choices after visiting another workspace", () => {
    const view = render(<FinancialsTab />);
    fireEvent.click(screen.getByRole("button", { name: "Cash flow" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Period view" }), { target: { value: "annual" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Amount display" }), { target: { value: "raw" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Filter line items" }), { target: { value: "cash" } });
    view.unmount(); render(<FinancialsTab />);
    expect(screen.getByRole("button", { name: "Cash flow" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("combobox", { name: "Period view" })).toHaveValue("annual");
    expect(screen.getByRole("combobox", { name: "Amount display" })).toHaveValue("raw");
    expect(screen.getByRole("textbox", { name: "Filter line items" })).toHaveValue("");
  });
  it("carries display choices to the next company while clearing the previous source view", () => {
    const view = render(<FinancialsTab />);
    fireEvent.click(screen.getByRole("button", { name: /^Revenue, Q2 2026:.*Open source$/ }));
    expect(screen.getByRole("complementary", { name: "Financial source" })).toBeVisible();
    fireEvent.change(screen.getByRole("combobox", { name: "Amount display" }), { target: { value: "raw" } });
    financialQuery.value = { ...financialQuery.value, data: { ...fixture(), ticker: "MSFT", company: "Microsoft example", citations: [] } };
    act(() => useAppStore.setState({ ticker: "MSFT" })); view.rerender(<FinancialsTab />);
    expect(screen.getByRole("combobox", { name: "Amount display" })).toHaveValue("raw");
    expect(screen.queryByRole("complementary", { name: "Financial source" })).not.toBeInTheDocument();
    expect(useChatStore.getState().questionsAsked).toBe(0);
  });
  it("runs the selected statement's existing report blueprint with company context", () => {
    const ask = vi.spyOn(useChatStore.getState(), "ask").mockResolvedValue(undefined);
    render(<FinancialsTab />);
    fireEvent.click(screen.getByRole("button", { name: "Balance sheet" }));
    fireEvent.click(screen.getByRole("button", { name: "Write the report" }));
    expect(ask).toHaveBeenCalledWith("How strong is AAPL's balance sheet?", { ticker: "AAPL" });
    expect([useAppStore.getState().workTab, useChatStore.getState().mobile]).toEqual(["ask", "work"]);
  });

  it("opens historical disclosures without asking a question", () => {
    const ask = vi.spyOn(useChatStore.getState(), "ask").mockResolvedValue(undefined);
    render(<FinancialsTab />);
    fireEvent.click(screen.getByRole("button", { name: "Historical segments & KPIs" }));
    expect([useCompanyView.getState().section, useChatStore.getState().etab, useChatStore.getState().mobile, useAppStore.getState().evidenceOpen]).toEqual(["disclosures", "company", "evid", true]);
    expect(ask).not.toHaveBeenCalled();
  });

  it("disables report and mix questions while an answer is running", () => {
    useChatStore.setState({ streaming: true });
    render(<FinancialsTab />);
    expect(screen.getByRole("button", { name: "Write the report" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Ask about mix" })).toBeDisabled();
  });

  it("shows quarterly amounts with their units and exact period boundaries", () => {
    render(<FinancialsTab onOpenEvidence={openEvidence} />);
    const table = screen.getByRole("region", { name: "Income statement table" });
    expect(within(table).getByRole("columnheader", { name: /Q2 2026/ })).toHaveTextContent("2026-04-01 to 2026-06-30");
    expect(within(table).getByRole("rowheader", { name: "Revenue USD millions" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Revenue, Q2 2026: 100,000. Open source" })).toHaveAttribute("title", "100,000,000,000 USD · 2026-04-01 to 2026-06-30 · Filed 2026-07-31");
  });

  it("switches to annual periods without showing quarterly columns", () => {
    render(<FinancialsTab />);
    fireEvent.change(screen.getByRole("combobox", { name: "Period view" }), { target: { value: "annual" } });
    expect(screen.getByRole("columnheader", { name: /FY2025/ })).toHaveTextContent("2025-01-01 to 2025-12-31");
    expect(screen.queryByRole("columnheader", { name: /Q2 2026/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Revenue, FY2025: 350,000. Open source" })).toBeInTheDocument();
  });

  it("places the latest trailing column beside directly filed annual values", () => {
    financialQuery.value.data = withTrailing();
    render(<FinancialsTab />);
    fireEvent.change(screen.getByRole("combobox", { name: "Period view" }), { target: { value: "annual_ttm" } });
    expect(screen.getByRole("columnheader", { name: /TTM · Q2 2026/ })).toHaveTextContent("2025-07-01 to 2026-06-30");
    expect(screen.getByRole("button", { name: "Revenue, TTM · Q2 2026: 400,000. Open source" })).toHaveTextContent("Derived");
    expect(screen.getByRole("columnheader", { name: /FY2025/ })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /^Q2 2026/ })).not.toBeInTheDocument();
  });

  it("shows why trailing EPS is unavailable instead of adding quarterly EPS", () => {
    financialQuery.value.data = withTrailing();
    render(<FinancialsTab />);
    fireEvent.change(screen.getByRole("combobox", { name: "Period view" }), { target: { value: "annual_ttm" } });
    expect(screen.getByRole("rowheader", { name: "Diluted EPS USD/shares" }).parentElement).toHaveTextContent("No directly filed annual EPS matches this trailing window.");
    expect(screen.queryByRole("button", { name: /Diluted EPS, TTM/ })).not.toBeInTheDocument();
  });

  it("opens a trailing value with the complete nested evidence bundle", () => {
    financialQuery.value.data = withTrailing();
    render(<FinancialsTab onOpenEvidence={openEvidence} />);
    fireEvent.change(screen.getByRole("combobox", { name: "Period view" }), { target: { value: "annual_ttm" } });
    fireEvent.click(screen.getByRole("button", { name: "Revenue, TTM · Q2 2026: 400,000. Open source" }));
    expect(openEvidence).toHaveBeenCalledWith("D-TTM", financialQuery.value.data);
    expect(screen.getByRole("button", { name: "Open Revenue, trailing twelve months, TTM · Q2 2026 formula" })).toBeInTheDocument();
  });

  it("labels the latest balance as an as-of snapshot in the combined view", () => {
    financialQuery.value.data = withTrailing();
    render(<FinancialsTab />);
    fireEvent.change(screen.getByRole("combobox", { name: "Period view" }), { target: { value: "annual_ttm" } });
    fireEvent.click(screen.getByRole("button", { name: "Balance sheet" }));
    expect(screen.getByRole("columnheader", { name: /Latest · Q2 2026/ })).toHaveTextContent("As of 2026-06-30");
    expect(screen.getByRole("button", { name: "Total assets, Latest · Q2 2026: 100,000. Open source" })).not.toHaveTextContent("Derived");
  });

  it("explicitly reports a missing trailing column from an older or unavailable source", () => {
    render(<FinancialsTab />);
    fireEvent.change(screen.getByRole("combobox", { name: "Period view" }), { target: { value: "annual_ttm" } });
    expect(screen.getByText(/The source did not supply a latest trailing column/)).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /FY2025/ })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /TTM/ })).not.toBeInTheDocument();
  });

  it("exports the combined annual and trailing statement selected by the user", () => {
    financialQuery.value.data = withTrailing();
    const download = vi.spyOn(exports, "downloadFinancials").mockImplementation(() => undefined);
    render(<FinancialsTab />);
    fireEvent.change(screen.getByRole("combobox", { name: "Period view" }), { target: { value: "annual_ttm" } });
    fireEvent.click(screen.getByRole("button", { name: "Export CSV" }));
    expect(download).toHaveBeenCalledWith(financialQuery.value.data,
      financialStatementForView(financialQuery.value.data!, "income", "annual_ttm"), "annual_ttm");
  });

  it("changes between income, balance and cash flow statements", () => {
    render(<FinancialsTab />);
    fireEvent.click(screen.getByRole("button", { name: "Balance sheet" }));
    expect(screen.getByRole("region", { name: "Balance sheet table" })).toHaveTextContent("Total assets");
    expect(screen.getByRole("columnheader", { name: /Q2 2026/ })).toHaveTextContent("As of 2026-06-30");
    fireEvent.click(screen.getByRole("button", { name: "Cash flow" }));
    expect(screen.getByRole("button", { name: "Operating cash flow, Q2 2026: 30,000. Open source" })).toHaveTextContent("Derived");
  });

  it("keeps missing cells unavailable and can hide rows with no available values", () => {
    render(<FinancialsTab />);
    const grossProfit = screen.getByRole("rowheader", { name: "Gross profit USD millions" }).parentElement!;
    expect(within(grossProfit).getAllByText("Unavailable")).toHaveLength(2);
    fireEvent.click(screen.getByRole("checkbox", { name: "Available rows only" }));
    expect(screen.queryByRole("rowheader", { name: /Gross profit/ })).not.toBeInTheDocument();
  });

  it("changes dollar scaling without scaling per-share values", () => {
    render(<FinancialsTab />);
    fireEvent.change(screen.getByRole("combobox", { name: "Amount display" }), { target: { value: "raw" } });
    expect(screen.getByRole("button", { name: "Revenue, Q2 2026: 100,000,000,000. Open source" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Diluted EPS, Q2 2026: 2.51. Open source" })).toBeInTheDocument();
  });

  it("opens a value using the entire source bundle and keeps Financials selected", () => {
    render(<FinancialsTab onOpenEvidence={openEvidence} />);
    fireEvent.click(screen.getByRole("button", { name: "Revenue, Q2 2026: 100,000. Open source" }));
    expect(openEvidence).toHaveBeenCalledWith("F2", financialQuery.value.data);
    expect(useAppStore.getState().workTab).toBe("financials");
  });

  it("displays a calculated metric and opens its formula evidence", () => {
    render(<FinancialsTab onOpenEvidence={openEvidence} />);
    expect(screen.getByText("Net income ÷ Revenue")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open Net margin, Q2 2026 formula" }));
    expect(openEvidence).toHaveBeenCalledWith("D1", financialQuery.value.data);
  });

  it("filters line items and explains when no rows match", () => {
    render(<FinancialsTab />);
    fireEvent.change(screen.getByRole("textbox", { name: "Filter line items" }), { target: { value: "inventory" } });
    expect(screen.getByRole("status")).toHaveTextContent("No line items match these filters.");
  });

  it("shows unavailable annual figures instead of inventing a full-year total", () => {
    financialQuery.value.data!.statements[0].periods = financialQuery.value.data!.statements[0].periods.filter((period) => period.kind === "quarter");
    render(<FinancialsTab />);
    fireEvent.change(screen.getByRole("combobox", { name: "Period view" }), { target: { value: "annual" } });
    expect(screen.getByRole("status")).toHaveTextContent("Annual income statement values are unavailable");
    expect(screen.getByRole("button", { name: "Export CSV" })).toBeDisabled();
  });

  it("exports the selected statement and period with source metadata", () => {
    const download = vi.spyOn(exports, "downloadFinancials").mockImplementation(() => undefined);
    render(<FinancialsTab />);
    fireEvent.change(screen.getByRole("combobox", { name: "Period view" }), { target: { value: "annual" } });
    fireEvent.click(screen.getByRole("button", { name: "Export CSV" }));
    expect(download).toHaveBeenCalledWith(financialQuery.value.data, financialQuery.value.data!.statements[0], "annual");
    expect(screen.getByRole("status")).toHaveTextContent("CSV downloaded with exact values, units and source details.");
  });

  it("shows the original disclosed table cells and opens their passage", () => {
    financialQuery.value.data!.disclosed_tables = [{ key: "t0", scale: "millions", columns: ["2025", "2024"], column_periods: ["FY2025", "FY2024"],
      rows: [{ label: "Cloud", cells: ["1,200", "1,000"] }], evidence_id: "T1", accession: "accession", form: "10-K", filed: "2026-01-30", period_end: "2025-12-31" }];
    render(<FinancialsTab onOpenEvidence={openEvidence} />);
    fireEvent.click(screen.getByRole("button", { name: "Filing tables" }));
    expect(screen.getByRole("region", { name: "Filing table t0" })).toHaveTextContent("Cloud1,2001,000");
    fireEvent.click(screen.getByRole("button", { name: "Open filing table source" }));
    expect(openEvidence).toHaveBeenCalledWith("T1", financialQuery.value.data);
  });

  it("opens the historical source workspace when statements contain no legacy tables", () => {
    const ask = vi.spyOn(useChatStore.getState(), "ask").mockResolvedValue(undefined);
    render(<FinancialsTab />);
    fireEvent.click(screen.getByRole("button", { name: "Filing tables" }));
    const history = screen.getByRole("region", { name: "AAPL historical segments and operating metrics" });
    expect(history).toHaveTextContent("Historical source passages are available separately from statements.");
    expect(within(history).getByRole("button", { name: "Compare filing versions" })).toBeVisible();
    expect(ask).not.toHaveBeenCalled();
  });

  it("suppresses cached values on a transport error and offers retry", () => {
    financialQuery.value.isError = true;
    financialQuery.value.error = new Error("Financial data request failed.");
    render(<FinancialsTab />);
    expect(screen.getByRole("alert")).toHaveTextContent("Financial data request failed.");
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry financials" }));
    expect(financialQuery.value.refetch).toHaveBeenCalledOnce();
  });

  it("never shows the previous company's statement under a different ticker", () => {
    useAppStore.setState({ ticker: "MSFT" });
    render(<FinancialsTab />);
    expect(screen.getByRole("status")).toHaveTextContent("Waiting for company financial data.");
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
});

describe("financial CSV", () => {
  it("exports exact unscaled numbers and source identity", () => {
    const data = fixture();
    const csv = exports.financialsCsv(data, data.statements[0], "quarter");
    expect(csv).toContain('100000000000,"USD","available","Revenues","2026-07-31","10-Q","0000320193-26-000020"');
  });

  it("exports missing values as unavailable with an empty value cell", () => {
    const data = fixture();
    const csv = exports.financialsCsv(data, data.statements[0], "quarter");
    expect(csv).toContain('"Gross profit","Q2 2026","2026-04-01","2026-06-30","","USD","unavailable"');
  });

  it("neutralizes spreadsheet formulas in labels while retaining real negative numbers", () => {
    const data = fixture();
    data.company = '=HYPERLINK("https://example.com")';
    data.statements[0].lines[0].label = "  +SUM(1,2)";
    data.statements[0].lines[0].cells["Q:2026-06-30"]!.value = -1000000;
    const csv = exports.financialsCsv(data, data.statements[0], "quarter");
    expect(csv).toContain('"\'=HYPERLINK(""https://example.com"")"');
    expect(csv).toContain('"\'  +SUM(1,2)"');
    expect(csv).toContain(',-1000000,"USD"');
  });

  it("exports trailing inputs including the nested annual source behind a derived quarter", () => {
    const data = withTrailing(), statement = financialStatementForView(data, "income", "annual_ttm")!;
    const csv = exports.financialsCsv(data, statement, "annual_ttm");
    expect(csv).toContain('"Revenue","TTM · Q2 2026","2025-07-01","2026-06-30",400000000000,"USD","derived"');
    expect(csv).toContain('"source_evidence"');
    expect(csv).toContain('""n"":""F10""');
    expect(csv).toContain('""accession"":""source-F10""');
    expect(csv).toContain('"No directly filed annual EPS matches this trailing window."');
    expect(csv).not.toContain('"Revenue","Q2 2026"');
  });
});
