import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { PrintSources } from "../src/features/chat/PrintSources";
import { printReferences } from "../src/features/chat/printReferences";
import type { AnswerResult, Citation, Report } from "../src/api/answers";
import { AnswerCard } from "../src/features/chat/AnswerCard";
import type { AssistantMessage } from "../src/state/chat";
import answerRendering from "../../tests/fixtures/answer_rendering.json";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

afterEach(cleanup);

function report(overrides: Partial<Report> = {}): Report {
  return { ticker: "ACME", company: "Acme Corp", statements: ["income"], horizon: { quarters: 2, years: 1 },
    periods: ["Q2 2026"], latest_label: "Q2 2026", series: {}, frame: { key: "income", title: "Income", question: "Income?" },
    headline: [{ key: "revenue", label: "Revenue", latest: { evidence_id: "F1", value: 0, unit: "USD", period_label: "Q2 2026" },
      prior: { evidence_id: "F4", value: 14, unit: "USD", period_label: "Q2 2025" }, change: null }],
    sources: [{ evidence_id: "F1", label: "Revenue", value: 0, unit: "USD", period_label: "Q2 2026", end: "2026-06-30", form: "10-Q", accession: "current-filing" }], ...overrides };
}

const demo = (answerRendering as unknown as { cases: { name: string; result: AnswerResult }[] }).cases.find((entry) => entry.name === "demo analysis report")!.result;

it("prints full passage text, exact zeroes, formulas and source identities", () => {
  render(<PrintSources synthetic={false} citations={[
    { n: "F1", ticker: "ACME", form: "10-Q", accession: "0000012345-26-000001", evidence_span: { kind: "structured_fact", value: 0, unit: "USD", period_end: "2026-06-30" }, url: "https://www.sec.gov/Archives/test.htm" },
    { n: "D1", evidence_span: { kind: "derived_fact", value: 0, unit: "USD", formula: "F1 + F1", inputs: ["F1"] } },
    { n: 1, snippet: "Short preview", evidence_span: { text: "Full filed passage with every retained source word." }, url: "javascript:alert(1)" },
  ]} />);
  const references = screen.getByRole("region", { name: "Printed source references" });
  expect(references).toHaveTextContent("Exact value: 0 USD");
  expect(references).toHaveTextContent("Formula: F1 + F1 · Inputs: F1");
  expect(references).toHaveTextContent("Full filed passage with every retained source word.");
  expect(references).toHaveTextContent("0000012345-26-000001");
  expect(screen.getAllByRole("link")).toHaveLength(1);
});

it("supplements sparse demo facts and includes headline cells omitted from narrative citations", () => {
  // Construct omissions explicitly now that the actual demo has complete sources.
  const sample = structuredClone(demo.report!);
  const revenue = sample.headline!.find((row) => row.key === "revenue")!.latest!;
  const net = sample.headline!.find((row) => row.key === "net_income")!.prior!;
  const eps = sample.headline!.find((row) => row.key === "eps_diluted")!.prior!;
  sample.sources = sample.sources?.filter((row) => ![net.evidence_id, eps.evidence_id].includes(row.evidence_id));
  const sparse = [{ n: revenue.evidence_id!, ticker: "AAPL", form: "SYNTHETIC" }];
  const references = printReferences(sparse, sample);
  expect(references.filter((entry) => entry.citation.n === revenue.evidence_id)).toHaveLength(1);
  expect(references.find((entry) => entry.citation.n === revenue.evidence_id)?.citation).toMatchObject({ value: revenue.value, unit: "USD", form: "SYNTHETIC" });
  render(<PrintSources citations={sparse} report={sample} synthetic />);
  expect(screen.getByText(`[${net.evidence_id}] Net income`).parentElement).toHaveTextContent(`Exact value: ${net.value} USD`);
  expect(screen.getByText(`[${eps.evidence_id}] Diluted EPS`).parentElement).toHaveTextContent(`Exact value: ${eps.value} USD/shares`);
});

it("keeps zero and the exact source period when supplementing a compatible source", () => {
  const original: Citation = { n: "F1", ticker: "ACME", accession: "current-filing", snippet: "Original source text" };
  render(<PrintSources citations={[original]} report={report()} synthetic={false} />);
  expect(screen.getByText("[F1] Revenue").parentElement).toHaveTextContent("Exact value: 0 USD");
  expect(screen.getByText("[F1] Revenue").parentElement).toHaveTextContent("Period: 2026-06-30");
  expect(original.value).toBeUndefined();
});

