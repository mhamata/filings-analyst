// The report card mirrors ui/report.py: the same figures, arrows, tags,
// chart order, table precedence and facts-table words.
import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import answerRendering from "../../tests/fixtures/answer_rendering.json";
import type { AnswerResult, Presentation, PresentationReport, Report } from "../src/api/answers";
import { fallbackPresentation } from "../src/features/chat/fallbacks";
import { EvidencePane } from "../src/features/evidence/EvidencePane";
import { ReportCard } from "../src/features/report/ReportCard";
import {
  chartBlocks,
  chartTitles,
  changeText,
  factsFilingText,
  factsSummary,
  fallbackReportWords,
  formatValue,
  peerValueText,
  reportCellCitation,
  showNotes,
  tableKeys,
  tableTitles,
} from "../src/lib/report";
import { useChatStore, type AssistantMessage } from "../src/state/chat";

interface FixtureCase {
  name: string;
  result: AnswerResult;
  presentation: Presentation;
}

// The fixture the Python side exports; its literal JSON type is widened to the contract types.
const fixture = answerRendering as unknown as { cases: FixtureCase[] };
const fixtureCase = (name: string): FixtureCase => {
  const found = fixture.cases.find((candidate) => candidate.name === name);
  if (!found) throw new Error(`fixture case missing: ${name}`);
  return found;
};

// Recharts measures its container with ResizeObserver, which jsdom lacks;
// a zero-size container also makes it warn, which is noise here.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}

const REPORT: Report = {
  company: "Apple Inc.",
  ticker: "AAPL",
  statements: ["income"],
  horizon: { quarters: 8, years: 0 },
  periods: ["Q2 2026", "Q3 2026"],
  latest_label: "Q3 2026",
  headline: [
    {
      key: "revenue",
      label: "Revenue",
      latest: { value: 109417e6, unit: "USD", period_label: "Q3 2026", evidence_id: "F8" },
      prior: { value: 94036e6, unit: "USD", period_label: "Q3 2025", evidence_id: "F5" },
      change: { value: 0.16356, unit: "ratio" },
    },
    {
      key: "gross_margin",
      label: "Gross margin",
      latest: { value: 0.501, unit: "ratio", period_label: "Q3 2026", evidence_id: "D171" },
      prior: { value: 0.465, unit: "ratio", period_label: "Q3 2025", evidence_id: "D168" },
      change: { value: -1.2, unit: "pp" },
    },
    {
      key: "eps_diluted",
      label: "Diluted EPS",
      latest: { value: 1.57, unit: "USD/shares", period_label: "Q3 2026", evidence_id: "F40" },
      prior: null,
      change: null,
    },
  ],
  series: {
    income: {
      periods: ["Q2 2026", "Q3 2026"],
      lines: [
        { key: "revenue", label: "Revenue", unit: "USD", values: [111184e6, 109417e6] },
        { key: "net_income", label: "Net income", unit: "USD", values: [null, 25000e6] },
      ],
    },
    margins: { periods: ["Q2 2026", "Q3 2026"], lines: [{ key: "gross_margin", label: "gross margin", unit: "ratio", values: [0.47, 0.501] }] },
    balance: { periods: ["Q2 2026", "Q3 2026"], lines: [{ key: "cash", label: "Cash", unit: "USD", values: [30e9, 31e9] }] },
  },
  notes: ["Fourth-quarter figures are derived as the fiscal year minus the first three quarters."],
  frame: { key: "income_statement", title: "Income statement", question: "What do the income statement's numbers say?" },
  sources: [
    {
      evidence_id: "F5",
      label: "Revenue",
      period_label: "Q3 2025",
      value: 94036e6,
      unit: "USD",
      form: "10-Q",
      filed: "2025-08-01",
      accession: "0000320193-25-000073",
      url: "https://www.sec.gov/Archives/edgar/data/320193/000032019325000073/aapl-20250628.htm",
    },
    {
      evidence_id: "F8",
      label: "Revenue",
      period_label: "Q3 2026",
      value: 109417e6,
      unit: "USD",
      form: "10-Q",
      filed: "2026-07-31",
      accession: "0000320193-26-000020",
      derived: true,
      derived_from: "year_to_date",
      url: null,
    },
  ],
};

