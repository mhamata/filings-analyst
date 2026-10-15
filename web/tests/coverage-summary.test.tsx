// Source coverage summary (classic view and terminal DES): counts by class, top
// gaps with reasons and as-of dates, withheld periods, and honest states.
import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CoverageSummary } from "../src/features/coverage/CoverageSummary";
import { assessed } from "./coverage-fixtures";
import { fail, installApi, PENDING, renderWindow, runtime } from "./terminal-windows-a-fixtures";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const PATH = "/api/companies/GPN/coverage";

describe("CoverageSummary", () => {
  it("shows counts by class", async () => {
    installApi({ "/api/runtime": runtime, [PATH]: assessed() });
    renderWindow(<CoverageSummary ticker="GPN" variant="classic" />);
    const counts = await screen.findByRole("list", { name: /GPN coverage cells by class, 91 cells/ });
    expect(within(counts).getByText("23").closest("li")).toHaveTextContent("23 unavailable");
  });

  it("lists the top gaps with their reasons and as-of dates", async () => {
    installApi({ "/api/runtime": runtime, [PATH]: assessed() });
    renderWindow(<CoverageSummary ticker="GPN" variant="terminal" gapLimit={2} />);
    const gaps = await screen.findByRole("list", { name: "Top coverage gaps" });
    expect(within(gaps).getAllByRole("listitem")[1]).toHaveTextContent("Filing text indexed · Q2 2026Indexing failed on a rate limit; retry pending.as of 2026-09-08");
  });

  it("says how many gaps are not listed", async () => {
    installApi({ "/api/runtime": runtime, [PATH]: assessed() });
    renderWindow(<CoverageSummary ticker="GPN" variant="terminal" gapLimit={2} />);
    expect(await screen.findByText("35 more gaps in the window are not listed here.")).toBeInTheDocument();
  });

  it("lists withheld periods with their rule", async () => {
    installApi({ "/api/runtime": runtime, [PATH]: assessed() });
    renderWindow(<CoverageSummary ticker="GPN" variant="classic" />);
    expect(await screen.findByText("Withheld periods (1)")).toBeInTheDocument();
    expect(screen.getByText("withheld.derived_q4_restated_year")).toBeInTheDocument();
  });

  it("shows the as-of dates of the corpus, the facts and the SEC calendar", async () => {
    installApi({ "/api/runtime": runtime, [PATH]: assessed() });
    renderWindow(<CoverageSummary ticker="GPN" variant="classic" />);
    expect(await screen.findByText(/Corpus filings through/)).toHaveTextContent("Corpus filings through 2026-09-08 · XBRL facts filed through 2026-08-05 · SEC filing calendar fetched 2026-09-09 · assessed 2026-10-15");
  });

  it("names an uncached SEC calendar", async () => {
    const data = assessed();
    installApi({ "/api/runtime": runtime, [PATH]: { ...data, calendar: { status: "unavailable", fetched_at: null, reason: "The SEC filing calendar is not cached." } } });
    renderWindow(<CoverageSummary ticker="GPN" variant="classic" />);
    expect(await screen.findByRole("note")).toHaveTextContent("The SEC filing calendar is not cached.");
  });

  it("shows a loading state", () => {
    installApi({ "/api/runtime": runtime, [PATH]: PENDING });
    renderWindow(<CoverageSummary ticker="GPN" variant="classic" />);
    return screen.findByText("Loading source coverage…");
  });

  it("shows a failure with a retry", async () => {
    installApi({ "/api/runtime": runtime, [PATH]: fail(503, "Coverage is unavailable right now.") });
    renderWindow(<CoverageSummary ticker="GPN" variant="classic" />);
    expect(await screen.findByText("Source coverage could not load.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("shows an unknown issuer as not available with the server's reason", async () => {
    installApi({ "/api/runtime": runtime, [PATH]: fail(404, "GPN is not in the filing corpus.") });
    renderWindow(<CoverageSummary ticker="GPN" variant="classic" />);
    expect(await screen.findByText(/not available \(GPN is not in the filing corpus\.\)/)).toBeInTheDocument();
  });

  it("shows demo mode as not available with its message", async () => {
    installApi({ "/api/runtime": runtime, [PATH]: { schema_version: 1, ticker: "GPN", availability: "unavailable", is_synthetic: false, message: "No coverage is assessed in demo mode." } });
    renderWindow(<CoverageSummary ticker="GPN" variant="terminal" />);
    expect(await screen.findByText(/not available \(No coverage is assessed in demo mode\.\)/)).toBeInTheDocument();
  });

  it("refuses another issuer's row", async () => {
    installApi({ "/api/runtime": runtime, [PATH]: assessed("AAPL") });
    renderWindow(<CoverageSummary ticker="GPN" variant="classic" />);
    expect(await screen.findByText("The coverage response does not match GPN.")).toBeInTheDocument();
  });
});