it.each([
  { ticker: "OTHER" }, { company: "Other Corp" }, { accession: "different-filing" }, { value: 99 },
  { unit: "shares" }, { period_end: "2025-06-30" }, { period_label: "Q1 2026" }, { form: "10-K" },
])("keeps conflicting source metadata separate from report values: %j", (conflict) => {
  const original: Citation = { n: "F1", ...conflict, snippet: "Original conflicting source" };
  const references = printReferences([original], report());
  const records = references.filter((entry) => entry.citation.n === "F1");
  expect(records).toHaveLength(2);
  expect(records[0].citation).toEqual(original);
  expect(records[1].citation.value).toBe(0);
  expect(records.every((entry) => entry.note?.includes("kept separate"))).toBe(true);
});

it("prints all raw passage text when a snippet and evidence span differ", () => {
  const text = "Complete filed paragraph. ".repeat(800);
  render(<PrintSources synthetic={false} citations={[{ n: 1, snippet: "Different original snippet", evidence_span: { text } }]} />);
  expect(screen.getByText("Different original snippet")).toBeInTheDocument();
  expect(screen.getByText(/Complete filed paragraph/).textContent).toBe(text);
});

it("retains nested formula dependencies including report-only and unavailable inputs", () => {
  const citations: Citation[] = [
    { n: "D1", value: 14, unit: "USD", formula: "D2 + F4", inputs: ["D2", "F4"], derived: true },
    { n: "D2", value: 0, unit: "USD", evidence_span: { formula: "F1 - F9", inputs: ["F1", "F9"], kind: "derived_fact" } },
    { n: "F1", ticker: "ACME" },
  ];
  render(<PrintSources citations={citations} report={report()} synthetic={false} />);
  const sources = screen.getByRole("region", { name: "Printed source references" });
  expect(sources).toHaveTextContent("Formula: D2 + F4 · Inputs: D2, F4");
  expect(sources).toHaveTextContent("Formula: F1 - F9 · Inputs: F1, F9");
  expect(screen.getByText("[F4] Revenue").parentElement).toHaveTextContent("Exact value: 14 USD");
  expect(screen.getByText("[F9] Formula input").parentElement).toHaveTextContent("Source details unavailable for this formula input");
});

it("preserves conflicting original and span values and both formula input sets", () => {
  render(<PrintSources synthetic={false} citations={[{ n: "D1", value: 4, unit: "USD", formula: "F1 + F2", inputs: ["F1", "F2"],
    evidence_span: { value: 5, unit: "shares", formula: "F3 + F4", inputs: ["F3", "F4"] } }]} />);
  const references = screen.getByRole("region", { name: "Printed source references" });
  expect(references).toHaveTextContent("conflicting value, unit, formula, inputs fields");
  expect(references).toHaveTextContent("F1 + F2");
  expect(references).toHaveTextContent("F3 + F4");
  expect(within(references).getAllByText(/Formula input$/)).toHaveLength(4);
});

it("prints peer cells using their own company and leaves missing derived formulas unavailable", () => {
  const data = report({ headline: [], sources: [], peer_table: [{ metric: "margin", label: "Margin", values: [{ evidence_id: "D8", ticker: "OTHER", company: "Other Corp", value: .3, unit: "ratio", period_label: "Q1 2026" }] }] });
  render(<PrintSources synthetic={false} citations={[]} report={data} />);
  expect(screen.getByText("[D8] Margin").parentElement).toHaveTextContent("OTHER");
  expect(screen.getByText("[D8] Margin").parentElement).toHaveTextContent("Exact value: 0.3 ratio");
  expect(screen.getByText("Derived formula: Unavailable in the supplied source records.")).toBeInTheDocument();
});

it.each([{ error_code: "service_error" }, { verification_failed: true }])("excludes report-only print references from failed answers: %j", (failure) => {
  const result: AnswerResult = { ...demo, ...failure, citations: [], report: report() };
  const client = new QueryClient({ defaultOptions: { queries: { enabled: false, retry: false } } });
  render(<QueryClientProvider client={client}><AnswerCard message={{ id: "failed", role: "assistant", pending: false, result } as AssistantMessage} isLast={false} /></QueryClientProvider>);
  expect(screen.queryByRole("region", { name: "Printed source references" })).not.toBeInTheDocument();
});