/** presentation.report the way the API sends it: null where an element does not render. */
const words = (report: Report, overrides: Partial<PresentationReport> = {}): PresentationReport =>
  ({ ...fallbackReportWords(report), ...overrides }) as PresentationReport;

function analysisResult(report: Report, overrides: Partial<AnswerResult> = {}): AnswerResult {
  const base: AnswerResult = {
    answer: "Revenue was $109.4B in Q3 2026 [F8], up from $94.0B [F5]. Gross margin was 50.1% [D171].",
    route: "analysis",
    tier: 1,
    citations: [
      { n: "F8", company: "Apple Inc.", ticker: "AAPL", form: "10-Q", accession: "0000320193-26-000020" },
      { n: "D171", company: "Apple Inc.", ticker: "AAPL", form: "derived", accession: "0000320193-26-000020" },
    ],
    suggestions: [],
    enrichment: null,
    tickers: ["AAPL"],
    latency_ms: 0,
    can_rate: true,
    verification_failed: false,
    evidence_unavailable: false,
    outside_corpus_transcript: false,
    error_code: null,
    source_state: "sec_xbrl",
    omitted_sentences: 0,
    omitted_details: [],
    next_actions: [],
    report,
    query_id: 1,
    is_synthetic: false,
    ...overrides,
  };
  return { ...base, presentation: { ...fallbackPresentation(base), report: words(report) } };
}

function seed(id: string, result: AnswerResult): void {
  const message: AssistantMessage = {
    id,
    role: "assistant",
    pending: false,
    label: "Done",
    node: "finish",
    step: 4,
    draft: 1,
    words: 0,
    result,
    background: null,
    rating: 0,
    webRating: 0,
    ratingError: null,
    showNegativeFeedback: false,
    question: "Analyze Apple's income statement",
    ticker: "AAPL",
    charge: true,
    enrich: false,
  };
  useChatStore.setState({ messages: [message], evidence: null });
}

function renderCard(result: AnswerResult, id = "a1") {
  seed(id, result);
  return render(<ReportCard report={result.report as Report} presentation={result.presentation as Presentation} answerId={id} />);
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
  vi.spyOn(console, "warn").mockImplementation(() => {});
});

beforeEach(() => {
  useChatStore.getState().reset();
});

describe("report values", () => {
  it("formats every unit the way ui/report.py does", () => {
    expect(formatValue(109417e6, "USD")).toBe("$109.4B");
    expect(formatValue(-1.2e9, "USD")).toBe("-$1.2B");
    expect(formatValue(25.5e6, "USD")).toBe("$25.5M");
    expect(formatValue(1234, "USD")).toBe("$1,234");
    expect(formatValue(0.501, "ratio")).toBe("50.1%");
    expect(formatValue(-1.23, "pp")).toBe("-1.2 pp");
    expect(formatValue(1.2, "pp")).toBe("+1.2 pp");
    expect(formatValue(1.57, "USD/shares")).toBe("$1.57");
    expect(formatValue(15.0e9, "shares")).toBe("15.00B");
    expect(formatValue(250e6, "shares")).toBe("250.0M");
    expect(formatValue(4, "periods")).toBe("4");
    expect(formatValue(null, "USD")).toBe("—");
    expect(formatValue(undefined, "ratio")).toBe("—");
    expect(formatValue(12.5, "days")).toBe("12.5");
  });

  it("turns a change into a delta arrow with the pp versus percent rule", () => {
    expect(changeText({ value: 0.16356, unit: "ratio" })).toEqual({ text: "▲ 16.4%", direction: "up" });
    expect(changeText({ value: -1.2, unit: "pp" })).toEqual({ text: "▼ 1.2 pp", direction: "down" });
    expect(changeText({ value: 0, unit: "ratio" })).toEqual({ text: "▲ 0.0%", direction: "up" });
    expect(changeText(null)).toEqual({ text: "—", direction: "flat" });
  });

  it("preserves peer multiple precision and reads a ratio as a percent", () => {
    expect(peerValueText({ ticker: "AAPL", company: "Apple", period_label: "Q3 2026", value: 1.7389, unit: "ratio", display: "multiple", evidence_id: "D3" })).toBe("1.7389×");
    expect(peerValueText({ ticker: "AAPL", company: "Apple", period_label: "Q3 2026", value: 0.465, unit: "ratio", display: "percent", evidence_id: "D4" })).toBe("46.5%");
  });
});

