import { describe, expect, it } from "vitest";
import { earningsCitationResolver, earningsMeaning } from "../src/features/financials/earningsMeaning";
import { copyText, derivedFigure } from "../src/features/evidence/copy";
import type { Citation, PresentationCitation } from "../src/api/answers";

const context = { scope: "parent", role: "denominator", label: "net income attributable to parent",
  note: "Operating cash flow covers the consolidated entity while the denominator is parent-attributable earnings; no noncontrolling-interest adjustment is inferred." };
function observation(n: string, concept: string, value: number, start = "2026-01-01", end = "2026-03-31") {
  return { n, ticker: "GOLD", cik: 1591588, value, unit: "USD", evidence_span: { kind: "structured_fact", concept, value, unit: "USD", start_date: start, period_end: end } };
}
function sources() {
  const nine = observation("nine", "NetCashProvidedByUsedInOperatingActivities", 153030000, "2025-07-01");
  const six = observation("six", "NetCashProvidedByUsedInOperatingActivities", 152795000, "2025-07-01", "2025-12-31");
  const cash = { ...observation("cash", "NetCashProvidedByUsedInOperatingActivities", 235000), derived: true, inputs: ["nine", "six"] };
  const income = { ...observation("parent", "NetIncomeLoss", 59487000), earnings_scope: "parent", earnings_scope_basis: "us_gaap_concept" };
  const ratio = { n: "ratio", ticker: "GOLD", cik: 1591588, value: 235000 / 59487000, unit: "ratio", derived: true,
    inputs: ["cash", "parent"], evidence_span: { kind: "derived_fact", op: "ratio", start_date: "2026-01-01", period_end: "2026-03-31", earnings_context: context } };
  return { nine, six, cash, income, ratio, all: [ratio, cash, income, nine, six] };
}

describe("earnings explanations follow the retained source graph", () => {
  it("does not describe a qualified ratio as an earnings amount with unavailable attribution", () => {
    const graph = sources();
    expect(earningsMeaning(graph.ratio, earningsCitationResolver(graph.all)).text).not.toContain("unavailable or mixed");
  });
  it("retains the recorded multiple display when opening a calculated source", () => {
    const graph = sources(), ratio = { ...graph.ratio, evidence_span: { ...graph.ratio.evidence_span, display: "multiple" } };
    expect(derivedFigure(ratio as Citation).display).toBe("multiple");
  });
  it("copies a small cash multiple with both readable precision and its exact native value", () => {
    const graph = sources(), ratio = { ...graph.ratio, evidence_span: { ...graph.ratio.evidence_span, display: "multiple" } };
    const card = { heading: "GOLD cash conversion", meta: "Q3 2026", details: "Retained inputs" } as PresentationCitation;
    expect(copyText(ratio as Citation, card, "ratio", [], earningsCitationResolver(graph.all)))
      .toContain("Calculated value: 0.00395044× (exact value 0.003950442953922706 ratio).");
  });
  it("explains the parent denominator and consolidated cash flow without changing original records", () => {
    const graph = sources(), before = JSON.stringify(graph);
    const result = earningsMeaning(graph.ratio, earningsCitationResolver(graph.all));
    expect(result.summary).toBe("Consolidated operating cash flow ÷ parent-attributable earnings");
    expect(result.contextNote).toContain("no noncontrolling-interest adjustment is inferred");
    expect(result.warnings).toEqual([]);
    expect(JSON.stringify(graph)).toBe(before);
  });
  it("does not turn an isolated recorded ratio qualification into checked source meaning", () => {
    const result = earningsMeaning(sources().ratio);
    expect(result.contextNote).toBeNull();
    expect(result.warnings.join(" ")).toContain("source inputs");
  });
  it("warns when a recorded consolidated denominator resolves to a parent source", () => {
    const graph = sources();
    const wrong = { ...graph.ratio, evidence_span: { ...graph.ratio.evidence_span, earnings_context: { ...context, scope: "consolidated", label: "consolidated net income including noncontrolling interests" } } };
    expect(earningsMeaning(wrong, earningsCitationResolver(graph.all)).contextNote).toBeNull();
    expect(wrong.value).toBe(235000 / 59487000);
  });
  it("checks every nested input before qualifying a ratio", () => {
    const graph = sources();
    const result = earningsMeaning(graph.ratio, earningsCitationResolver(graph.all.filter((source) => source.n !== "six")));
    expect(result.contextNote).toBeNull();
  });
  it("rejects mixed attribution inside an annual-derived quarter even when its own tag says parent", () => {
    const parent = observation("parent", "NetIncomeLoss", 100), consolidated = observation("consolidated", "ProfitLoss", 60);
    const quarter = { ...observation("quarter", "NetIncomeLoss", 40), derived: true, inputs: ["parent", "consolidated"], earnings_scope: "parent", earnings_scope_basis: "same_scope_inputs" };
    const result = earningsMeaning(quarter, earningsCitationResolver([parent, consolidated]));
    expect(result.scope).toBe("mixed");
    expect(result.warnings.join(" ")).toContain("combines parent, consolidated or common-stockholder");
  });
  it("does not let duplicate identifiers silently choose a denominator", () => {
    const graph = sources();
    expect(earningsMeaning(graph.ratio, earningsCitationResolver([...graph.all, graph.income])).contextNote).toBeNull();
  });
  it("retains a figure while warning about disagreeing top-level and span attribution", () => {
    const graph = sources();
    const conflict = { ...graph.income, evidence_span: { ...graph.income.evidence_span, earnings_scope: "consolidated" } };
    const before = JSON.stringify(conflict);
    expect(earningsMeaning(conflict).warnings.join(" ")).toContain("disagree");
    expect(JSON.stringify(conflict)).toBe(before);
  });
  it.each(["made_up", { scope: "parent" }, { ...context, label: "Consolidated earnings" }])("warns about malformed ratio metadata without losing amounts: %j", (raw) => {
    const graph = sources();
    const malformed = { ...graph.ratio, evidence_span: { ...graph.ratio.evidence_span, earnings_context: raw } };
    expect(earningsMeaning(malformed, earningsCitationResolver(graph.all)).warnings.join(" ")).toContain("malformed");
    expect(malformed.value).toBe(235000 / 59487000);
  });
  it("does not give an unknown legacy concept a new earnings definition", () => {
    expect(earningsMeaning(observation("old", "company:NetIncomeLoss", 42)).text).toBe("");
  });
  it("warns when ratio inputs refer to different periods", () => {
    const graph = sources();
    const different = { ...graph.income, evidence_span: { ...graph.income.evidence_span, start_date: "2025-01-01" } };
    expect(earningsMeaning(graph.ratio, earningsCitationResolver(graph.all.map((row) => row.n === "parent" ? different : row))).contextNote).toBeNull();
  });
  it("warns when a recursive input changes issuer", () => {
    const graph = sources();
    const different = { ...graph.six, cik: 320193, ticker: "AAPL" };
    expect(earningsMeaning(graph.ratio, earningsCitationResolver(graph.all.map((row) => row.n === "six" ? different : row))).contextNote).toBeNull();
  });
  it("does not approve cash-flow wording when the numerator actually contains revenue", () => {
    const graph = sources();
    const different = { ...graph.nine, evidence_span: { ...graph.nine.evidence_span, concept: "Revenues" } };
    expect(earningsMeaning(graph.ratio, earningsCitationResolver(graph.all.map((row) => row.n === "nine" ? different : row))).contextNote).toBeNull();
  });
});
