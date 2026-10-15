// The changes route takes form and item (S5.3). These tests pin the request
// each scope sends (its path is the query key) and the rule that relabels a
// 10-Q's unrepeated base headings.
import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ workspace: vi.fn() }));
vi.mock("../src/features/documents/queries", () => ({ useWorkspaceQuery: mocks.workspace }));
import { useChanges } from "../src/features/changes/useChanges";
import { changesPath, comparableSection, notRepeatedInQuarter, rowLabels } from "../src/features/changes/models";

beforeEach(() => { mocks.workspace.mockReset().mockReturnValue({ data: undefined }); });

describe("changes request path", () => {
  it("sends no scope parameters for 10-K risk factors so existing callers keep their path", () => {
    expect(changesPath("AAPL")).toBe("/api/companies/AAPL/changes");
  });
  it("keeps the selected-filing parameter alone for 10-K risk factors", () => {
    expect(changesPath("AAPL", "0000320193-25-000079")).toBe("/api/companies/AAPL/changes?accession=0000320193-25-000079");
  });
  it("names the form and item for an MD&A comparison", () => {
    expect(changesPath("AAPL", undefined, "10-K-7")).toBe("/api/companies/AAPL/changes?form=10-K&item=7");
  });
  it("names the 10-Q form and the selected quarterly report", () => {
    expect(changesPath("BRK.B", "0001-26-1", "10-Q-1A")).toBe("/api/companies/BRK.B/changes?form=10-Q&item=1A&accession=0001-26-1");
  });
});

describe("useChanges", () => {
  it("keys the default comparison on today's path", () => {
    renderHook(() => useChanges("AAPL"));
    expect(mocks.workspace).toHaveBeenLastCalledWith("/api/companies/AAPL/changes");
  });
  it("keys each scope on its own form and item", () => {
    renderHook(() => useChanges("AAPL", undefined, "10-Q-1A"));
    expect(mocks.workspace).toHaveBeenLastCalledWith("/api/companies/AAPL/changes?form=10-Q&item=1A");
  });
});

const filing = (form: string) => ({ ticker: "AAPL", company: "Apple Inc.", cik: 320193, accession: `${form}-x`, form, filing_date: "2025-01-31",
  report_date: "2024-12-28", document_id: 1, filename: "f.htm", doc_type: "primary", source_url: null });
const counts = (latest: number, prior: number) => ({ added: 0, removed: 0, reworded: 0, unchanged: 0, latest_headings: latest, prior_headings: prior });

describe("not repeated in this 10-Q", () => {
  it.each([
    ["a 10-Q compared with a 10-K base", { form: "10-Q" as const, latest: filing("10-Q"), prior: filing("10-K"), counts: counts(30, 30) }, true],
    ["an updates-only 10-Q compared with a full 10-Q base", { form: "10-Q" as const, latest: filing("10-Q"), prior: filing("10-Q"), counts: counts(3, 10) }, true],
    ["a 10-Q that restates its 10-Q base in full", { form: "10-Q" as const, latest: filing("10-Q"), prior: filing("10-Q"), counts: counts(6, 6) }, false],
    ["a 10-K comparison", { form: "10-K" as const, latest: filing("10-K"), prior: filing("10-K"), counts: counts(1, 30) }, false],
  ])("applies to %s: %s", (_name, data, expected) => {
    expect(notRepeatedInQuarter(data)).toBe(expected);
  });
  it("replaces only the removed label", () => {
    expect(rowLabels({ form: "10-Q", latest: filing("10-Q"), prior: filing("10-K"), counts: counts(1, 1) })).toEqual({
      added: "Added wording", removed: "Not repeated in this 10-Q", reworded: "Reworded", unchanged: "Similar / unchanged" });
  });
});

describe("reader comparison sections", () => {
  it.each([["10-K", "1A", true], ["10-K", "7", true], ["10-K", "7A", false], ["10-Q", "PII-1A", true], ["10-Q", "PI-2", false], ["8-K", "1A", false]])(
    "offers a comparison from a %s at section %s: %s", (form, section, expected) => {
      expect(comparableSection(form, section)).toBe(expected);
    });
});
