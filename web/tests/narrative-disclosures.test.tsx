import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CompanyDisclosuresOut, DisclosureNarrativeMetric, DisclosureTable } from "../src/features/company-disclosures/models";

const query = vi.hoisted(() => vi.fn());
vi.mock("../src/features/company-disclosures/queries", () => ({ useCompanyDisclosures: query }));
import { CompanyDisclosures } from "../src/features/company-disclosures/CompanyDisclosures";
import { useDisclosureNavigation } from "../src/features/company-disclosures/state";
import { useChatStore } from "../src/state/chat";
import { useEvidenceStore } from "../src/state/evidence";
import { narrativeAmount } from "../src/features/company-disclosures/narrative";
import * as narrativeExport from "../src/features/company-disclosures/narrative-export";

const filing = { ticker: "META", company: "Meta Platforms, Inc.", cik: 1326801, accession: "meta-june-2026", form: "10-Q",
  filing_date: "2026-07-30", report_date: "2026-06-30", document_id: 15, filename: "meta-20260630.htm", doc_type: "primary",
  source_url: "https://www.sec.gov/meta-20260630.htm" };
const makeMetric = (id: string, patch: Partial<DisclosureNarrativeMetric> = {}): DisclosureNarrativeMetric => {
  const sourceQuote = "Family daily active people was 3.60 billion on average for June 2026.";
  const metric: DisclosureNarrativeMetric = { id, metric_key: "meta_dap", label: "Family daily active people", filing, printed: "3.60 billion", value: 3_600_000_000,
    unit: "people", period_label: "June 2026", period_basis: "monthly_average", status: "available", reason: null,
    source_quote: sourceQuote, evidence_id: id, notes: ["Reported estimate; inspect the issuer's definition."],
    bundle: { id: `narrative-${id}`, ticker: "META", title: "META reported metric", is_synthetic: false,
      citations: [{ n: id, ticker: "META", cik: 1326801, accession: filing.accession, document_id: 15,
        form: "10-Q", snippet: sourceQuote, chunk_ids: [98231], source_url: filing.source_url,
        evidence_span: { kind: "filing_text", text: sourceQuote, chunk_ids: [98231] } }] }, ...patch };
  metric.bundle = { ...metric.bundle, citations: [{ ...metric.bundle.citations[0], snippet: metric.source_quote,
    accession: metric.filing.accession, document_id: metric.filing.document_id, form: metric.filing.form,
    value: metric.value, unit: metric.unit, period_label: metric.period_label,
    evidence_span: { kind: "filing_text", text: metric.source_quote, chunk_ids: [98231], period_label: metric.period_label, period_basis: metric.period_basis } }] };
  return metric;
};
const dap = makeMetric("dap");
const impressions = makeMetric("impressions", { metric_key: "meta_ad_impressions_yoy", label: "Ad-impression growth",
  printed: "14%", value: 14, unit: "percent", period_label: "Second quarter of 2026", period_basis: "quarterly_yoy",
  source_quote: "Ad impressions delivered across our Family of Apps in the second quarter of 2026 increased by 14% year-over-year." });
const price = makeMetric("price", { metric_key: "meta_average_price_per_ad_yoy", label: "Average-price-per-ad growth",
  printed: "12%", value: 12, unit: "percent", period_label: "Second quarter of 2026", period_basis: "quarterly_yoy",
  source_quote: "Average price per ad in the second quarter of 2026 increased by 12% year-over-year." });
const old = makeMetric("older-dap", { filing: { ...filing, accession: "meta-2025", form: "10-K", filing_date: "2026-01-29", report_date: "2025-12-31", document_id: 14 },
  printed: "3.58 billion", value: 3_580_000_000, period_label: "December 2025", source_quote: "DAP was 3.58 billion on average for December 2025." });
old.bundle.citations[0] = { ...old.bundle.citations[0], accession: "meta-2025", document_id: 14 };
const oldTable: DisclosureTable = { id: "old-table", title: "Reported advertising revenue", category: "segments", filing: old.filing,
  periods: [{ header: "2025", kind: "duration", end: "2025-12-31", months: 12, reason: null }], unit_text: "USD", context: "Reported revenue",
  layout_verified: true, raw_text: "Revenue | 2025\nAdvertising | 10", evidence_id: "older-dap", bundle: old.bundle, notes: [],
  rows: [{ label: "Advertising", definition: null, definition_evidence_id: null,
    cells: [{ printed: "10", value: 10, unit: "USD", evidence_id: "older-dap", reason: null,
      share: { value: null, unit: "percent", evidence_id: null, reason: "Unavailable" }, growth: { value: null, unit: "percent", evidence_id: null, reason: "Unavailable" } }] }] };
const data: CompanyDisclosuresOut = { ticker: "META", company: "Meta Platforms, Inc.", source: "SEC · INDEXED DISCLOSURES",
  coverage: "indexed_passages", is_synthetic: false, availability: "degraded", message: "Bounded as-reported source history.", notes: ["Missing is not discontinued."],
  versions: [{ accession: filing.accession, form: "10-Q", filing_date: filing.filing_date, report_date: filing.report_date, tables: 0, narrative_metrics: 3, message: "Reported metrics found." },
    { accession: "meta-2025", form: "10-K", filing_date: "2026-01-29", report_date: "2025-12-31", tables: 1, narrative_metrics: 1, message: "Reported metrics found." }],
  narrative_metrics: [dap, impressions, price, old], tables: [oldTable] };
