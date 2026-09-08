import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Citation } from "../src/api/answers";
import type { CompanyDisclosuresOut, DisclosureNarrativeMetric } from "../src/features/company-disclosures/models";
import captured from "./fixtures/microsoft-narrative-september-2026.json";

const query = vi.hoisted(() => vi.fn());
vi.mock("../src/features/company-disclosures/queries", () => ({ useCompanyDisclosures: query }));
import { CompanyDisclosures } from "../src/features/company-disclosures/CompanyDisclosures";
import { NarrativeHistory } from "../src/features/company-disclosures/NarrativeHistory";
import { NarrativeMetrics } from "../src/features/company-disclosures/NarrativeMetrics";
import { buildNarrativeHistory } from "../src/features/company-disclosures/narrative-history";
import { narrativeHistoryCsv } from "../src/features/company-disclosures/narrative-history-export";
import { hasNarrativeSource, narrativeValue } from "../src/features/company-disclosures/narrative";
import { useDisclosureNavigation } from "../src/features/company-disclosures/state";
import { useChatStore } from "../src/state/chat";
import { useEvidenceStore } from "../src/state/evidence";

// Actual bounded backend response captured September 7, 2026 from the reviewed
// cached/indexed Microsoft sources, without fetching or generating new content.
// Fixture SHA-256: bddaf58bf9447c5c258dc7d276fbfa648389fc99d99a4cab952279162f26fc0d.
function observations(): DisclosureNarrativeMetric[] {
  return structuredClone(captured.narrative_metrics) as unknown as DisclosureNarrativeMetric[];
}
function response(metrics = observations()): CompanyDisclosuresOut {
  const filings = [...new Map(metrics.map((metric) => [metric.filing.accession, metric.filing])).values()];
  return { ticker: "MSFT", company: "MICROSOFT CORP", source: "SEC · INDEXED DISCLOSURES", coverage: "indexed_passages",
    is_synthetic: false, availability: "degraded", message: "Bounded source observations.", notes: [], tables: [], narrative_metrics: metrics,
    versions: filings.map((filing) => ({ accession: filing.accession, form: filing.form, filing_date: filing.filing_date,
      report_date: filing.report_date, tables: 0, narrative_metrics: metrics.filter((metric) => metric.filing.accession === filing.accession).length,
      message: "Exact source observations." })) };
}
function observation(key: DisclosureNarrativeMetric["metric_key"], basis: DisclosureNarrativeMetric["period_basis"]): DisclosureNarrativeMetric {
  const metric = observations().find((candidate) => candidate.metric_key === key && candidate.period_basis === basis);
  if (!metric) throw new Error(`Missing source observation ${key} ${basis}`);
  return metric;
}
function root(metric: DisclosureNarrativeMetric): Citation {
  const source = metric.bundle.citations.find((citation) => String(citation.n) === metric.evidence_id);
  if (!source) throw new Error("Missing original source root");
  return source;
}
function supporting(metric: DisclosureNarrativeMetric, role: "period" | "unit" | "definition"): Citation {
  const id = metric.supporting_evidence?.find((entry) => entry.role === role)?.evidence_id;
  const source = metric.bundle.citations.find((citation) => String(citation.n) === id);
  if (!source) throw new Error(`Missing supporting ${role} source`);
  return source;
}

// Parse CSV as a reviewer would receive it, including quoted multiline sources.
// Assertions inspect decoded records rather than matching serializer punctuation.
function csvRecords(csv: string): Record<string, string>[] {
  const rows: string[][] = [], row: string[] = [];
  let field = "", quoted = false;
  for (let index = 0; index < csv.length; index += 1) {
    const character = csv[index];
    if (character === '"') {
      if (quoted && csv[index + 1] === '"') { field += '"'; index += 1; }
      else quoted = !quoted;
    } else if (!quoted && character === ",") { row.push(field); field = ""; }
    else if (!quoted && character === "\n") { row.push(field.replace(/\r$/, "")); rows.push([...row]); row.length = 0; field = ""; }
    else field += character;
  }
  const [headers, ...records] = rows;
  return records.map((record) => Object.fromEntries(headers.map((header, index) => [header, record[index]])));
}

