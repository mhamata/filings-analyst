import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CompanyDisclosuresOut, DisclosureNarrativeMetric } from "../src/features/company-disclosures/models";

const query = vi.hoisted(() => vi.fn());
vi.mock("../src/features/company-disclosures/queries", () => ({ useCompanyDisclosures: query }));
import { CompanyDisclosures } from "../src/features/company-disclosures/CompanyDisclosures";
import { NarrativeHistory } from "../src/features/company-disclosures/NarrativeHistory";
import { buildNarrativeHistory } from "../src/features/company-disclosures/narrative-history";
import * as historyExport from "../src/features/company-disclosures/narrative-history-export";
import { useDisclosureNavigation } from "../src/features/company-disclosures/state";
import { useChatStore } from "../src/state/chat";
import { useEvidenceStore } from "../src/state/evidence";

function metric(id: string, patch: Partial<DisclosureNarrativeMetric> = {}): DisclosureNarrativeMetric {
  const filing = { ticker: "META", company: "Meta Platforms, Inc.", cik: 1326801, accession: id, form: "10-Q",
    filing_date: "2026-07-30", report_date: "2026-06-30", document_id: 15, filename: `${id}.htm`, doc_type: "primary",
    source_url: `https://www.sec.gov/${id}.htm` };
  const observation: DisclosureNarrativeMetric = { id, metric_key: "meta_dap", label: "Family daily active people", filing,
    printed: "3.60 billion", value: 3_600_000_000, unit: "people", period_label: "June 2026", period_basis: "monthly_average",
    status: "available", reason: null, source_quote: "DAP was 3.60 billion on average for June 2026.", evidence_id: id,
    notes: ["Issuer estimate; inspect the definition."], bundle: { id, title: id, ticker: "META", is_synthetic: false, citations: [] }, ...patch };
  observation.bundle = { ...observation.bundle, citations: [{ n: observation.evidence_id, ticker: observation.filing.ticker,
    cik: observation.filing.cik, accession: observation.filing.accession, document_id: observation.filing.document_id,
    form: observation.filing.form, source_url: observation.filing.source_url, value: observation.value, unit: observation.unit,
    period_label: observation.period_label, snippet: observation.source_quote, chunk_ids: [98231],
    evidence_span: { kind: "filing_text", text: observation.source_quote, chunk_ids: [98231],
      period_label: observation.period_label, period_basis: observation.period_basis } }] };
  return observation;
}

const current = metric("meta-current");
const previous = metric("meta-previous", { period_label: "March 2026", printed: "3.56 billion", value: 3_560_000_000,
  source_quote: "DAP was 3.56 billion on average for March 2026." });
const quarterly = metric("meta-quarterly", { metric_key: "meta_ad_impressions_yoy", label: "Ad-impression growth",
  printed: "14%", value: 14, unit: "percent", period_label: "second quarter of 2026", period_basis: "quarterly_yoy",
  source_quote: "Ad impressions in the second quarter of 2026 increased by 14% year-over-year." });
const annual = metric("meta-annual", { ...quarterly, id: "meta-annual", evidence_id: "annual", filing: { ...quarterly.filing, accession: "meta-annual", form: "10-K" },
  printed: "12%", value: 12, period_label: "2025", period_basis: "annual_yoy",
  source_quote: "Ad impressions in 2025 increased by 12% year-over-year." });
const unsupported = metric("meta-unsupported", { metric_key: "meta_average_price_per_ad_yoy", label: "Average-price-per-ad growth",
  printed: "9%", value: null, unit: null, period_label: "Period not established", period_basis: "unknown", status: "unavailable",
  reason: "The comparison period could not be verified.", source_quote: "Average price per ad decreased by 9%." });

function response(metrics = [current, previous, quarterly, annual, unsupported]): CompanyDisclosuresOut {
  return { ticker: "META", company: "Meta Platforms, Inc.", source: "SEC · INDEXED DISCLOSURES", coverage: "indexed_passages",
    is_synthetic: false, availability: "degraded", message: "Bounded source history.", notes: ["Missing is not discontinued."],
    tables: [], narrative_metrics: metrics, versions: [...new Map(metrics.map((observation) => [observation.filing.accession, {
      accession: observation.filing.accession, form: observation.filing.form, filing_date: observation.filing.filing_date,
      report_date: observation.filing.report_date, tables: 0, narrative_metrics: 1, message: "Reported metric found.",
    }])).values()] };
}