const ready = (value = data) => ({ data: value, isLoading: false, isError: false, refetch: vi.fn() });
beforeEach(() => { query.mockReturnValue(ready()); useDisclosureNavigation.setState({ views: {} }); useChatStore.getState().reset(); useEvidenceStore.setState({ bundle: null }); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("operating metrics reported in filing prose", () => {
  it("selects the latest filing with narrative metrics before an older filing with tables", () => {
    render(<CompanyDisclosures ticker="META" />);
    expect(screen.getByLabelText("Filing version")).toHaveValue(filing.accession);
    expect(screen.getByText("3.60 billion")).toBeVisible();
    expect(screen.queryByText("3.58 billion")).not.toBeInTheDocument();
  });
  it("keeps monthly average people separate from quarterly reported growth rates", () => {
    render(<CompanyDisclosures ticker="META" />);
    expect(screen.getByText("3,600,000,000 people")).toBeVisible();
    expect(screen.getByText("Monthly average · issuer estimate")).toBeVisible();
    expect(screen.getByText("+14% year over year")).toBeVisible();
    expect(screen.getByText("+12% year over year")).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Year over year$/ })).not.toBeInTheDocument();
  });
  it("opens the selected metric's exact passage without using a question", () => {
    render(<CompanyDisclosures ticker="META" />);
    fireEvent.click(screen.getByRole("button", { name: "Open Family daily active people June 2026 filing source" }));
    expect(useEvidenceStore.getState().bundle).toEqual(dap.bundle);
    expect(useChatStore.getState().questionsAsked).toBe(0);
  });
  it("restores a historical narrative-only selection after its evidence visit", () => {
    const first = render(<CompanyDisclosures ticker="META" />);
    fireEvent.change(screen.getByLabelText("Filing version"), { target: { value: "meta-2025" } });
    fireEvent.change(screen.getByLabelText("Disclosure type"), { target: { value: "operating_metrics" } });
    fireEvent.click(screen.getByRole("button", { name: "Open Family daily active people December 2025 filing source" }));
    first.unmount(); render(<CompanyDisclosures ticker="META" />);
    expect(screen.getByLabelText("Filing version")).toHaveValue("meta-2025");
    expect(screen.getByLabelText("Disclosure type")).toHaveValue("operating_metrics");
    expect(screen.getByText("3.58 billion")).toBeVisible();
    expect(useEvidenceStore.getState().bundle?.citations[0]).toMatchObject({ document_id: 14, accession: "meta-2025" });
  });
  it("filters filing-text metrics out of the segments-only view", () => {
    render(<CompanyDisclosures ticker="META" />);
    fireEvent.change(screen.getByLabelText("Disclosure type"), { target: { value: "segments" } });
    expect(screen.queryByRole("region", { name: "Operating metrics reported in filing text" })).not.toBeInTheDocument();
  });
  it("retains annual reported growth as annual rather than relabeling it a fourth quarter", () => {
    query.mockReturnValue(ready({ ...data, narrative_metrics: [makeMetric("annual", { ...impressions, period_label: "2025", period_basis: "annual_yoy" })] }));
    render(<CompanyDisclosures ticker="META" />);
    expect(screen.getByText("Annual year-over-year change")).toBeVisible();
    expect(screen.queryByText(/Quarterly year-over-year change/)).not.toBeInTheDocument();
  });
  it("shows conflicting observations as unverified while retaining their source wording", () => {
    query.mockReturnValue(ready({ ...data, narrative_metrics: [makeMetric("conflict", { status: "unavailable", value: null, reason: "Two inspected passages disagree.", source_quote: "Reported 3.60 billion. Another source reports 3.61 billion." })] }));
    render(<CompanyDisclosures ticker="META" />);
    expect(screen.getByText("Unverified")).toBeVisible();
    expect(screen.getByText("Two inspected passages disagree.")).toBeVisible();
    fireEvent.click(screen.getByText("Read the filing wording"));
    expect(screen.getByText("Reported 3.60 billion. Another source reports 3.61 billion.")).toBeVisible();
    expect(screen.getByRole("button", { name: /Open Family daily active people/ })).toBeEnabled();
  });
  it.each(["missing", "duplicate", "wrong filing", "wrong document"])("withholds a normalized number and passage navigation for a %s source", (problem) => {
    const broken = structuredClone(dap);
    if (problem === "missing") broken.bundle.citations = [];
    if (problem === "duplicate") broken.bundle.citations.push({ ...broken.bundle.citations[0] });
    if (problem === "wrong filing") broken.bundle.citations[0].accession = "other-filing";
    if (problem === "wrong document") broken.bundle.citations[0].document_id = 999;
    query.mockReturnValue(ready({ ...data, narrative_metrics: [broken] })); render(<CompanyDisclosures ticker="META" />);
    expect(screen.getByRole("button", { name: /Open Family daily active people/ })).toBeDisabled();
    expect(screen.queryByText("3,600,000,000 people")).not.toBeInTheDocument();
  });
  it("does not render metrics belonging to another company or data mode", () => {
    query.mockReturnValue(ready({ ...data, narrative_metrics: [{ ...dap, filing: { ...filing, ticker: "AAPL" } },
      { ...impressions, bundle: { ...impressions.bundle, is_synthetic: true } }] }));
    render(<CompanyDisclosures ticker="META" />);
    expect(screen.queryByRole("region", { name: "Operating metrics reported in filing text" })).not.toBeInTheDocument();
  });
  it.each(["different quote", "different snippet", "different chunks", "different value", "different unit", "different period", "different basis"])("withholds a metric whose cited root has a %s", (problem) => {
    const broken = structuredClone(dap), source = broken.bundle.citations[0];
    if (problem === "different quote") source.evidence_span!.text = "A different metric in the same filing.";
    if (problem === "different snippet") source.snippet = "An unrelated passage in the same filing.";
    if (problem === "different chunks") source.evidence_span!.chunk_ids = [123];
    if (problem === "different value") source.value = 3_610_000_000;
    if (problem === "different unit") source.unit = "USD";
    if (problem === "different period") source.period_label = "December 2025";
    if (problem === "different basis") source.evidence_span!.period_basis = "quarterly_yoy";
    query.mockReturnValue(ready({ ...data, narrative_metrics: [broken] })); render(<CompanyDisclosures ticker="META" />);
    expect(screen.getByRole("button", { name: /Open Family daily active people/ })).toBeDisabled();
    expect(screen.queryByText("3,600,000,000 people")).not.toBeInTheDocument();
  });
  it("hides cached narrative readings when source refresh fails", () => {
    query.mockReturnValue({ ...ready(), isError: true, error: new Error("Unavailable") });
    render(<CompanyDisclosures ticker="META" />);
    expect(screen.queryByText("3.60 billion")).not.toBeInTheDocument();
  });
  it("exports only the selected filing's narrative observations", () => {
    const download = vi.spyOn(narrativeExport, "downloadNarrativeDisclosure").mockImplementation(() => undefined);
    render(<CompanyDisclosures ticker="META" />);
    fireEvent.change(screen.getByLabelText("Filing version"), { target: { value: "meta-2025" } });
    fireEvent.click(screen.getByRole("button", { name: "Export metrics CSV" }));
    expect(download).toHaveBeenCalledWith(data, [old]);
  });
  it("reports an unsuccessful metric download without claiming success", () => {
    vi.spyOn(narrativeExport, "downloadNarrativeDisclosure").mockImplementation(() => { throw new Error("Denied"); });
    render(<CompanyDisclosures ticker="META" />); fireEvent.click(screen.getByRole("button", { name: "Export metrics CSV" }));
    expect(screen.getByRole("status")).toHaveTextContent("could not be downloaded");
  });
});

