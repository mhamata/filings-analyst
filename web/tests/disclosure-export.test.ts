import { describe, expect, it } from "vitest";
import { disclosureCsv } from "../src/features/company-disclosures/export";
import type { CompanyDisclosuresOut, DisclosureCalculation, DisclosureTable } from "../src/features/company-disclosures/models";

const missing: DisclosureCalculation = { value: null, unit: "percent", evidence_id: null, reason: "No comparable prior column." };
function fixture(): { data: CompanyDisclosuresOut; table: DisclosureTable } {
  const table: DisclosureTable = {
    id: "table-older", title: "Historical platform activity", category: "operating_metrics", layout_verified: true,
    context: "As reported, including comparative periods.", raw_text: "Metric | Year ended December 31, 2024\nSubscribers | 0\nRetention | —",
    unit_text: "Subscribers in thousands; retention in percent",
    filing: { ticker: "ACME", company: "Acme Corp", cik: 123, accession: "older-accession", form: "10-K", filing_date: "2025-02-10", report_date: "2024-12-31", document_id: 99, filename: "older.htm", doc_type: "primary", source_url: "https://www.sec.gov/older.htm" },
    periods: [{ header: "Year ended December 31, 2024", end: "2024-12-31", months: 12, kind: "duration", reason: null }],
    rows: [
      { label: "Subscribers at period end", definition: "Includes active, paying subscribers.\nExcludes trials.", definition_evidence_id: "DEF1", cells: [{ printed: "0", value: 0, unit: "subscribers", period_kind: "instant", evidence_id: "C1", reason: null,
        share: { value: 0, unit: "percent", evidence_id: "D1", reason: null }, growth: missing }] },
      { label: "Retention", definition: null, definition_evidence_id: null, cells: [{ printed: "—", value: null, unit: "percent", evidence_id: "C2", reason: "The issuer printed a dash; it is not zero.", share: missing,
        growth: { value: -2, unit: "pp", evidence_id: "D3", reason: null } }] },
    ], evidence_id: "T1", notes: ["Do not join totals across filing versions."],
    bundle: { id: "older-bundle", title: "Historical activity", ticker: "ACME", is_synthetic: false, citations: [
      { n: "T1", ticker: "ACME", accession: "older-accession", snippet: "The entire original table.", url: "https://www.sec.gov/older.htm#table" },
      { n: "C1", ticker: "ACME", accession: "older-accession", value: 0, unit: "subscribers", evidence_span: { text: "Original subscribers cell.", period_end: "2024-12-31" }, url: "https://www.sec.gov/older.htm#subscribers" },
      { n: "C2", ticker: "ACME", accession: "older-accession", snippet: "Retention —" },
      { n: "DEF1", ticker: "ACME", accession: "older-accession", evidence_span: { text: "Includes active, paying subscribers.\nExcludes trials." }, url: "https://www.sec.gov/older.htm#definition" },
      { n: "D1", derived: true, formula: "C1 / D2 * 100", inputs: ["C1", "D2"] },
      { n: "D2", derived: true, evidence_span: { formula: "F8 + F9", inputs: ["F8", "F9"] } },
      { n: "F8", value: 100, unit: "subscribers", source_url: "https://www.sec.gov/older.htm#total", url: "https://www.sec.gov/older.htm#footnote" },
      { n: "D3", derived: true, value: -2, unit: "pp", evidence_span: { formula: "C3 - C4", inputs: ["C3", "C4"] } },
    ] },
  };
  return { table, data: { ticker: "ACME", company: "Acme Corp", tables: [table], versions: [], coverage: "indexed_passages", source: "SEC · INDEXED DISCLOSURES", is_synthetic: false, availability: "degraded", message: "Partial indexed coverage.", notes: ["Missing does not mean discontinued."] } };
}

/** Parse quoted CSV, including multiline raw passages, as a spreadsheet does. */
function records(text: string): Record<string, string>[] {
  const rows: string[][] = []; let row: string[] = [], field = "", quoted = false;
  for (let index = 0; index < text.length; index++) {
    const char = text[index];
    if (char === '"') {
      if (quoted && text[index + 1] === '"') { field += '"'; index++; }
      else quoted = !quoted;
    } else if (char === "," && !quoted) { row.push(field); field = ""; }
    else if (char === "\r" && text[index + 1] === "\n" && !quoted) { row.push(field); rows.push(row); row = []; field = ""; index++; }
    else field += char;
  }
  const header = rows.shift()!;
  return rows.map((cells) => Object.fromEntries(header.map((key, index) => [key, cells[index]])));
}