describe("report charts", () => {
  it("draws one chart per requested statement, in statement order, with USD titled in billions", () => {
    expect(chartBlocks(REPORT).map((block) => block.title)).toEqual(["Income statement (US$ billions)", "Margins"]);
    expect(chartTitles({ ...REPORT, statements: ["income", "balance", "cash_flow"] })).toEqual({
      income: "Income statement (US$ billions)",
      margins: "Margins",
      balance: "Balance sheet (US$ billions)",
    });
  });

  it("scales USD points to billions and keeps ratios raw for the percent axis", () => {
    const [income, margins] = chartBlocks(REPORT);
    expect(income.kind).toBe("usd");
    expect(income.points[0]).toEqual({ period: "Q2 2026", revenue: 111.184, net_income: null });
    expect(margins.kind).toBe("ratio");
    expect(margins.points[1]).toEqual({ period: "Q3 2026", gross_margin: 0.501 });
  });

  it("draws nothing for a compact follow-up unless a focus line is set", () => {
    expect(chartBlocks({ ...REPORT, compact: true })).toEqual([]);
    const focused = chartBlocks({ ...REPORT, compact: true, focus_chart: "cash" });
    expect(focused.map((block) => block.title)).toEqual(["Balance sheet (US$ billions)"]);
    expect(focused[0].lines.map((line) => line.key)).toEqual(["cash"]);
  });

  it("follows the presentation's chart titles when they are sent", () => {
    const blocks = chartBlocks(REPORT, { margins: "Margins", income: "Income statement (US$ billions)" });
    expect(blocks.map((block) => block.key)).toEqual(["margins", "income"]);
  });
});

