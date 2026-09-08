// The evidence pane opens the citation a chip selected: the passage with
// the cited sentence marked, the cell with its fact line, the formula with
// its inputs, the binding strip and the facts navigator.
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import answerRendering from "../../tests/fixtures/answer_rendering.json";
import type { AnswerResult, Presentation, Report } from "../src/api/answers";
import { fallbackPresentation } from "../src/features/chat/fallbacks";
import { EvidenceBadge, EvidencePane } from "../src/features/evidence/EvidencePane";
import { EMPTY_COPY, copyIdentity, evidenceKind, factLine, highlight, passageBinding } from "../src/features/evidence/copy";
import { useChatStore, type AssistantMessage } from "../src/state/chat";
import { openStandaloneEvidence } from "../src/features/evidence/open";
import { useDocumentStore } from "../src/features/documents/state";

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

function message(id: string, result: AnswerResult): AssistantMessage {
  return {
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
    question: "q",
    ticker: "HOOD",
    charge: true,
    enrich: false,
  };
}

function seed(...answers: [string, AnswerResult][]): void {
  useChatStore.setState({ messages: answers.map(([id, result]) => message(id, result)), evidence: null });
}

const passages = (): AnswerResult => {
  const { result, presentation } = fixtureCase("same filing pair");
  return { ...result, presentation };
};

const demoReport = (): AnswerResult => {
  const { result, presentation } = fixtureCase("demo analysis report");
  return { ...result, presentation };
};

