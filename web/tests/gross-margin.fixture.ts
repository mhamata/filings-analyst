import type { Citation } from "../src/api/answers";
import type { EvidenceBundle } from "../src/state/evidence";
import type { FinancialsOut } from "../src/features/financials/models";

// Explicit synthetic source graphs shaped like the supported financial
// contract. These amounts are illustrative, not actual META financial data.
export function grossMarginBundle(mode: "quarterly" | "ttm" = "quarterly"): EvidenceBundle {
  const company = { ticker: "META", cik: 1326801, company: "META synthetic margin fixture" };
  const quarters = [
    ["2025-07-01", "2025-09-30", 100, 20], ["2025-10-01", "2025-12-31", 110, 22],
    ["2026-01-01", "2026-03-31", 120, 24], ["2026-04-01", "2026-06-30", 130, 26],
  ] as const;
  const selected: ReadonlyArray<readonly [string, string, number, number]> = mode === "ttm" ? quarters : quarters.slice(-1);
  const citations: Citation[] = [];
  const filedGrossQuarter = "2025-12-31";
  for (const [start, end, revenue, cost] of selected) for (const [key, amount] of [
    ["revenue", revenue], end === filedGrossQuarter ? ["gross-profit", revenue - cost] : ["cost", cost],
  ] as Array<["revenue" | "cost" | "gross-profit", number]>) {
    const label = key === "revenue" ? "Revenue" : key === "gross-profit" ? "Gross profit" : "Cost of revenue";
    citations.push({ ...company, n: `F-${key}-${end}`, header: `${company.company} | ${label}`, metric: label,
      form: "SYNTHETIC FIXTURE", accession: `demo-margin-META-${end}`, url: null, source_url: null,
      value: amount * 1e6, unit: "USD", period_end: end, start_date: start,
      snippet: `${label}: ${amount * 1e6} USD. Synthetic source for ${start} to ${end}.`,
      evidence_span: { kind: "structured_fact", concept: key === "revenue" ? "Revenues" : key === "gross-profit" ? "GrossProfit" : "CostOfRevenue", value: amount * 1e6,
        unit: "USD", start_date: start, period_end: end } });
  }
  const start = selected[0][0], end = "2026-06-30", revenue = selected.reduce<number>((total, quarter) => total + quarter[2], 0) * 1e6;
  const cost = selected.reduce<number>((total, quarter) => total + quarter[3], 0) * 1e6;
  const derived = (id: string, label: string, formula: string, op: string, inputs: string[], value: number, unit: string, periodStart = start, periodEnd = end) => {
    citations.push({ ...company, n: id, header: `${company.company} | Derived | ${label}`, metric: label,
      form: "derived", accession: null, derived: true, formula, inputs, value, unit, period_end: periodEnd, start_date: periodStart,
      snippet: `${label} is derived from its synthetic inputs, not a printed filing subtotal.`,
      evidence_span: { kind: "derived_fact", value, unit, formula, op, inputs, start_date: periodStart, period_end: periodEnd } });
  };
  // Resolve every quarter before summing. The December filed subtotal remains
  // its own leaf; other quarters retain their explicit subtraction nodes.
  const grossInputs = selected.map(([quarterStart, quarterEnd, revenue, cost]) => {
    if (quarterEnd === filedGrossQuarter) return `F-gross-profit-${quarterEnd}`;
    const id = mode === "quarterly" ? "D-gross-profit-quarterly" : `D-gross-profit-${quarterEnd}`;
    derived(id, "Derived gross profit", "Revenue − cost of revenue", "diff", [`F-revenue-${quarterEnd}`, `F-cost-${quarterEnd}`], (revenue - cost) * 1e6, "USD", quarterStart, quarterEnd);
    return id;
  });
  if (mode === "ttm") {
    derived("D-revenue-ttm", "TTM revenue", "Sum of four normalized revenue quarters", "sum", selected.map((quarter) => `F-revenue-${quarter[1]}`), revenue, "USD");
    derived("D-gross-profit-ttm", "TTM gross profit", "Sum of four verified gross-profit quarters", "sum", grossInputs, revenue - cost, "USD");
  }
  const revenueId = mode === "ttm" ? "D-revenue-ttm" : `F-revenue-${end}`;
  derived(`D-gross-margin-${mode}`, "Gross margin", `${mode === "ttm" ? "TTM" : "Quarterly"} gross profit ÷ revenue`, "ratio", [`D-gross-profit-${mode}`, revenueId], (revenue - cost) / revenue, "ratio");
  return { id: `synthetic-meta-margin-${mode}`, ticker: "META", title: `META · ${mode} synthetic margin`, is_synthetic: true, citations };
}

export function grossMarginFinancials(): FinancialsOut {
  const bundle = grossMarginBundle("ttm"), start = "2025-07-01", end = "2026-06-30", key = `TTM:${end}`, label = "TTM · Q2 2026";
  const statement = { statement: "income" as const, label: "Income statement", cik: 1326801, year_end_month: 12,
    periods: [{ key, kind: "ttm" as const, label, start, end }],
    lines: [{ key: "gross_profit", label: "Gross profit", unit: "USD", kind: "duration" as const, flow: "inflow", tagged: false,
      cells: { [key]: null }, missing_reasons: { [key]: "No directly filed gross-profit subtotal." } }], flags: {} };
  return { ticker: "META", cik: 1326801, company: "META synthetic margin fixture", is_synthetic: true, availability: "healthy",
    source: "SYNTHETIC DEMO STATEMENTS", message: "Illustrative calculations; not company-reported financial data.", statements: [{ ...statement, periods: [] }],
    ttm_statements: [statement], calculations: [], ttm_calculations: [{ evidence_id: "D-gross-margin-ttm", key: "gross_margin", label: "Gross margin",
      kind: "margin", value: .8, unit: "ratio", formula: "TTM gross profit ÷ revenue", op: "ratio", inputs: ["D-gross-profit-ttm", "D-revenue-ttm"],
      period_key: key, period_label: label, start, end, line: "gross_profit", note: "Four verified gross-profit quarters, with explicit revenue-less-cost derivations only where the subtotal is absent.", display: "percent", params: {} }],
    citations: bundle.citations, disclosed_tables: [], notes: ["The raw gross-profit row remains unavailable; the calculation retains each input."] };
}