beforeEach(() => {
  query.mockReturnValue({ data: response(), isLoading: false, isError: false, refetch: vi.fn() });
  useDisclosureNavigation.setState({ views: {} }); useChatStore.getState().reset(); useEvidenceStore.setState({ bundle: null });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("source-version operating metric history", () => {
  it("shows returned historical metrics in comparison without selecting each filing", () => {
    render(<CompanyDisclosures ticker="META" />);
    fireEvent.click(screen.getByRole("button", { name: "Compare filing versions" }));
    expect(within(screen.getByRole("region", { name: "Operating metric history" })).getAllByRole("columnheader")
      .map((header) => header.textContent)).toEqual(["Reported metric", "June 2026", "March 2026", "Reported metric", "second quarter of 2026", "Reported metric", "2025"]);
  });

  it("keeps monthly averages and annual rates out of the quarterly history", () => {
    render(<NarrativeHistory data={response()} />);
    const region = screen.getByRole("region", { name: "Quarterly year-over-year change history" });
    expect(within(region).getAllByRole("columnheader").map((header) => header.textContent)).toEqual(["Reported metric", "second quarter of 2026"]);
  });

  it("retains repeated period observations as distinct source versions", () => {
    const revised = metric("meta-revised", { printed: "3.61 billion", value: 3_610_000_000, source_quote: "DAP was 3.61 billion on average for June 2026." });
    render(<NarrativeHistory data={response([current, revised])} />);
    expect(screen.getAllByRole("article").map((article) => [article.getAttribute("aria-label"), article.textContent?.includes("Source version")]))
      .toEqual([["Family daily active people · June 2026 · meta-current", true], ["Family daily active people · June 2026 · meta-revised", true]]);
  });

  it("opens the exact historical bundle while preserving comparison mode and question use", () => {
    const view = render(<CompanyDisclosures ticker="META" />);
    fireEvent.click(screen.getByRole("button", { name: "Compare filing versions" }));
    fireEvent.click(screen.getByRole("button", { name: "Open Family daily active people March 2026 meta-previous filing source" }));
    view.unmount(); render(<CompanyDisclosures ticker="META" />);
    expect({ bundle: useEvidenceStore.getState().bundle, questions: useChatStore.getState().questionsAsked,
      compared: screen.getByRole("button", { name: "Compare filing versions" }).getAttribute("aria-pressed") })
      .toEqual({ bundle: previous.bundle, questions: 0, compared: "true" });
  });

  it("shows unverified readings with their reason and exact source outside supported period tables", () => {
    render(<NarrativeHistory data={response()} />);
    const region = screen.getByRole("region", { name: "Unverified or unaligned metric observations" });
    expect({ status: within(region).getByText("Unverified").textContent, reason: within(region).getByText(unsupported.reason!).textContent,
      sourceEnabled: !within(region).getByRole("button", { name: /meta-unsupported filing source/ }).hasAttribute("disabled") })
      .toEqual({ status: "Unverified", reason: unsupported.reason, sourceEnabled: true });
  });

  it("withholds a mismatched source even when its observation has an orderable period", () => {
    const broken = structuredClone(current); broken.bundle.citations[0].document_id = 999;
    render(<NarrativeHistory data={response([broken])} />);
    expect({ text: screen.getByText("Unverified").textContent, sourceDisabled: screen.getByRole("button", { name: /meta-current filing source/ }).hasAttribute("disabled") })
      .toEqual({ text: "Unverified", sourceDisabled: true });
  });

  it("exports all returned scoped observations with an explicit full-history action", () => {
    const data = response();
    const download = vi.spyOn(historyExport, "downloadNarrativeHistory").mockImplementation(() => undefined);
    render(<NarrativeHistory data={data} />);
    fireEvent.click(screen.getByRole("button", { name: "Export full metric history CSV" }));
    expect(download).toHaveBeenCalledWith(data, data.narrative_metrics);
  });

  it("reports a failed history export without claiming success", () => {
    vi.spyOn(historyExport, "downloadNarrativeHistory").mockImplementation(() => { throw new Error("Denied"); });
    render(<NarrativeHistory data={response()} />); fireEvent.click(screen.getByRole("button", { name: "Export full metric history CSV" }));
    expect(screen.getByRole("status")).toHaveTextContent("could not be downloaded");
  });
});

describe("observed history boundaries and complete export", () => {
  it("limits each basis to eight observed labels and preserves older observations for export", () => {
    const months = ["January", "February", "March", "April", "May", "June", "July", "August", "September"];
    const history = buildNarrativeHistory(response(months.map((month) => metric(month, { period_label: `${month} 2025` }))));
    expect({ labels: history.groups[0].periods.map((period) => period.label), omitted: history.groups[0].omittedPeriods, exported: history.metrics.length })
      .toEqual({ labels: ["September 2025", "August 2025", "July 2025", "June 2025", "May 2025", "April 2025", "March 2025", "February 2025"], omitted: 1, exported: 9 });
  });

  it("does not infer a missing quarter between returned quarter labels", () => {
    const history = buildNarrativeHistory(response([quarterly, metric("fourth", { ...quarterly, period_label: "fourth quarter of 2026" })]));
    expect(history.groups[0].periods.map((period) => period.label)).toEqual(["fourth quarter of 2026", "second quarter of 2026"]);
  });

  it("leaves unfamiliar period labels unaligned instead of using the filing report date", () => {
    const observation = metric("unspecified", { period_label: "Latest period" });
    const history = buildNarrativeHistory(response([observation]));
    expect({ groups: history.groups, unaligned: history.unaligned }).toEqual({ groups: [], unaligned: [observation] });
  });

  it("keeps changed labels and units in separate reported rows", () => {
    const changedLabel = metric("changed-label", { label: "Revised family daily active people" });
    const changedUnit = metric("changed-unit", { unit: "thousands of people" });
    const history = buildNarrativeHistory(response([current, changedLabel, changedUnit]));
    expect(history.groups[0].rows.map((row) => [row.label, row.unit])).toEqual([
      [current.label, "people"], [changedLabel.label, "people"], [current.label, "thousands of people"],
    ]);
  });

  it("excludes another company, data mode or absent filing from the history", () => {
    const foreign = metric("foreign", { filing: { ...current.filing, ticker: "AAPL" } });
    const synthetic = metric("synthetic", { bundle: { ...current.bundle, is_synthetic: true } });
    const absent = metric("absent");
    const data = response([current, foreign, synthetic]); data.narrative_metrics!.push(absent);
    expect(buildNarrativeHistory(data).metrics).toEqual([current]);
  });

  it("exports every filing version, exact period basis and complete source records with one header", () => {
    const data = response();
    const csv = historyExport.narrativeHistoryCsv(data, data.narrative_metrics!);
    expect({ headers: csv.match(/^"record_type"/gm)?.length, observations: csv.match(/^"observation"/gm)?.length,
      sources: csv.match(/^"source"/gm)?.length, monthly: csv.includes('"June 2026","monthly_average"'),
      annual: csv.includes('"2025","annual_yoy"'), unavailable: csv.includes('"Period not established","unknown","unavailable"'),
      exactQuote: csv.includes('""text"":""DAP was 3.56 billion on average for March 2026.""'),
      chunks: csv.includes('""chunk_ids"":[98231]') })
      .toEqual({ headers: 1, observations: 5, sources: 5, monthly: true, annual: true, unavailable: true, exactQuote: true, chunks: true });
  });

  it("retains conflicting source records while withholding the normalized export value", () => {
    const broken = structuredClone(current); broken.bundle.citations.push({ ...broken.bundle.citations[0], document_id: 999 });
    const csv = historyExport.narrativeHistoryCsv(response([broken]), [broken]);
    expect({ sources: csv.match(/^"source"/gm)?.length, sourceStatus: csv.match(/^"source_status"/gm)?.length,
      withheld: csv.includes('"3.60 billion","","people","June 2026","monthly_average","unavailable"') })
      .toEqual({ sources: 2, sourceStatus: 1, withheld: true });
  });

  it("refuses empty or foreign-mode history exports", () => {
    expect([[], [{ ...current, bundle: { ...current.bundle, is_synthetic: true } }]].map((observations) => {
      try { historyExport.narrativeHistoryCsv(response(), observations); return false; } catch { return true; }
    })).toEqual([true, true]);
  });
});
