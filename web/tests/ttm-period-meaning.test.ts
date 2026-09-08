/** Source-shaped period cases use retained GOLD amounts. Changes below are
 * explicit counterfactuals, not new publisher observations. */
import { describe, expect, it } from "vitest";
import { earningsCitationResolver, earningsMeaning } from "../src/features/financials/earningsMeaning";

type Source = Record<string, unknown>;
const START = "2025-04-01", END = "2026-03-31";
function observation(n: string, concept: string, value: number, start: string | null, end: string): Source {
  return { n, ticker: "GOLD", cik: 1591588, unit: "USD", concept, value, start_date: start, period_end: end };
}
function sources() {
  const originals: Source[] = [
    { concept: "NetIncomeLoss", value: 17320000, start_date: "2024-07-01", period_end: "2025-06-30" },
    { concept: "NetIncomeLoss", value: 8984000, start_date: "2024-07-01", period_end: "2024-09-30" },
    { concept: "NetIncomeLoss", value: 6558000, start_date: "2024-10-01", period_end: "2024-12-31" },
    { concept: "NetIncomeLoss", value: -8546000, start_date: "2025-01-01", period_end: "2025-03-31" },
  ];
  const quarters: Source[] = [
    { ...observation("F698", "NetIncomeLoss", 10324000, START, "2025-06-30"), derived: true, derivation_sources: originals },
    observation("F699", "NetIncomeLoss", -939000, "2025-07-01", "2025-09-30"),
    observation("F700", "NetIncomeLoss", 11636000, "2025-10-01", "2025-12-31"),
    observation("F701", "NetIncomeLoss", 59487000, "2026-01-01", END),
  ];
  const ttm: Source = { ...observation("D825", "NetIncomeLoss", 80508000, START, END), derived: true,
    inputs: quarters.map((quarter) => quarter.n), op: "sum", earnings_scope: "parent", earnings_scope_basis: "same_scope_inputs" };
  const equity = [observation("F857", "StockholdersEquity", 847316000, null, END),
    observation("F853", "StockholdersEquity", 643552000, null, "2025-03-31")];
  const roe: Source = { n: "D883", ticker: "GOLD", cik: 1591588, value: 0.10800151321243733, unit: "ratio", derived: true,
    inputs: ["D825", "F857", "F853"], op: "ratio_to_avg", start_date: START, period_end: END,
    earnings_context: { scope: "parent", role: "numerator", label: "net income attributable to parent", note: "Trailing parent earnings divided by average parent equity." } };
  return { originals, quarters, ttm, equity, roe, all: [roe, ttm, ...quarters, ...equity] };
}
function freeze(value: unknown): void {
  if (!value || typeof value !== "object") return;
  Object.values(value).forEach(freeze);
  Object.freeze(value);
}
const result = (graph: ReturnType<typeof sources>) => earningsMeaning(graph.roe, earningsCitationResolver(graph.all));

describe("trailing-year earnings meaning preserves source-owned periods", () => {
  it("qualifies the complete normalized four-quarter window without using an annual leaf start", () => {
    const graph = sources();
    expect(result(graph).warnings).toEqual([]);
  });
  it("reads absent legacy embedded defaults without changing frozen saved originals", () => {
    const graph = sources(), before = JSON.stringify(graph);
    freeze(graph);
    result(graph);
    expect(JSON.stringify(graph)).toBe(before);
  });
  it.each(["ratio", "numerator", "both"])("warns about a quarter-only %s period", (target) => {
    const graph = sources();
    if (target !== "numerator") graph.roe.start_date = "2026-01-01";
    if (target !== "ratio") graph.ttm.start_date = "2026-01-01";
    expect(result(graph).contextNote).toBeNull();
  });
  it.each(["start_date", "period_end"])("does not infer a missing ratio %s from its inputs", (key) => {
    const graph = sources(); delete graph.roe[key];
    expect(result(graph).contextNote).toBeNull();
  });
  it("requires prior equity to immediately precede the trailing-year start", () => {
    const graph = sources(); graph.equity[1].period_end = "2025-12-31";
    expect(result(graph).contextNote).toBeNull();
  });
  it.each([null, "", undefined])("accepts the API's absent instant-start marker %j without inventing a duration", (start) => {
    const graph = sources();
    graph.equity.forEach((entry) => { entry.start_date = start; });
    expect(result(graph).warnings).toEqual([]);
  });
  it.each([
    ["foreign currency", { unit: "EUR" }], ["explicitly unknown currency", { unit: null }],
    ["foreign owner", { cik: 37996 }], ["custom taxonomy", { taxonomy: "company" }],
    ["foreign span currency", { evidence_span: { unit: "EUR" } }],
    ["foreign span owner", { evidence_span: { cik: 37996 } }],
    ["foreign span taxonomy", { evidence_span: { taxonomy: "company" } }],
  ])("does not replace an embedded source's %s with parent defaults", (_name, fields) => {
    const graph = sources(); Object.assign(graph.originals[0], fields);
    expect(result(graph).contextNote).toBeNull();
  });
  it("does not inherit missing currency into a separately identified source", () => {
    const graph = sources(); delete graph.quarters[1].unit;
    expect(result(graph).contextNote).toBeNull();
  });
  it("does not infer attribution from a parent annotation when an original concept is unknown", () => {
    const graph = sources(); graph.originals[0].concept = "company:NetIncomeLoss";
    expect(result(graph).contextNote).toBeNull();
  });
  it("retains the old period warning when a separate corrected record is examined", () => {
    const old = sources(), corrected = sources();
    old.roe.start_date = old.ttm.start_date = "2026-01-01";
    const before = JSON.stringify(old);
    expect([result(old).contextNote, result(corrected).warnings, JSON.stringify(old)]).toEqual([null, [], before]);
  });
});
