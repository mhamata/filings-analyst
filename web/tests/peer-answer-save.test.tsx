import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { AnswerResult } from "../src/api/answers";
import type { AssistantMessage } from "../src/state/chat";
import { answerText, normalizeSavedAnswer, savedAnswerEvidence, snapshotAnswer } from "../src/features/research/answerSnapshot";
import { createResearchStore } from "../src/features/research/store";
import { validSavedReport } from "../src/features/research/reportSnapshot";
import { SavedReport } from "../src/features/research/SavedReport";
import retained from "./fixtures/peer-answer-retained.json";
import { PeerTable } from "../src/features/report/PeerTable";
import { peerValueText } from "../src/lib/report";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { EvidencePane } from "../src/features/evidence/EvidencePane";
import { useChatStore } from "../src/state/chat";
import { useEvidenceStore } from "../src/state/evidence";

// This projection keeps the actual grouped ticker, absent headline title,
// all six report rows, all 37 citations and their source-owned fiscal labels.
function message(ticker = "GOLD"): AssistantMessage {
  return { id: "retained-peer-answer", role: "assistant", pending: false, label: "Done", node: "final", step: 4, draft: 0, words: 0,
    result: structuredClone(retained.result) as unknown as AnswerResult, background: null, rating: 0, webRating: 0,
    ratingError: null, showNegativeFeedback: false, question: "Compare Ford and Gold.com’s source-supported earnings bases.", ticker, charge: false, enrich: false };
}
const memory = (): Storage => {
  const data = new Map<string, string>();
  return { get length() { return data.size; }, key: (i) => [...data.keys()][i] ?? null,
    getItem: (key) => data.get(key) ?? null, setItem: (key, value) => { data.set(key, value); },
    removeItem: (key) => { data.delete(key); }, clear: () => { data.clear(); } };
};
afterEach(cleanup);