/** A numeric answer citing one XBRL cell, sent without its presentation. */
function factAnswer(): AnswerResult {
  const base: AnswerResult = {
    answer: "Revenue was $94.0 billion in the quarter ended 2026-06-27. [F1]",
    route: "numeric",
    tier: 1,
    citations: [
      {
        n: "F1",
        header: "Apple Inc. | 10-Q | Revenues",
        snippet: "Revenue = 94,000,000,000 USD (period ended 2026-06-27; accession 0000320193-25-000073)",
        url: "https://www.sec.gov/Archives/edgar/data/320193/000032019325000073/aapl-20250628.htm",
        cik: 320193,
        ticker: "AAPL",
        company: "Apple Inc.",
        metric: "revenue",
        period: "Q3 2026",
        period_end: "2026-06-27",
        filed_date: "2026-08-01",
        form: "10-Q",
        accession: "0000320193-25-000073",
        section: "Income statement",
        value: 94.0e9,
        unit: "USD",
        tier: 1,
        period_label: "Q3 2026",
        evidence_span: { kind: "structured_fact", concept: "Revenues", value: 94.0e9, unit: "USD", period_end: "2026-06-27" },
      },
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
    report: null,
    query_id: 5,
    is_synthetic: false,
  };
  return base;
}

/** A computed figure with its inputs, so the input chips can be exercised. */
function derivedAnswer(): AnswerResult {
  const fact = factAnswer();
  const derived = {
    n: "D1",
    header: "Apple Inc. | derived | gross margin",
    snippet: "gross margin for Q3 2026 = 50.1%; gross_profit / revenue; computed from F2, F1",
    url: fact.citations[0].url,
    ticker: "AAPL",
    company: "Apple Inc.",
    metric: "gross_margin",
    period: "Q3 2026",
    period_end: "2026-06-27",
    filed_date: "2026-08-01",
    form: "derived",
    accession: "0000320193-25-000073",
    value: 0.501,
    unit: "ratio",
    period_label: "Q3 2026",
    derived: true,
    formula: "gross_profit / revenue",
    inputs: ["F2", "F1"],
    evidence_span: { kind: "derived_fact", formula: "gross_profit / revenue", inputs: ["F2", "F1"], value: 0.501, unit: "ratio" },
  };
  const gross = { ...fact.citations[0], n: "F2", metric: "gross_profit", value: 47.1e9, snippet: "Gross profit = 47,100,000,000 USD" };
  const base = { ...fact, answer: "Gross margin was 50.1% [D1].", route: "analysis", citations: [fact.citations[0], gross, derived] };
  return { ...base, presentation: fallbackPresentation(base) };
}

beforeEach(() => {
  useChatStore.getState().reset();
});

describe("evidence copy", () => {
  it("decides the kind from the evidence span before the marker", () => {
    expect(evidenceKind({ n: "F1", evidence_span: { kind: "filing_text", text: "x" } })).toBe("passage");
    expect(evidenceKind({ n: "F1", evidence_span: { kind: "structured_fact" } })).toBe("fact");
    expect(evidenceKind({ n: "D2" })).toBe("derived");
    expect(evidenceKind({ n: 3 })).toBe("passage");
  });

  it("writes the fact line and the passage binding the way the source cards do", () => {
    expect(factLine(factAnswer().citations[0])).toBe("Revenue for the period ended 2026-06-27: $94.0 billion");
    expect(factLine({ n: "F2", metric: "net_income", value: -1.2e9, unit: "USD", period_end: "2025-12-31", evidence_span: { kind: "structured_fact" } })).toBe("Net income for the period ended 2025-12-31: -$1.2 billion");
    expect(passageBinding(passages().citations[0])).toBe(
      "Sentence in 1A: Risk Factors of the 10-Q for 2026-06-30; every figure and name in the answer sentence appears in this passage. Accession 0001783879-26-000041.",
    );
    expect(highlight("Before. Overnight trades are routed through one provider. After.", "Overnight trades are routed through one provider.")).toEqual({
      before: "Before. ",
      match: "Overnight trades are routed through one provider.",
      after: " After.",
    });
    expect(highlight("Nothing here.", "missing")).toBeNull();
  });

  it("keeps the full trailing-year dates when a shorter fiscal label is also supplied", () => {
    const presentation = fallbackPresentation({ route: "narrative", tickers: ["AAPL"], next_actions: [], tier: 1, is_synthetic: false, citations: [{
      n: "D1", ticker: "AAPL", company: "Apple", form: "derived", period_label: "Q3 2026", period_end: "2026-06-27",
      evidence_span: { kind: "derived_fact", start_date: "2025-06-29", period_end: "2026-06-27" },
    }] });
    expect(presentation.citations[0].meta).toBe("derived · period 2025-06-29 to 2026-06-27");
  });

  it("spells the filing out for a compact card on the clipboard, with its section and accession", () => {
    const cards = passages().presentation?.citations ?? [];
    expect(copyIdentity(cards[0])).toBe("Robinhood Markets, Inc. (HOOD) · 10-Q · 10-Q · period ended 2026-06-30 · 1A: Risk Factors · Filed 2026-08-05 · Accession 0001783879-26-000041");
    expect(copyIdentity(cards[1])).toBe("Robinhood Markets, Inc. (HOOD) · 10-Q · period ended 2026-06-30 · Section 7: MD&A · Accession 0001783879-26-000041");
  });
});

describe("evidence pane", () => {
  it("opens financial sources without creating an answer or charging a question", () => {
    const citations = factAnswer().citations;
    openStandaloneEvidence({ id: "financials:AAPL", title: "AAPL financial statements", ticker: "AAPL", is_synthetic: false, citations }, "F1");
    render(<EvidencePane />);
    expect(screen.getByText("AAPL financial statements · Filing sources")).toBeInTheDocument();
    expect(useChatStore.getState().messages).toEqual([]);
    expect(useChatStore.getState().questionsAsked).toBe(0);
    fireEvent.click(screen.getByRole("button", { name: "Read document" }));
    expect(useDocumentStore.getState().target?.accession).toBe(citations[0].accession);
  });

  it("keeps bracket navigation in the selected older answer", () => {
    const older = passages();
    seed(["older", older], ["newer", factAnswer()]);
    useChatStore.getState().openEvidence("older", String(older.citations[0].n));
    useChatStore.getState().stepEvidence(1);
    expect(useChatStore.getState().evidence).toEqual({ answerId: "older", n: String(older.citations[1].n) });
  });

  it("follows the input citation within a standalone formula bundle", () => {
    const fact = factAnswer().citations[0];
    openStandaloneEvidence({ id: "financials:AAPL", title: "AAPL financial statements", ticker: "AAPL", is_synthetic: true, citations: [fact, { ...fact, n: "F2" }] }, "F1");
    useChatStore.getState().stepEvidence(1);
    expect(useChatStore.getState().evidence).toEqual({ answerId: "financials:AAPL", n: "F2" });
  });
  it("rests on the empty copy until a chip opens a citation", () => {
    seed(["a1", passages()]);
    render(<><EvidenceBadge /><EvidencePane /></>);
    expect(EMPTY_COPY).toBe("Click a [1], [F1] or [D1] chip or a source card to open the cited passage or cell here.");
    expect(screen.getByText(EMPTY_COPY)).toBeInTheDocument();
    expect(screen.queryByTestId("evidence-badge")).not.toBeInTheDocument();
  });

  it("opens [1] with the passage, the marked sentence, the binding and the link", () => {
    seed(["a1", passages()]);
    render(<><EvidenceBadge /><EvidencePane /></>);
    act(() => useChatStore.getState().openEvidence("a1", "1"));
    const pane = screen.getByTestId("evidence");
    expect(within(pane).getByText("[1]")).toHaveClass("n");
    expect(within(pane).getByText("Robinhood Markets, Inc. (HOOD) · 10-Q")).toHaveClass("doc");
    expect(within(pane).getByText("10-Q")).toHaveClass("fpill", "form-10q");
    expect(within(pane).getByText("0001783879-26-000041", { selector: ".acc" })).toBeInTheDocument();
    expect(within(pane).getByText("10-Q · period ended 2026-06-30 · 1A: Risk Factors")).toHaveClass("doctitle");
    const mark = pane.querySelector(".excerpt mark.hl") as HTMLElement;
    expect(mark).toHaveTextContent("Overnight trades are routed through one provider.");
    expect(pane.querySelector(".binding")).toHaveTextContent(
      "Binding · [1]Sentence in 1A: Risk Factors of the 10-Q for 2026-06-30; every figure and name in the answer sentence appears in this passage. Accession 0001783879-26-000041.",
    );
    const link = within(pane).getByRole("link", { name: "Open cited passage in a new tab" });
    expect(link).toHaveAttribute("href", passages().citations[0].url);
    expect(screen.getByTestId("evidence-badge")).toHaveTextContent("1");
  });

  it("opens [F1] with the fact line, the cell and the cell binding", () => {
    seed(["n1", factAnswer()]);
    render(<EvidencePane />);
    act(() => useChatStore.getState().openEvidence("n1", "F1"));
    const pane = screen.getByTestId("evidence");
    expect(within(pane).getByText("Revenue for the period ended 2026-06-27: $94.0 billion")).toHaveClass("fact");
    const cell = pane.querySelector(".excerpt tr.hl") as HTMLElement;
    expect(within(cell).getByText("$94.0B")).toHaveClass("num");
    expect(pane.querySelector(".binding")).toHaveTextContent(
      "Binding · [F1]Cell revenue · USD · period ended 2026-06-27 · 10-Q filed 2026-08-01 · accession 0000320193-25-000073",
    );
    expect(within(pane).getByRole("link", { name: "Open filing in a new tab" })).toBeInTheDocument();
  });

  it("opens [D1] with the formula and input chips that open their cells", () => {
    seed(["d1", derivedAnswer()]);
    render(<EvidencePane />);
    act(() => useChatStore.getState().openEvidence("d1", "D1"));
    const pane = screen.getByTestId("evidence");
    expect(within(pane).getByText("gross_profit / revenue = 50.1%")).toBeInTheDocument();
    const binding = pane.querySelector(".binding") as HTMLElement;
    expect(binding).toHaveTextContent("gross_profit / revenue = 50.1% · inputs [F2] [F1]");
    fireEvent.click(within(binding).getByRole("button", { name: "Go to source F1" }));
    expect(useChatStore.getState().evidence).toEqual({ answerId: "d1", n: "F1" });
    expect(within(pane).getByText("Revenue for the period ended 2026-06-27: $94.0 billion")).toBeInTheDocument();
  });

  it("steps through the latest answer's citations with stepEvidence and the bracket keys", () => {
    seed(["a1", passages()]);
    render(<EvidencePane />);
    act(() => useChatStore.getState().openEvidence("a1", "1"));
    act(() => useChatStore.getState().stepEvidence(1));
    const pane = screen.getByTestId("evidence");
    // The compact card reads "Same filing as [1]" beside its sibling; alone in the pane the filing is spelled out.
    expect(within(pane).getByText("Robinhood Markets, Inc. (HOOD) · 10-Q")).toHaveClass("doc");
    expect(within(pane).getByText("period ended 2026-06-30 · Section 7: MD&A")).toHaveClass("doctitle");
    expect(within(pane).getByText("0001783879-26-000041", { selector: ".acc" })).toBeInTheDocument();
    expect(pane.querySelector(".excerpt mark.hl")).toHaveTextContent("Transaction-based revenues increased in the quarter.");
    expect(pane.querySelector(".binding")).toHaveTextContent("Sentence in 7: MD&A of the 10-Q for 2026-06-30");
    fireEvent.keyDown(pane, { key: "]" });
    expect(useChatStore.getState().evidence).toEqual({ answerId: "a1", n: "1" });
    fireEvent.keyDown(pane, { key: "[" });
    expect(useChatStore.getState().evidence).toEqual({ answerId: "a1", n: "2" });
  });

  it("uses the facts table as the navigator when the answer carries a report", () => {
    const result = demoReport();
    seed(["demo", result]);
    render(<EvidencePane />);
    act(() => useChatStore.getState().openEvidence("demo", "F1"));
    const facts = screen.getByTestId("facts");
    expect(facts).toHaveAttribute("open");
    expect(within(facts).getByText(`Facts used · ${result.report!.sources!.length} statement cells`)).toBeInTheDocument();
    const rows = within(facts).getAllByRole("row").slice(1);
    expect(rows.map((row) => row.firstElementChild?.textContent)).toEqual(result.report!.sources!.map((source) => source.evidence_id));
    expect(rows[0]).toHaveClass("hl");
    expect(rows[0]).toHaveAttribute("aria-current", "true");
    // The navigator carries no anchors: those belong to the answer card's table.
    expect(document.getElementById("src-demo-f1")).toBeNull();
    // The row is the mouse target; the button in its id cell is the keyboard one.
    fireEvent.click(rows[1]);
    expect(useChatStore.getState().evidence).toEqual({ answerId: "demo", n: "F2" });
    expect(within(screen.getByTestId("facts")).getAllByRole("row")[2]).toHaveClass("hl");
    fireEvent.click(within(rows[2]).getByRole("button", { name: "Open F3 in the evidence pane" }));
    expect(useChatStore.getState().evidence).toEqual({ answerId: "demo", n: "F3" });
    expect(within(screen.getByTestId("facts")).getAllByRole("row")[3]).toHaveAttribute("aria-current", "true");
  });

  it("is a region that takes focus once when a chip opens a citation, not when the tab is opened by hand", () => {
    seed(["a1", passages()]);
    const view = render(<EvidencePane />);
    expect(screen.getByRole("region", { name: "Evidence" })).toBe(screen.getByTestId("evidence"));
    expect(document.activeElement).toBe(document.body);
    act(() => useChatStore.getState().openEvidence("a1", "1"));
    expect(document.activeElement).toBe(screen.getByTestId("evidence"));
    expect(useChatStore.getState().evidenceFocusPending).toBe(false);
    // Mounted again with the same selection (the Evidence tab clicked by hand), the pane leaves focus alone.
    view.unmount();
    render(<EvidencePane />);
    expect(screen.getByTestId("evidence")).toHaveTextContent("Overnight trades are routed through one provider.");
    expect(document.activeElement).toBe(document.body);
  });

  it("copies the excerpt with its citation, or says why it cannot", async () => {
    seed(["a1", passages()]);
    render(<EvidencePane />);
    act(() => useChatStore.getState().openEvidence("a1", "1"));
    const writeText = vi.fn(async (_text: string) => {});
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    fireEvent.click(screen.getByRole("button", { name: "Copy with citation" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Copied with citation.");
    expect(writeText).toHaveBeenCalledTimes(1);
    const copied = writeText.mock.calls[0][0];
    expect(copied).toContain("“Overnight trades are routed through one provider.” [1] Robinhood Markets, Inc. (HOOD) · 10-Q");
    expect(copied).toContain("Filed 2026-08-05 · Accession 0001783879-26-000041");
    // The compact card copies the filing it stands for, never "Same filing as [1]".
    act(() => useChatStore.getState().openEvidence("a1", "2"));
    fireEvent.click(screen.getByRole("button", { name: "Copy with citation" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledTimes(2));
    expect(writeText.mock.calls[1][0]).toContain(
      "“Transaction-based revenues increased in the quarter.” [2] Robinhood Markets, Inc. (HOOD) · 10-Q · period ended 2026-06-30 · Section 7: MD&A · Accession 0001783879-26-000041",
    );
    Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true });
    fireEvent.click(screen.getByRole("button", { name: "Copy with citation" }));
    expect(await screen.findByText("Copying is not available in this browser. Select the excerpt to copy it.")).toBeInTheDocument();
  });

  it("finds the card of a cell the sources list hides behind the facts table", () => {
    const report: Report = {
      company: "Apple Inc.",
      ticker: "AAPL",
      statements: ["income"],
      horizon: { quarters: 8, years: 0 },
      periods: ["Q3 2026"],
      latest_label: "Q3 2026",
      headline: [],
      series: {},
      frame: { key: "income_statement", title: "Income statement", question: "q" },
      sources: [{ evidence_id: "F1", label: "Revenue", period_label: "Q3 2026", value: 94.0e9, unit: "USD", form: "10-Q", filed: "2026-08-01", accession: "0000320193-25-000073", url: null }],
    };
    const base = { ...factAnswer(), route: "analysis", report };
    const presentation = { ...fallbackPresentation(base), sources_hide_facts: true, citations: [] };
    seed(["r1", { ...base, presentation }]);
    render(<EvidencePane />);
    act(() => useChatStore.getState().openEvidence("r1", "F1"));
    expect(screen.getByText("Apple Inc. (AAPL) · 10-Q")).toHaveClass("doc");
    expect(screen.getByText("Revenue for the period ended 2026-06-27: $94.0 billion")).toBeInTheDocument();
  });
});