beforeEach(() => {
  query.mockReturnValue({ data: response(), isLoading: false, isError: false, refetch: vi.fn() });
  useDisclosureNavigation.setState({ views: {} }); useChatStore.getState().reset(); useEvidenceStore.setState({ bundle: null });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("Microsoft's exact reported observations", () => {
  it("shows all five supported values and leaves the sixth undated observation unverified", () => {
    const actual = observations().map((metric) => [metric.metric_key, metric.period_basis, narrativeValue(metric)]);
    expect(actual).toEqual([
      ["msft_commercial_rpo", "instant", 678_000_000_000], ["msft_cloud_revenue", "annual_revenue", 214_400_000_000],
      ["msft_azure_revenue_yoy", "annual_yoy", 41], ["msft_commercial_rpo", "unknown", null],
      ["msft_cloud_revenue", "quarterly_revenue", 59_300_000_000], ["msft_azure_revenue_yoy", "quarterly_yoy", 43],
    ]);
  });

  it("keeps quarter revenue, annual revenue, both growth rates and dated backlog in separate history tables", () => {
    const history = buildNarrativeHistory(response());
    expect(history.groups.map((group) => [group.basis, group.periods.map((period) => period.label),
      group.rows.flatMap((row) => [...row.observations.values()].flat().map((metric) => metric.value))])).toEqual([
      ["quarterly_yoy", ["quarter ended June 30, 2026"], [43]], ["annual_yoy", ["fiscal year 2026"], [41]],
      ["quarterly_revenue", ["quarter ended June 30, 2026"], [59_300_000_000]],
      ["annual_revenue", ["fiscal year 2026"], [214_400_000_000]], ["instant", ["as of June 30, 2026"], [678_000_000_000]],
    ]);
  });

  it("renders all six observations without putting the undated exhibit backlog into the dated balance table", () => {
    render(<NarrativeHistory data={response()} />);
    const balances = screen.getByRole("region", { name: "Balance at the reported date history" });
    const unverified = screen.getByRole("region", { name: "Unverified or unaligned metric observations" });
    expect(screen.getAllByRole("article")).toHaveLength(6);
    expect(within(balances).getAllByRole("article")).toHaveLength(1);
    expect(within(unverified).getByText("Unverified")).toBeVisible();
    expect(within(unverified).getByRole("button", { name: /Observation date not established/ })).toBeEnabled();
  });

  it("reopens the exact annual observation from history with all supporting sources and no question charge", () => {
    const annual = observation("msft_cloud_revenue", "annual_revenue");
    const view = render(<CompanyDisclosures ticker="MSFT" />);
    fireEvent.click(screen.getByRole("button", { name: "Compare filing versions" }));
    fireEvent.click(screen.getByRole("button", { name: `Open ${annual.label} ${annual.period_label} ${annual.filing.accession} filing source` }));
    view.unmount(); render(<CompanyDisclosures ticker="MSFT" />);
    expect({ bundle: useEvidenceStore.getState().bundle, questions: useChatStore.getState().questionsAsked,
      compared: screen.getByRole("button", { name: "Compare filing versions" }).getAttribute("aria-pressed") })
      .toEqual({ bundle: annual.bundle, questions: 0, compared: "true" });
  });

  it("exports every observation and unchanged source context with explicit unavailable status for undated backlog", () => {
    const data = response(), records = csvRecords(narrativeHistoryCsv(data, data.narrative_metrics!));
    const exported = records.filter((record) => record.record_type === "observation");
    expect(exported).toHaveLength(6);
    expect(exported.filter((record) => record.status === "available")).toHaveLength(5);
    for (const metric of data.narrative_metrics!) {
      const row = exported.find((record) => record.metric_id === metric.id)!;
      expect({ value: row.normalized_value, basis: row.period_basis, end: row.period_end, precision: row.printed_precision,
        contexts: JSON.parse(row.supporting_evidence), sources: records.filter((record) => record.record_type === "source" && record.metric_id === metric.id).map((record) => JSON.parse(record.source_evidence)) })
        .toEqual({ value: metric.value === null ? "" : String(metric.value), basis: metric.period_basis, end: metric.period_end ?? "", precision: String(metric.printed_precision),
          contexts: metric.supporting_evidence, sources: metric.bundle.citations });
    }
  });
});

type Mutation = (metric: DisclosureNarrativeMetric) => void;
const failures: Array<[string, Mutation]> = [
  ["missing period source", (metric) => { const missing = supporting(metric, "period").n; metric.bundle.citations = metric.bundle.citations.filter((source) => source.n !== missing); }],
  ["missing unit source", (metric) => { const missing = supporting(metric, "unit").n; metric.bundle.citations = metric.bundle.citations.filter((source) => source.n !== missing); }],
  ["missing definition source", (metric) => { const missing = supporting(metric, "definition").n; metric.bundle.citations = metric.bundle.citations.filter((source) => source.n !== missing); }],
  ["wrong supporting company", (metric) => { supporting(metric, "unit").ticker = "META"; }],
  ["wrong supporting role", (metric) => { supporting(metric, "unit").evidence_span!.evidence_role = "period"; }],
  ["wrong supporting accession URL", (metric) => { supporting(metric, "definition").source_url = "https://www.sec.gov/Archives/edgar/data/789019/000119312526000001/other.htm"; }],
  ["duplicate source identity", (metric) => { metric.bundle.citations.push(structuredClone(root(metric))); }],
  ["different root input graph", (metric) => { root(metric).inputs = []; }],
  ["changed period label", (metric) => { metric.period_label = "fiscal year 2025"; }],
  ["impossible period end even when root metadata agrees", (metric) => { metric.period_end = "2026-02-30"; root(metric).period_end = metric.period_end; root(metric).evidence_span!.period_end = metric.period_end; }],
  ["unsupported unit even when root metadata agrees", (metric) => { metric.unit = "people"; root(metric).unit = "people"; }],
  ["changed normalized value even when root metadata agrees", (metric) => { metric.value! += 100_000_000; root(metric).value = metric.value; }],
  ["changed printed token", (metric) => { metric.printed = "$59.4 billion"; }],
  ["changed printed precision even when root metadata agrees", (metric) => { metric.printed_precision = 10_000_000; root(metric).evidence_span!.printed_precision = metric.printed_precision; }],
  ["changed literal indexed quote", (metric) => { root(metric).evidence_span!.chunk_content = String(root(metric).evidence_span!.chunk_content).replace("$59.3 billion", "$59.4 billion"); }],
  ["invalid source fingerprint", (metric) => { root(metric).evidence_span!.chunk_content_sha256 = "unverified"; }],
];

// Independent source review found these ownership combinations outside the
// initial value/identity checks. Keep them as consumer-level regression cases.
const reviewedFailures: Array<[string, "quarterly_revenue" | "annual_revenue", Mutation]> = [
  ["a period source owned by the other annual document", "quarterly_revenue", (metric) => {
    const target = supporting(metric, "period"), foreign = supporting(observation("msft_cloud_revenue", "annual_revenue"), "period");
    Object.assign(target, structuredClone(foreign), { n: target.n });
  }],
  ["a supporting indexed source with no chunk identifiers", "quarterly_revenue", (metric) => {
    const target = supporting(metric, "period"); delete target.chunk_ids; delete target.evidence_span!.chunk_ids;
  }],
  ["a supporting definition for a different metric", "quarterly_revenue", (metric) => { supporting(metric, "definition").evidence_span!.metric_key = "msft_commercial_rpo"; }],
  ["a claimed period after the original filing date", "quarterly_revenue", (metric) => {
    metric.period_end = "2027-06-30"; root(metric).period_end = metric.period_end; root(metric).evidence_span!.period_end = metric.period_end;
  }],
  ["coordinated period metadata that disagrees with its literal source", "quarterly_revenue", (metric) => {
    metric.period_end = "2025-06-30"; metric.period_label = metric.period_label.replace("2026", "2025");
    root(metric).period_end = metric.period_end; root(metric).period_label = metric.period_label;
    root(metric).evidence_span!.period_end = metric.period_end; root(metric).evidence_span!.period_label = metric.period_label;
  }],
  ["a supporting unit source with a different document fingerprint", "quarterly_revenue", (metric) => { supporting(metric, "unit").evidence_span!.document_content_sha256 = "0".repeat(64); }],
  ["quarterly metadata substituted into an annual filing form", "quarterly_revenue", (metric) => { metric.filing.form = "10-K"; metric.filing.doc_type = "primary"; root(metric).form = "10-K"; }],
  ["an extra source outside the supporting graph", "quarterly_revenue", (metric) => {
    const extra = structuredClone(supporting(metric, "definition")); extra.n += "-extra"; metric.bundle.citations.push(extra);
  }],
  ["raw source coordinates inconsistent with the saved text length", "annual_revenue", (metric) => {
    metric.bundle.citations.find((source) => source.evidence_span?.kind === "raw_filing_source")!.evidence_span!.end! += 1;
  }],
  ["a raw source fingerprint inconsistent with its own indexed document", "annual_revenue", (metric) => {
    metric.bundle.citations.find((source) => source.evidence_span?.kind === "raw_filing_source")!.evidence_span!.source_sha256 = "0".repeat(64);
  }],
  ["a definition replaced with raw unit metadata", "annual_revenue", (metric) => {
    const original = supporting(metric, "definition");
    const replacement = structuredClone(metric.bundle.citations.find((source) => source.evidence_span?.kind === "raw_filing_source")!);
    replacement.evidence_span!.evidence_role = "definition";
    metric.bundle.citations[metric.bundle.citations.indexOf(original)] = { ...replacement, n: original.n };
  }],
];

describe("Microsoft value withholding at the source boundary", () => {
  it.each(failures)("withholds a normalized value for %s", (_label, mutate) => {
    const metric = observation("msft_cloud_revenue", "quarterly_revenue"); mutate(metric);
    expect(narrativeValue(metric)).toBeNull();
  });

  it.each(reviewedFailures)("withholds a normalized value for %s", (_label, basis, mutate) => {
    const metric = observation("msft_cloud_revenue", basis); mutate(metric);
    expect(narrativeValue(metric)).toBeNull();
  });

  it("keeps the original quote available when a supporting definition is missing", () => {
    const metric = observation("msft_cloud_revenue", "quarterly_revenue");
    const missing = supporting(metric, "definition").n; metric.bundle.citations = metric.bundle.citations.filter((source) => source.n !== missing);
    render(<NarrativeMetrics data={response([metric])} metrics={[metric]} />);
    expect(screen.getByText("Unverified")).toBeVisible();
    expect(screen.getByRole("button", { name: /filing source$/ })).toBeEnabled();
    expect(screen.getByText(metric.source_quote)).toBeInTheDocument();
  });

  it("withholds the exported normalized value while retaining supplied source records for an incomplete graph", () => {
    const metric = observation("msft_cloud_revenue", "quarterly_revenue");
    const missing = supporting(metric, "period").n; metric.bundle.citations = metric.bundle.citations.filter((source) => source.n !== missing);
    const records = csvRecords(narrativeHistoryCsv(response([metric]), [metric]));
    expect(records.find((row) => row.record_type === "observation")).toMatchObject({ normalized_value: "", status: "unavailable", printed_value: "$59.3 billion" });
    expect(records.filter((row) => row.record_type === "source").map((row) => JSON.parse(row.source_evidence))).toEqual(metric.bundle.citations);
  });

  it("uses Unicode code point offsets when reading a quote and its printed amount", () => {
    const metric = observation("msft_cloud_revenue", "quarterly_revenue"), span = root(metric).evidence_span!;
    // A controlled Unicode-coordinate example derived from the fixture. This
    // does not purport to be another SEC source or a newly verified source hash.
    span.chunk_content = `🧾 ${span.chunk_content}`;
    span.start! += 2; span.end! += 2;
    span.value_start = Number(span.value_start) + 2; span.value_end = Number(span.value_end) + 2;
    expect([hasNarrativeSource(metric), narrativeValue(metric)]).toEqual([true, 59_300_000_000]);
    span.start! += 1;
    expect([hasNarrativeSource(metric), narrativeValue(metric)]).toEqual([false, null]);
  });
});