describe("saving the actual grouped peer-report shape", () => {
  it.each(["F", "GOLD"])("preserves the complete grouped report under selected company %s", (ticker) => {
    const item = message(ticker), saved = snapshotAnswer(item)!;
    expect(saved).not.toBeNull();
    expect([saved.ticker, saved.requestTicker, saved.tickers, saved.limitations]).toEqual([ticker, ticker, ["F", "GOLD"], []]);
    expect(saved.report).toEqual(item.result!.report);
    expect(saved.reportPresentation?.headline_title).toBeNull();
    expect(saved.references.filter((entry) => entry.note).map((entry) => ({ id: entry.citation.n, ticker: entry.citation.ticker, note: entry.note }))).toEqual([]);
    expect(saved.references).toHaveLength(37);
  });
  it("preserves the request context while using the first declared member when the open company is outside the group", () => {
    const saved = snapshotAnswer(message("AAPL"))!;
    expect([saved.ticker, saved.requestTicker, saved.report?.ticker]).toEqual(["F", "AAPL", "F, GOLD"]);
  });
  it("reloads all actual peer rows and source graphs without inserting a grouped issuer into individual citations", () => {
    const item = message(), saved = snapshotAnswer(item)!, storage = memory(), store = createResearchStore(() => storage);
    store.getState().addAnswer(saved);
    const restored = createResearchStore(() => storage).getState().answers[0];
    expect(restored).toEqual(saved);
    expect(restored.references.every((entry) => ["F", "GOLD"].includes(entry.citation.ticker!))).toBe(true);
    for (const original of item.result!.citations) {
      const source = restored.references.find((entry) => entry.citation.n === original.n)!;
      expect([source.note, source.citation.value, source.citation.unit, source.citation.ticker, source.citation.cik, source.citation.accession])
        .toEqual([undefined, original.value, original.unit, original.ticker, original.cik, original.accession]);
      expect(source.citation.evidence_span).toMatchObject(original.evidence_span!);
    }
  });
  it("opens both actual cash-ratio graphs and exports their retained comparison qualification after reload", () => {
    const saved = snapshotAnswer(message())!;
    const values = saved.report!.peer_table!.find((row) => row.metric === "cash_conversion")!.values;
    for (const value of values) {
      const bundle = savedAnswerEvidence(saved, value.evidence_id);
      expect(bundle).not.toBeNull();
      expect(bundle!.citations.every((citation) => citation.ticker === value.ticker)).toBe(true);
    }
    const text = answerText(saved);
    expect(text).toContain("F, GOLD");
    expect(text).toContain("Not comparable: original observations are retained separately.");
    expect(text).toContain("net income attributable to parent");
    expect(text).toContain("consolidated net income including noncontrolling interests");
    expect(text).toContain("0.003950442953922706");
    expect(text).toContain("0.00395044× (0.003950442953922706 ratio)");
  });
  it("renders the actual saved table with its original fiscal labels and no headline title", () => {
    const saved = snapshotAnswer(message())!;
    render(<SavedReport answer={saved} />);
    expect(screen.getAllByText("Q1 2026").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Q3 2026").length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Not comparable: original observations/).length).toBeGreaterThan(0);
    expect(screen.getByText("multiple · 0.00395044×")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Show exact values" }));
    expect(screen.getByText("multiple · 0.00395044× (0.003950442953922706 ratio)")).toBeInTheDocument();
  });
  it.each(["live", "saved compact", "saved exact"])("keeps the actual small negative free-cash-flow margin visible in the %s peer table", (view) => {
    const item = message(), before = JSON.stringify(item.result), report = item.result!.report!;
    const row = report.peer_table!.find((entry) => entry.metric === "fcf_margin")!, value = row.values.find((entry) => entry.ticker === "GOLD")!;
    expect(value.value).toBe(-0.00028993126957531205);
    if (view === "live") render(<PeerTable rows={[row]} companies={report.companies!} title="Retained peer observations" answerId={item.id} canOpen={() => false} />);
    else {
      render(<SavedReport answer={snapshotAnswer(item)!} />);
      if (view === "saved exact") fireEvent.click(screen.getByRole("checkbox", { name: "Show exact values" }));
    }
    const expected = `${view === "live" ? "" : "percent · "}-0.0289931%${view === "saved exact" ? ` (${value.value} ratio)` : ""}`;
    expect(screen.getByText(expected)).toBeInTheDocument();
    expect(JSON.stringify(item.result)).toBe(before);
    expect(answerText(snapshotAnswer(item)!)).toContain(`-0.0289931% (${value.value} ratio)`);
  });
  it.each([[0.00001, "0.001%"], [-0.00001, "-0.001%"], [1e-12, "1e-10%"], [0, "0.0%"], [.465, "46.5%"]])("preserves a nonzero peer percentage without changing ordinary formatting for %s", (value, expected) => {
    const row = message().result!.report!.peer_table![0].values[0];
    expect(peerValueText({ ...row, value: Number(value), unit: "ratio", display: "percent" })).toBe(expected);
  });
  it("opens the actual negative free-cash-flow margin source without displaying negative zero or changing its native graph", () => {
    const saved = snapshotAnswer(message())!, before = JSON.stringify(saved), id = "D846";
    useChatStore.getState().reset(); useEvidenceStore.setState({ bundle: null });
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><SavedReport answer={saved} /><EvidencePane /></QueryClientProvider>);
    fireEvent.click(screen.getByRole("button", { name: `Open saved source [${id}]` }));
    const pane = screen.getByTestId("evidence");
    expect(pane).toHaveTextContent("= -0.0289931%");
    expect(pane).not.toHaveTextContent("= -0.0%");
    expect(useEvidenceStore.getState().bundle!.citations.find((source) => source.n === id)?.value).toBe(-0.00028993126957531205);
    expect(JSON.stringify(saved)).toBe(before);
    expect(useChatStore.getState().questionsAsked).toBe(0);
  });
  it.each(["foreign member", "duplicate member", "wrong group label", "foreign row", "duplicate row", "missing declarations", "extra answer company"])("rejects %s without relaxing the original foreign-report boundary", (defect) => {
    const item = message(), report = item.result!.report!;
    if (defect === "foreign member") { report.companies![1].ticker = "MSFT"; report.ticker = "F, MSFT"; }
    if (defect === "duplicate member") { report.companies![1].ticker = "F"; report.ticker = "F, F"; }
    if (defect === "wrong group label") report.ticker = "GOLD, F";
    if (defect === "foreign row") report.peer_table![0].values[0].ticker = "MSFT";
    if (defect === "duplicate row") report.peer_table![0].values.push(structuredClone(report.peer_table![0].values[0]));
    if (defect === "missing declarations") delete report.companies;
    if (defect === "extra answer company") item.result!.tickers.push("AAPL");
    const saved = snapshotAnswer(item)!;
    expect(saved.report).toBeNull();
    expect(saved.limitations).toContain("Report omitted: its company identity disagrees with the answer's identified companies.");
    if (defect !== "extra answer company") expect(validSavedReport(report)).toBe(false);
  });
  it("rejects a stored peer answer relabelled under an unrelated company", () => {
    const saved = snapshotAnswer(message())!;
    saved.ticker = "AAPL";
    expect(normalizeSavedAnswer(saved)).toBeNull();
  });
});