describe("disclosure CSV exports", () => {
  it("retains the selected filing identity, complete raw table and issuer definition", () => {
    const { data, table } = fixture(), exported = records(disclosureCsv(data, table));
    const metadata = exported.find((row) => row.record_type === "table")!;
    expect(metadata).toMatchObject({ accession: "older-accession", form: "10-K", filed: "2025-02-10", filing_report_date: "2024-12-31", document_id: "99", document_filename: "older.htm", table_id: "table-older", raw_table_text: table.raw_text, context: table.context, unit_text: table.unit_text, data_mode: "filed passages", coverage: "indexed_passages" });
    expect(JSON.parse(metadata.notes)).toEqual([...data.notes, ...table.notes]);
    expect(exported.find((row) => row.record_type === "definition")).toMatchObject({ definition: table.rows[0].definition, definition_evidence_id: "DEF1" });
    expect(exported.every((row) => row.accession === "older-accession")).toBe(true);
  });

  it("distinguishes numeric zero from a printed dash and keeps ending balances as of their exact date", () => {
    const { data, table } = fixture(), cells = records(disclosureCsv(data, table)).filter((row) => row.record_type === "cell");
    expect(cells[0]).toMatchObject({ printed_value: "0", normalized_value: "0", unit: "subscribers", period_kind: "instant", period_end: "2024-12-31", duration_months: "", printed_header: "Year ended December 31, 2024" });
    expect(cells[1]).toMatchObject({ printed_value: "—", normalized_value: "", unit: "percent", unavailable_reason: "The issuer printed a dash; it is not zero.", period_kind: "duration", duration_months: "12" });
  });

  it("exports ambiguous layouts as original text without normalized values or dates", () => {
    const { data, table } = fixture(); table.layout_verified = false;
    const exported = records(disclosureCsv(data, table));
    expect(exported.find((row) => row.record_type === "table")?.raw_table_text).toBe(table.raw_text);
    expect(exported.filter((row) => ["cell", "calculation"].includes(row.record_type)).every((row) => row.normalized_value === "" && row.period_end === "" && row.duration_months === "" && row.period_kind === "unknown" && row.unavailable_reason.includes("ambiguous"))).toBe(true);
  });

  it("preserves nested formula source links, complete source records and explicitly missing inputs", () => {
    const { data, table } = fixture(), exported = records(disclosureCsv(data, table));
    const calculation = exported.find((row) => row.record_type === "calculation" && row.evidence_id === "D1")!;
    expect(calculation).toMatchObject({ formula: "C1 / D2 * 100", input_ids: "C1; D2", normalized_value: "0", unit: "percent" });
    expect(JSON.parse(calculation.source_links)).toEqual(expect.arrayContaining(["https://www.sec.gov/older.htm#subscribers", "https://www.sec.gov/older.htm#total", "https://www.sec.gov/older.htm#footnote"]));
    const sources = exported.filter((row) => row.record_type === "source");
    expect(sources.slice(0, table.bundle.citations.length).map((row) => JSON.parse(row.source_evidence))).toEqual(table.bundle.citations);
    expect(sources.find((row) => row.evidence_id === "F9")).toMatchObject({ unavailable_reason: "Source record unavailable for this referenced evidence ID.", source_evidence: '{"n":"F9","unavailable":true}' });
  });

  it("retains percentage-point units and negative numbers without interpreting them as text formulas", () => {
    const { data, table } = fixture();
    const calculation = records(disclosureCsv(data, table)).find((row) => row.record_type === "calculation" && row.evidence_id === "D3");
    expect(calculation).toMatchObject({ normalized_value: "-2", unit: "pp", formula: "C3 - C4" });
  });

  it("keeps missing and conflicting formulas explicit instead of inferring a calculation", () => {
    const { data, table } = fixture();
    table.bundle.citations.find((source) => source.n === "D1")!.evidence_span = { formula: "C1 / F8 * 100", inputs: ["C1", "F8"] };
    table.bundle.citations = table.bundle.citations.filter((source) => source.n !== "D3");
    const calculations = records(disclosureCsv(data, table)).filter((row) => row.record_type === "calculation");
    expect(calculations.find((row) => row.evidence_id === "D1")).toMatchObject({ formula: "", unavailable_reason: "Conflicting formula source records; inspect the full source evidence." });
    expect(calculations.find((row) => row.evidence_id === "D3")).toMatchObject({ formula: "", unavailable_reason: "Formula unavailable in the supplied source records." });
  });

  it("terminates cyclic graphs and retains duplicate source identities without choosing one", () => {
    const { data, table } = fixture();
    table.bundle.citations.push({ n: "D2", value: 999, formula: "D1", inputs: ["D1"], url: "javascript:alert(1)" });
    const sources = records(disclosureCsv(data, table)).filter((row) => row.record_type === "source");
    expect(sources.filter((row) => row.evidence_id === "D2").map((row) => JSON.parse(row.source_evidence))).toEqual(table.bundle.citations.filter((source) => source.n === "D2"));
    expect(sources.every((row) => !row.source_links.includes("javascript:"))).toBe(true);
  });

  it.each(["=HYPERLINK(\"evil\")", " +SUM(1,2)", "-12", "@SUM(1,2)", "\tformula", "\nformula"])("keeps spreadsheet input %j literal while preserving quotes and line breaks", (input) => {
    const { data, table } = fixture(); table.rows[0].label = input; table.raw_text = `${input}\nA \"quoted\", printed table`;
    const exported = records(disclosureCsv(data, table));
    expect(exported.find((row) => row.record_type === "cell")?.row_label).toBe(`'${input}`);
    expect(exported.find((row) => row.record_type === "table")?.raw_table_text).toBe(`'${table.raw_text}`);
  });

  it("marks synthetic exports explicitly in every record", () => {
    const { data, table } = fixture(); data.is_synthetic = true; data.coverage = "synthetic";
    expect(records(disclosureCsv(data, table)).every((row) => row.data_mode === "synthetic demo" && row.coverage === "synthetic")).toBe(true);
  });
});
