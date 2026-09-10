import { describe, expect, it } from "vitest";
import type { Citation } from "../src/api/answers";
import { researchMemo } from "../src/features/research/export";
import { createResearchPin, type ResearchPin } from "../src/features/research/store";

const sourceUrl = "https://www.sec.gov/Archives/edgar/data/789019/000119312526323660/msft-20260630.htm";
function source(id: string, fields: Partial<Citation> = {}): Citation {
  return { n: id, ticker: "MSFT", company: "Microsoft", accession: "0001193125-26-323660", form: "10-K",
    filed_date: "2026-07-29", source_url: sourceUrl, document_id: 9, section: "7", ...fields };
}
function pin(root: Citation, dependencies: Citation[] = []): ResearchPin {
  const sources = new Map(dependencies.map((citation) => [String(citation.n), citation]));
  const saved = createResearchPin(root, (id) => sources.get(id), false);
  if (!saved) throw new Error("The test requires a complete saved source graph");
  return { ...saved, savedAt: "2026-09-07T15:00:00.000Z" };
}

describe("research memo evidence continuity", () => {
  it("keeps quarter and annual flows distinct when both end on the same date", () => {
    const quarter = source("Q1", { value: 59_300_000_000, unit: "USD", period_end: "2026-06-30", period_label: "Quarter ended June 30, 2026",
      evidence_span: { kind: "filing_text", start_date: "2026-04-01", period_end: "2026-06-30", period_basis: "quarterly_revenue" } });
    const annual = source("A1", { value: 214_400_000_000, unit: "USD", period_end: "2026-06-30", period_label: "Year ended June 30, 2026",
      evidence_span: { kind: "filing_text", start_date: "2025-07-01", period_end: "2026-06-30", period_basis: "annual_revenue" } });
    const memo = researchMemo("MSFT", "", [pin(quarter), pin(annual)]);
    expect(memo).toContain("Period start: 2026-04-01");
    expect(memo).toContain("Period start: 2025-07-01");
    expect(memo).toContain("Period basis: quarterly_revenue");
    expect(memo).toContain("Period basis: annual_revenue");
    expect(memo.match(/Period end: 2026-06-30/g)).toHaveLength(2);
  });

  it.each([
    ["June 2026", "monthly_average"], ["Q2 2026", "quarterly_yoy"], ["2025", "annual_yoy"],
  ])("retains the reported narrative period %s and its basis %s without inventing boundaries", (period, basis) => {
    const saved = pin(source("N1", { period_label: period,
      evidence_span: { kind: "filing_text", period_label: period, period_basis: basis, text: "Literal issuer observation." } }));
    const memo = researchMemo("MSFT", "", [saved]);
    expect(memo).toContain(`Period label: ${period}`);
    expect(memo).toContain(`Period basis: ${basis}`);
    expect(memo).toContain("Period start: Unknown");
    expect(memo).toContain("Period end: Unknown");
  });

  it("keeps an instant stock distinct from the original table's flow heading", () => {
    const saved = pin(source("T1", { period_end: "2026-06-30", period_label: "As of June 30, 2026", period_kind: "instant",
      evidence_span: { kind: "filing_text", column: "Three Months Ended June 30, 2026", period_kind: "instant", unit_basis: "Literal dollar-symbol cells; no ISO currency is inferred." } }));
    const memo = researchMemo("MSFT", "", [saved]);
    expect(memo).toContain("Period kind: instant");
    expect(memo).toContain("Source column: Three Months Ended June 30, 2026");
    expect(memo).toContain("Unit basis: Literal dollar-symbol cells; no ISO currency is inferred.");
  });

  it("retains exact saved source locations and both distinct source texts", () => {
    const saved = pin(source("N1", { chunk_id: 102507, chunk_ids: [102507, 102509], snippet: "The concise saved excerpt.",
      evidence_span: { kind: "filing_text", document_id: 9, chunk_id: 102507, chunk_ids: [102507, 102509],
        offset_basis: "indexed_chunk", start: 870, end: 1068, text: "The complete literal source passage.", source_sha256: "a".repeat(64) } }));
    const memo = researchMemo("MSFT", "", [saved]);
    expect(memo).toContain("Filed date: 2026-07-29");
    expect(memo).toContain("Section: 7");
    expect(memo).toContain("Document: 9");
    expect(memo).toContain("Primary indexed passage: 102507");
    expect(memo).toContain("Indexed passages: 102507, 102509");
    expect(memo).toContain("Offset basis: indexed_chunk");
    expect(memo).toContain("Recorded start offset: 870");
    expect(memo).toContain("Recorded end offset: 1068");
    expect(memo).toContain(`Source SHA-256: ${"a".repeat(64)}`);
    expect(memo).toContain("The concise saved excerpt.");
    expect(memo).toContain("The complete literal source passage.");
    expect(memo).toContain("Source snapshot created: 2026-09-07T15:00:00.000Z");
  });

  it("preserves raw filing support without presenting its coordinates as indexed passages", () => {
    const saved = pin(source("R1", { header: "Annual report currency declaration", evidence_span: {
      kind: "raw_filing_source", text: "Amounts are presented in US dollars.", source_sha256: "b".repeat(64),
      offset_basis: "raw_html", start: 130, end: 174,
    } }));
    const memo = researchMemo("MSFT", "", [saved]);
    expect(memo).toContain("Evidence kind: raw_filing_source");
    expect(memo).toContain("Raw filing source support");
    expect(memo).toContain("Offset basis: raw_html");
    expect(memo).toContain("Recorded start offset: 130");
    expect(memo).toContain("Recorded end offset: 174");
    expect(memo).toContain(`Source SHA-256: ${"b".repeat(64)}`);
    expect(memo).not.toContain("Indexed passages:");
    expect(memo).not.toContain("Primary indexed passage:");
  });

  it("does not infer raw source coordinates or a fingerprint when the saved source lacks them", () => {
    const memo = researchMemo("MSFT", "", [pin(source("R1", { evidence_span: { kind: "raw_filing_source", text: "A retained raw-source statement." } }))]);
    expect(memo).toContain("Offset basis: Unknown");
    expect(memo).toContain("Recorded start offset: Unknown");
    expect(memo).toContain("Recorded end offset: Unknown");
    expect(memo).toContain("Source SHA-256: Unknown");
  });

  it("preserves each raw supporting source's role and element without copying the root's numerical meaning onto it", () => {
    const root = source("N1", { value: 214_400_000_000, unit: "USD", period_label: "Year ended June 30, 2026", inputs: ["N1-unit", "N1-period"],
      evidence_span: { kind: "filing_text", chunk_ids: [102510], period_basis: "annual_revenue", inputs: ["N1-unit", "N1-period"],
        supporting_evidence: [{ role: "unit", evidence_id: "N1-unit" }, { role: "period", evidence_id: "N1-period" }] } });
    const support = (id: string, role: string, text: string) => source(id, { evidence_span: {
      kind: "raw_filing_source", evidence_role: role, offset_basis: "cached_document", source_sha256: "c".repeat(64),
      start: 130, end: 174, text, element_id: `source-${role}`,
    } });
    const saved = pin(root, [support("N1-unit", "unit", "Amounts are presented in US dollars."), support("N1-period", "period", "Year ended June 30, 2026.")]);
    const memo = researchMemo("MSFT", "", [saved]);
    expect(memo).toContain("Supporting evidence: unit · [N1-unit]");
    expect(memo).toContain("Supporting evidence: period · [N1-period]");
    expect(memo).toContain("Source element ID: source-unit");
    expect(memo).toContain("Source element ID: source-period");
    expect(memo).toContain("Evidence role: unit");
    expect(memo).toContain("Evidence role: period");
    expect(memo).toContain("Offset basis: cached_document");
    expect(memo.match(/Exact value: 214400000000 USD/g)).toHaveLength(1);
    expect(memo.match(/Indexed passages: 102510/g)).toHaveLength(1);
  });

  it("does not silently choose between conflicting saved period bases", () => {
    const saved = pin(source("N1", { period_basis: "quarterly_yoy", evidence_span: { period_basis: "annual_yoy" } }));
    expect(researchMemo("MSFT", "", [saved])).toContain("Period basis: Recorded fields differ; Citation: quarterly_yoy · Source span: annual_yoy");
  });

  it("keeps legacy period labels and exact end dates without inventing a period start", () => {
    const memo = researchMemo("MSFT", "", [pin(source("F1", { period: "2026-06-30" })), pin(source("N1", { period: "FY2026" }))]);
    expect(memo).toContain("Period end: 2026-06-30");
    expect(memo).toContain("Period label: FY2026");
    expect(memo.match(/Period start: Unknown/g)).toHaveLength(2);
  });

  it("exports every nested calculation input with its own complete period and original value", () => {
    const root = source("D1", { value: 0, unit: "USD", formula: "D2 - F3", inputs: ["D2", "F3"] });
    const saved = pin(root, [source("D2", { value: 5, unit: "USD", formula: "F1 + F2", inputs: ["F1", "F2"] }),
      source("F1", { value: 2, unit: "USD", evidence_span: { start_date: "2025-01-01", period_end: "2025-03-31" } }),
      source("F2", { value: 3, unit: "USD", evidence_span: { start_date: "2025-04-01", period_end: "2025-06-30" } }),
      source("F3", { value: 5, unit: "USD", evidence_span: { start_date: "2025-01-01", period_end: "2025-06-30" } })]);
    const original = JSON.stringify(saved), memo = researchMemo("MSFT", "", [saved]);
    expect(memo).toContain("Exact value: 0 USD");
    expect(memo).toContain("Inputs: D2, F3");
    expect(memo).toContain("Inputs: F1, F2");
    expect(memo).toContain("[F1]");
    expect(memo).toContain("[F2]");
    expect(memo).toContain("[F3]");
    expect(memo).toContain("Period start: 2025-04-01");
    expect(JSON.stringify(saved)).toBe(original);
  });

  it("keeps missing dates and unavailable figures explicit rather than making up a value or save time", () => {
    const saved = pin({ n: "F1", ticker: "MSFT", evidence_span: { kind: "structured_fact" } });
    const memo = researchMemo("MSFT", "Unfinished note", [saved]);
    expect(memo).toContain("Filed date: Unknown");
    expect(memo).toContain("Exact value: Unavailable");
    expect(memo).toContain("Note save time: Unknown");
    expect(memo).not.toContain("Exact value: 0");
  });

  it("keeps an unsupported narrative value unavailable while raw supporting text remains a separate source", () => {
    const saved = pin(source("N1", { value: null, unit: "USD", inputs: ["N1-period"], evidence_span: { kind: "filing_text", text: "The observation date was not established." } }),
      [source("N1-period", { value: null, evidence_span: { kind: "raw_filing_source", text: "A surrounding source section." } })]);
    expect(researchMemo("MSFT", "", [saved]).match(/Exact value: Unavailable/g)).toHaveLength(1);
  });

  it.each([
    ["saved", "Saved in this browser"], ["unsaved", "Unsaved changes in this tab"],
    ["conflict", "Unsaved changes · Conflict with another tab"], ["unconfirmed", "Save status unavailable"],
  ] as const)("exports a note's %s state beside the actual successful save time", (status, label) => {
    const memo = researchMemo("MSFT", "Personal interpretation\nthat is still separate from sources", [], [], {
      savedAt: "2026-09-06T12:34:56.000Z", status,
    });
    expect(memo).toContain(`Note save status: ${label}`);
    expect(memo).toContain("Last successful note save: 2026-09-06T12:34:56.000Z");
    expect(memo).toContain("Personal interpretation\nthat is still separate from sources");
  });

  it("preserves literal source text while excluding unsafe source links", () => {
    const saved = pin(source("N1", { header: "<script>Untrusted title</script>", source_url: "javascript:alert(1)",
      evidence_span: { kind: "filing_text", text: "Literal <img src=x onerror=alert(1)> source text." } }));
    const memo = researchMemo("MSFT", "My notes", [saved]);
    expect(memo).toContain("&lt;script&gt;Untrusted title&lt;/script&gt;");
    expect(memo).toContain("Literal &lt;img src=x onerror=alert(1)&gt; source text.");
    expect(memo).not.toContain("javascript:");
    expect(memo).not.toContain("<script>");
  });
});