describe("narrative metric amounts and exports", () => {
  it("preserves zero people and a negative reported rate without percentage rescaling", () => {
    expect([narrativeAmount(makeMetric("zero", { value: 0, printed: "0", source_quote: "DAP was 0 on average for June 2026." })),
      narrativeAmount(makeMetric("decline", { ...impressions, value: -2, printed: "2%", source_quote: "Ad impressions decreased by 2% year-over-year." }))]).toEqual(["0 people", "-2% year over year"]);
  });
  it.each([NaN, Infinity, -Infinity])("withholds a non-finite reported amount", (value) => {
    expect(narrativeAmount({ ...dap, value })).toBeNull();
  });
  it("withholds unsupported units and mismatched measurement bases", () => {
    expect([narrativeAmount({ ...dap, unit: "USD" }), narrativeAmount({ ...impressions, period_basis: "unknown" })]).toEqual([null, null]);
  });
  it("exports literal values, normalized units, explicit periods and the exact passage record", () => {
    const csv = narrativeExport.narrativeDisclosureCsv(data, [dap, impressions]);
    expect(csv).toContain('"3.60 billion",3600000000,"people","June 2026","monthly_average","available"');
    expect(csv).toContain('"14%",14,"percent","Second quarter of 2026","quarterly_yoy","available"');
    expect(csv).toContain('""chunk_ids"":[98231]');
    expect(csv).not.toContain('"calculation"');
  });
  it("keeps formula-like wording literal and withheld numeric values empty in CSV", () => {
    const csv = narrativeExport.narrativeDisclosureCsv(data, [{ ...dap, printed: "=3+1", value: null, status: "unavailable", reason: "Ambiguous" }]);
    expect(csv).toContain('"\'=3+1","","people"');
    expect(csv).toContain('"unavailable","Ambiguous"');
  });
  it("refuses a mixed-filing or foreign-mode export", () => {
    expect(() => narrativeExport.narrativeDisclosureCsv(data, [dap, old])).toThrow("one exact filing");
    expect(() => narrativeExport.narrativeDisclosureCsv(data, [{ ...dap, bundle: { ...dap.bundle, is_synthetic: true } }])).toThrow("one exact filing");
  });
});