describe("report card", () => {
  it("renders the headline table with the year-ago quarter, arrows, chips and the derived tag", () => {
    renderCard(analysisResult(REPORT));
    expect(screen.getByText("Headline · Q3 2026 vs Q3 2025")).toBeInTheDocument();
    const table = document.querySelector("table.headline") as HTMLElement;
    const headers = within(table).getAllByRole("columnheader").map((cell) => cell.textContent);
    expect(headers).toEqual(["Line", "Q3 2026", "Q3 2025", "Change"]);
    // The facts table repeats the revenue cells, so look inside the headline table.
    expect(within(table).getByText("$109.4B")).toBeInTheDocument();
    expect(within(table).getByText("$94.0B")).toBeInTheDocument();
    expect(within(table).getByText("▲ 16.4%")).toHaveClass("up");
    expect(within(table).getByText("▼ 1.2 pp")).toHaveClass("down");
    const margin = within(table).getByText("Gross margin").closest("td");
    expect(within(margin as HTMLElement).getByText("derived")).toHaveClass("tag");
    expect(screen.getByRole("button", { name: "Go to source F8" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Go to source D171" })).toBeInTheDocument();
    const eps = screen.getByText("Diluted EPS").closest("tr") as HTMLElement;
    expect(within(eps).getAllByText("—")).toHaveLength(2);
  });

  it("titles the charts in order beneath the table", () => {
    renderCard(analysisResult(REPORT));
    expect(screen.getAllByRole("figure").map((box) => box.getAttribute("aria-label"))).toEqual(["Income statement (US$ billions)", "Margins"]);
  });

  it("hides the headline table and the charts for a compact follow-up", () => {
    const report = { ...REPORT, compact: true };
    renderCard(analysisResult(report));
    expect(screen.queryByText(/^Headline ·/)).not.toBeInTheDocument();
    expect(screen.queryByRole("figure")).not.toBeInTheDocument();
    expect(screen.getByText("Facts used · 2 statement cells from 2 filings")).toBeInTheDocument();
  });

  it("draws only the focus line's chart for a compact change question", () => {
    const report = { ...REPORT, compact: true, focus_chart: "revenue" };
    renderCard(analysisResult(report));
    expect(screen.queryByText(/^Headline ·/)).not.toBeInTheDocument();
    expect(screen.getAllByRole("figure").map((box) => box.getAttribute("aria-label"))).toEqual(["Income statement (US$ billions)"]);
  });

  it("lists the facts used with anchors, the derived note and a link only where a URL exists", () => {
    renderCard(analysisResult(REPORT));
    expect(screen.getByText("Facts used · 2 statement cells from 2 filings")).toBeInTheDocument();
    const row = document.getElementById("src-a1-f8") as HTMLElement;
    expect(row).not.toBeNull();
    expect(row.textContent).toContain("10-Q · filed 2026-07-31 · derived from year-to-date");
    expect(row.textContent).toContain("0000320193-26-000020");
    expect(screen.getAllByRole("link", { name: /Open the filing behind/ })).toHaveLength(1);
    expect(screen.getByRole("link", { name: "Open the filing behind F5 in a new tab" })).toHaveAttribute("href", REPORT.sources?.[0].url ?? "");
  });

  it("opens any facts row in the evidence pane, cited or not, by a row click or its button", () => {
    renderCard(analysisResult(REPORT));
    fireEvent.click(document.getElementById("src-a1-f8") as HTMLElement);
    expect(useChatStore.getState().evidence).toEqual({ answerId: "a1", n: "F8" });
    // F5 is a source of the report the narrative never cited; the pane can still show the cell.
    const prior = document.getElementById("src-a1-f5") as HTMLElement;
    expect(prior).toHaveClass("link");
    fireEvent.click(within(prior).getByRole("button", { name: "Open F5 in the evidence pane" }));
    expect(useChatStore.getState().evidence).toEqual({ answerId: "a1", n: "F5" });
  });

  it("opens a headline cell the narrative never cited, rebuilt from the report", () => {
    const { result, presentation } = structuredClone(fixtureCase("demo analysis report"));
    const identifier = result.report!.headline!.find((row) => row.key === "net_income")!.prior!.evidence_id;
    // Exercise an incomplete response explicitly; the actual demo now closes every source.
    result.citations = result.citations.filter((citation) => String(citation.n) !== identifier);
    result.report!.sources = result.report!.sources?.filter((row) => row.evidence_id !== identifier);
    seed("demo", { ...result, presentation });
    render(
      <>
        <ReportCard report={result.report as Report} presentation={presentation} answerId="demo" />
        <EvidencePane />
      </>,
    );
    // The prior net-income cell must still be inspectable without a source card.
    expect(result.citations.some((citation) => String(citation.n) === identifier)).toBe(false);
    expect(result.report?.sources?.some((row) => row.evidence_id === identifier)).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: `Go to source ${identifier}` }));
    expect(useChatStore.getState().evidence).toEqual({ answerId: "demo", n: identifier });
    const pane = screen.getByTestId("evidence");
    expect(within(pane).getByText(`[${identifier}]`)).toHaveClass("n");
    expect(within(pane).getByText("Apple Inc. (AAPL) · SYNTHETIC")).toHaveClass("doc");
    expect(within(pane).getByText("Net income: $24.6 billion")).toHaveClass("fact");
    const cell = pane.querySelector(".excerpt tr.hl") as HTMLElement;
    expect(cell).toHaveTextContent("Net income");
    expect(cell).toHaveTextContent("Q2 2025");
    expect(within(cell).getByText("$24.6B")).toHaveClass("num");
    expect(pane.querySelector(".binding")).toHaveTextContent(`Binding · [${identifier}]Cell Net income · USD · period ended Q2 2025`);
    expect(screen.getByRole("button", { name: `Go to source ${identifier}` })).toHaveClass("on");
  });

  it("rebuilds a cell from the facts row first, then a peer cell, then a headline cell, and a D id as a computed figure", () => {
    const fromRow = reportCellCitation(REPORT, "F5");
    expect(fromRow).toMatchObject({ n: "F5", company: "Apple Inc.", ticker: "AAPL", metric: "Revenue", value: 94036e6, unit: "USD", period_label: "Q3 2025", form: "10-Q", filed_date: "2025-08-01", accession: "0000320193-25-000073" });
    expect(fromRow?.evidence_span).toEqual({ kind: "structured_fact", value: 94036e6, unit: "USD", period_end: undefined });
    expect(reportCellCitation(REPORT, "f40")).toMatchObject({ n: "F40", metric: "Diluted EPS", value: 1.57, unit: "USD/shares", period_label: "Q3 2026" });
    expect(reportCellCitation(REPORT, "D168")?.evidence_span).toEqual({ kind: "derived_fact", value: 0.465, unit: "ratio" });
    const peer: Report = {
      ...REPORT,
      headline: [],
      peer_table: [{ metric: "gross_margin", label: "gross margin", values: [{ ticker: "MSFT", company: "Microsoft", period_label: "Q4 2026", value: 0.69, unit: "ratio", display: "percent", evidence_id: "D9" }] }],
    };
    expect(reportCellCitation(peer, "D9")).toMatchObject({ n: "D9", company: "Microsoft", ticker: "MSFT", metric: "gross margin", value: 0.69, unit: "ratio", period_label: "Q4 2026" });
    expect(reportCellCitation(REPORT, "F99")).toBeNull();
    expect(reportCellCitation(null, "F5")).toBeNull();
  });

  it("renders a report chip as plain text when no answer in the store can open it", () => {
    const result = analysisResult(REPORT);
    render(<ReportCard report={REPORT} presentation={result.presentation as Presentation} answerId="orphan" />);
    const table = document.querySelector("table.headline") as HTMLElement;
    expect(within(table).queryAllByRole("button")).toHaveLength(0);
    expect([...table.querySelectorAll("span.cref")].map((chip) => chip.textContent)).toEqual(["[F8]", "[F5]", "[D171]", "[D168]", "[F40]"]);
  });

  it("shows the data notes only when the narrative has no Data notes section", () => {
    const { unmount } = renderCard(analysisResult(REPORT));
    expect(screen.getByText("Data notes")).toBeInTheDocument();
    expect(screen.getByText(/Fourth-quarter figures are derived/)).toBeInTheDocument();
    unmount();
    renderCard(analysisResult(REPORT, { answer: "Headline:\nRevenue grew [F8].\n\nData notes:\nFourth-quarter figures are derived." }), "a2");
    expect(screen.queryByText("Data notes")).not.toBeInTheDocument();
    expect(showNotes(REPORT, "Data notes:\nx")).toBe(false);
    expect(showNotes(REPORT, "Headline:\nx")).toBe(true);
  });

  it("follows the presentation's show_notes flag over the narrative rule when it is sent", () => {
    expect(showNotes(REPORT, "Data notes:\nx", words(REPORT, { show_notes: true }))).toBe(true);
    expect(showNotes(REPORT, "Headline:\nx", words(REPORT, { show_notes: false }))).toBe(false);
    // An older presentation without the flag leaves the narrative rule in charge.
    expect(showNotes(REPORT, "Data notes:\nx", words(REPORT))).toBe(false);
    expect(showNotes(REPORT, null, words(REPORT))).toBe(true);
    expect(showNotes({ ...REPORT, notes: [] }, null, words(REPORT, { show_notes: true }))).toBe(false);
  });

  it("replaces the headline table with the peer table and shows a dash for a missing measure", () => {
    const report: Report = {
      ...REPORT,
      compact: true,
      headline: [],
      series: {},
      companies: [
        { ticker: "AAPL", company: "Apple", latest_label: "Q3 2026" },
        { ticker: "MSFT", company: "Microsoft", latest_label: "Q4 2026" },
      ],
      peer_table: [
        {
          metric: "gross_margin",
          label: "gross margin",
          kind: "pct",
          values: [
            { ticker: "AAPL", company: "Apple", period_label: "Q3 2026", value: 0.465, unit: "ratio", display: "percent", evidence_id: "D3" },
            { ticker: "MSFT", company: "Microsoft", period_label: "Q4 2026", value: 0.69, unit: "ratio", display: "percent", evidence_id: "D9" },
          ],
        },
        {
          metric: "cash_conversion",
          label: "cash conversion",
          kind: "times",
          values: [{ ticker: "AAPL", company: "Apple", period_label: "Q3 2026", value: 1.7389, unit: "ratio", display: "multiple", evidence_id: "D5" }],
        },
      ],
    };
    renderCard(analysisResult(report));
    expect(screen.getByText("Side by side · latest quarter of each company")).toBeInTheDocument();
    expect(screen.queryByText(/^Headline ·/)).not.toBeInTheDocument();
    const peer = document.querySelector("table.peer") as HTMLElement;
    const headers = within(peer).getAllByRole("columnheader").map((cell) => cell.textContent);
    expect(headers).toEqual(["Measure", "AAPLQ3 2026", "MSFTQ4 2026"]);
    expect(screen.getByText("1.7389×")).toBeInTheDocument();
    expect(screen.getByText("69.0%")).toBeInTheDocument();
    const conversion = screen.getByText("cash conversion").closest("tr") as HTMLElement;
    expect(within(conversion).getByText("—")).toHaveClass("flat");
  });

  it("caps extracted tables at three of fourteen rows and dashes empty cells", () => {
    const rows = Array.from({ length: 20 }, (_, index) => ({ label: `Row ${index + 1}`, cells: [String(index + 1), index === 0 ? null : "1"] }));
    const table = { key: "t1", scale: "millions", columns: ["Q3 2026", "Share"], rows };
    const report: Report = { ...REPORT, compact: true, headline: [], series: {}, sources: [], tables: [table, { ...table, key: "t2" }, { ...table, key: "t3" }, { ...table, key: "t4" }] };
    expect(tableTitles(report)).toEqual(Array(3).fill("Table read from the filing (figures in millions)"));
    renderCard(analysisResult(report));
    expect(screen.getAllByText("Table read from the filing (figures in millions)")).toHaveLength(3);
    const tables = screen.getAllByRole("table");
    expect(tables).toHaveLength(3);
    expect(within(tables[0]).getAllByRole("row")).toHaveLength(15);
    expect(within(tables[0]).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(["Row", "Q3 2026", "Share"]);
    expect(within(tables[0]).getAllByText("—")).toHaveLength(1);
    expect(screen.queryByText("Row 15")).not.toBeInTheDocument();
  });

  it("keys extracted tables by their own key unless it repeats or is empty", () => {
    expect(tableKeys([{ key: "t1" }, { key: "t1" }, { key: "t2" }, { key: "" }])).toEqual(["t1-0", "t1-1", "t2", "table-3"]);
    const table = { key: "same", scale: "millions", columns: ["Q3 2026"], rows: [{ label: "Revenue", cells: ["1"] }] };
    const report: Report = { ...REPORT, compact: true, headline: [], series: {}, sources: [], tables: [table, { ...table }, { ...table }] };
    const errors = vi.spyOn(console, "error").mockImplementation(() => {});
    renderCard(analysisResult(report));
    expect(screen.getAllByRole("table")).toHaveLength(3);
    expect(errors.mock.calls.flat().join(" ")).not.toContain("same key");
    errors.mockRestore();
  });

  it("renders the demo analysis fixture with the presentation's words and no facts table", () => {
    const { result, presentation } = fixtureCase("demo analysis report");
    seed("demo", { ...result, presentation });
    render(<ReportCard report={result.report as Report} presentation={presentation} answerId="demo" />);
    expect(screen.getByText("Headline · Q2 2026 vs Q2 2025")).toBeInTheDocument();
    expect(screen.getAllByRole("figure").map((box) => box.getAttribute("aria-label"))).toEqual(["Income statement (US$ billions)", "Margins"]);
    expect(screen.queryByTestId("facts")).not.toBeInTheDocument();
    // The demo narrative carries its own Data notes section.
    expect(screen.queryByText("Data notes")).not.toBeInTheDocument();
  });

  it("rebuilds the words when a result arrives without its presentation", () => {
    expect(factsSummary(REPORT)).toBe("Facts used · 2 statement cells from 2 filings");
    expect(factsFilingText(REPORT.sources?.[1] as NonNullable<Report["sources"]>[number])).toBe("10-Q · filed 2026-07-31 · derived from year-to-date");
    const fallback = fallbackReportWords({ ...REPORT, compact: true });
    expect(fallback.headline_title).toBeNull();
    expect(fallback.chart_titles).toEqual({});
    expect(fallbackReportWords(REPORT, { synthetic: true }).facts_summary).toBeNull();
  });
});
