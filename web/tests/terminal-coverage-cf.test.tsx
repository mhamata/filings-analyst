// CF filing index: each row's coverage state from the server, by accession.
import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { filingCoverage } from "../src/features/coverage/models";
import { FilingCoverageState, CoverageSourceNote, useFilingCoverage } from "../src/terminal/windows/cfCoverage";
import { assessed, COVERAGE_ACCESSION } from "./coverage-fixtures";
import { fail, installApi, renderWindow, runtime } from "./terminal-windows-a-fixtures";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function Row({ accession, form }: { accession: string; form: string }) {
  const lookup = useFilingCoverage("GPN");
  return <div><CoverageSourceNote lookup={lookup} /><p data-testid="row"><FilingCoverageState lookup={lookup} accession={accession} form={form} /></p></div>;
}

describe("CF coverage states", () => {
  it("marks a failed filing as not indexed with its reason", async () => {
    installApi({ "/api/runtime": runtime, "/api/companies/GPN/coverage": assessed() });
    renderWindow(<Row accession={COVERAGE_ACCESSION} form="10-Q" />, { issuer: "GPN" });
    expect(await within(await screen.findByTestId("row")).findByText("not indexed")).toBeInTheDocument();
    expect(screen.getByTestId("row")).toHaveTextContent("not indexed Indexing failed on a rate limit; retry pending.");
  });

  it("marks an indexed filing", async () => {
    installApi({ "/api/runtime": runtime, "/api/companies/GPN/coverage": assessed() });
    renderWindow(<Row accession="0001123360-26-000010" form="10-K" />, { issuer: "GPN" });
    expect(await screen.findByText("indexed")).toBeInTheDocument();
  });

  it("says where the states come from", async () => {
    installApi({ "/api/runtime": runtime, "/api/companies/GPN/coverage": assessed() });
    renderWindow(<Row accession={COVERAGE_ACCESSION} form="10-Q" />, { issuer: "GPN" });
    expect(await screen.findByText(/Coverage states from the filing corpus \(filings through 2026-09-08; 2 registered filings for GPN\)/)).toBeInTheDocument();
  });

  it("names a failed coverage read on the list and each row", async () => {
    installApi({ "/api/runtime": runtime, "/api/companies/GPN/coverage": fail(503, "Coverage is unavailable right now.") });
    renderWindow(<Row accession={COVERAGE_ACCESSION} form="10-Q" />, { issuer: "GPN" });
    expect(await screen.findByText("Coverage states: could not load: Coverage is unavailable right now..")).toBeInTheDocument();
    expect(screen.getByText("coverage not assessed")).toBeInTheDocument();
  });
});

describe("filingCoverage", () => {
  it("puts a form the corpus does not collect outside the corpus", () => {
    expect(filingCoverage(assessed(), false, null, "0000000000-26-000001", "DEF 14A").kind).toBe("outside");
  });

  it("puts a collected form the corpus lacks as not in the corpus", () => {
    expect(filingCoverage(assessed(), false, null, "0000000000-26-000001", "8-K").kind).toBe("absent");
  });

  it("does not assess a row without an accession", () => {
    expect(filingCoverage(assessed(), false, null, null, "10-K").kind).toBe("unknown");
  });
});

describe("CF filing index with coverage", () => {
  it("offers Read for a filing the coverage row says is indexed, even outside the indexed feed", async () => {
    const { CFWindow } = await import("../src/terminal/windows/CF");
    installApi({ "/api/runtime": runtime, "/api/companies/GPN/coverage": assessed(),
      "/api/filings/recent": { filings: [], source: "Filing database", availability: "healthy", is_synthetic: false, message: "" },
      "/api/companies/GPN/filings": { filings: [{ form: "10-K", title: "Annual report", date: "Feb 20, 2026", filed: "2026-02-20", accession: "0001123360-26-000010", url: null }],
        source: "SEC EDGAR", availability: "healthy", is_synthetic: false, message: "" } });
    renderWindow(<CFWindow />, { issuer: "GPN", fn: "CF", st: { view: "index" } });
    expect(await screen.findByRole("button", { name: "Read GPN 10-K 0001123360-26-000010" })).toBeInTheDocument();
    expect(screen.getByText("Indexed (812 passages).")).toBeInTheDocument();
  });
});
