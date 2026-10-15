// The AI dock's pure rules: which issuer it asks about (follow or lock), how
// one issuer's thread is cut from the shared conversation, the suggested
// questions and placeholder for the focused window, and the coverage rows a
// grounded answer ends with.
import { describe, expect, it } from "vitest";

import type { AnswerResult } from "../src/api/answers";
import { fallbackPresentation } from "../src/features/chat/fallbacks";
import type { AssistantMessage, ChatMessage } from "../src/state/chat";
import { DEFAULT_GROUPS } from "../src/terminal/catalog";
import {
  PROMPT_LIMIT, coverageRows, dockContext, placeholderFor, promptsFor, scopeSummary, threadFor, threadIssuers, windowTarget,
} from "../src/terminal/dock/context";
import type { TermWindow } from "../src/terminal/layout";

const groups = { ...DEFAULT_GROUPS };
const win = (patch: Partial<TermWindow>): TermWindow => ({ uid: "w1", fn: "FA", x: 0, y: 0, w: 8, h: 6, z: 1, link: "amber", pin: null, max: false, st: {}, ...patch } as TermWindow);

function assistant(id: string, ticker: string, patch: Partial<AssistantMessage> = {}): AssistantMessage {
  return {
    id, role: "assistant", pending: false, label: "Done", node: "finish", step: 4, draft: 1, words: 0, result: null, background: null,
    rating: 0, webRating: 0, ratingError: null, showNegativeFeedback: false, question: `about ${ticker}`, ticker, charge: true, enrich: false, ...patch,
  };
}

const grounded = (patch: Partial<AnswerResult> = {}): AnswerResult => ({
  answer: "Revenue was $94.0B [F1].", route: "numeric", tier: 1,
  citations: [{ n: "F1", ticker: "AAPL", company: "Apple Inc.", form: "10-Q", accession: "0000320193-26-000041" }],
  suggestions: [], enrichment: null, tickers: ["AAPL"], latency_ms: 900, can_rate: true, verification_failed: false,
  evidence_unavailable: false, outside_corpus_transcript: false, error_code: null, source_state: "xbrl", omitted_sentences: 0,
  omitted_details: [], next_actions: [], report: null, query_id: 7, is_synthetic: false, ...patch,
});

describe("dock context", () => {
  it("follows the focused window's issuer and group", () => {
    expect(dockContext({ follow: true, locked: null }, win({}), groups)).toEqual({ issuer: "MSFT", dot: "amber", fn: "FA", uid: "w1", locked: false });
  });

  it("shows a pinned window's issuer with a hollow dot", () => {
    expect(dockContext({ follow: true, locked: null }, win({ pin: "TSLA" }), groups)).toMatchObject({ issuer: "TSLA", dot: "none" });
  });

  it("asks a global list about the issuer its rows load into", () => {
    expect(dockContext({ follow: true, locked: null }, win({ fn: "CAL", link: "green" }), groups)).toMatchObject({ issuer: "NVDA", dot: "green", fn: "CAL" });
    expect(windowTarget(win({ fn: "QM", link: "blue" }), groups)).toEqual({ uid: "w1", fn: "QM", issuer: "AMZN" });
  });

  it("stays on the locked issuer whatever window is focused", () => {
    expect(dockContext({ follow: false, locked: "NVDA" }, win({}), groups)).toMatchObject({ issuer: "NVDA", dot: "none", locked: true, fn: "FA" });
  });

  it("uses the red group's issuer when no window is focused", () => {
    expect(dockContext({ follow: true, locked: null }, null, groups)).toMatchObject({ issuer: "AAPL", fn: null });
  });
});

describe("threads per issuer", () => {
  const messages: ChatMessage[] = [
    { id: "u1", role: "user", text: "Apple revenue?" }, assistant("a1", "AAPL"),
    { id: "u2", role: "user", text: "Microsoft revenue?" }, assistant("a2", "MSFT"),
    { id: "u3", role: "user", text: "Apple margins?" }, assistant("a3", "AAPL"),
  ];

  it("keeps each question with its answer, for one issuer only", () => {
    expect(threadFor(messages, "aapl").map((turn) => [turn.question?.text, turn.answer.id])).toEqual([["Apple revenue?", "a1"], ["Apple margins?", "a3"]]);
  });

  it("lists every issuer with a thread in first-asked order", () => {
    expect(threadIssuers(messages)).toEqual(["AAPL", "MSFT"]);
  });
});

describe("suggested questions and placeholder", () => {
  it("leads with the focused window's questions, then the company's examples", () => {
    const prompts = promptsFor("FA", "AAPL", ["What was Apple's revenue?", "Explain the largest change in AAPL's latest quarter"]);
    expect(prompts[0]).toBe("Explain the largest change in AAPL's latest quarter");
    expect(prompts).toContain("What was Apple's revenue?");
    expect(new Set(prompts).size).toBe(prompts.length);
    expect(prompts.length).toBeLessThanOrEqual(PROMPT_LIMIT);
  });

  it("changes its questions with the window's function code", () => {
    expect(promptsFor("CF", "MSFT")[0]).toBe("What changed in MSFT's latest 10-Q?");
    expect(promptsFor(null, "MSFT")[0]).toBe("Summarize MSFT's latest quarter");
  });

  it("names the window after its AI button and the issuer otherwise", () => {
    const target = { uid: "w1", fn: "FA" as const, issuer: "AAPL" };
    expect(placeholderFor("AAPL", target, "w1")).toBe("Ask about FA · AAPL — e.g. “Explain the largest change in AAPL's latest quarter”");
    expect(placeholderFor("MSFT", target, "w2")).toBe("Ask about MSFT — Enter sends, Shift+Enter adds a line");
  });
});

describe("coverage rows", () => {
  it("reports answered, sources and the company scope for a clean grounded answer", () => {
    const result = grounded();
    const rows = coverageRows({ result, presentation: fallbackPresentation(result), ticker: "AAPL", pending: false, enrich: false })!;
    expect(rows.map((row) => row.label)).toEqual(["Answered", "Sources", "Scope", "Web"]);
    expect(rows[2].text).toBe("Company corpus · AAPL · all indexed filings");
    expect(rows[3].text).toBe("Background off · filings only");
  });

  it("lists withheld sentences with their reasons", () => {
    const result = grounded({ omitted_sentences: 1 });
    const presentation = { ...fallbackPresentation(result), withheld_summary: "1 sentence withheld", withheld_items: [{ sentence: "Margins doubled.", reason: "The figure is not in the cited passage." }] };
    const rows = coverageRows({ result, presentation, ticker: "AAPL", pending: false, enrich: false })!;
    expect(rows.find((row) => row.label === "Withheld")).toMatchObject({ text: "1 sentence withheld", items: [{ sentence: "Margins doubled.", reason: "The figure is not in the cited passage." }] });
  });

  it("says what was not found instead of claiming an answer", () => {
    const result = grounded({ evidence_unavailable: true, route: "narrative" });
    const presentation = { ...fallbackPresentation(result), trust_line: "The indexed filings do not contain the evidence for this" };
    const rows = coverageRows({ result, presentation, ticker: "AAPL", pending: false, enrich: false })!;
    expect(rows[0]).toMatchObject({ tone: "no", label: "Not found", text: "The indexed filings do not contain the evidence for this" });
  });

  it("states an exact filing scope and that web background is off for it", () => {
    const result = grounded({ filing_scope: { ticker: "AAPL", accessions: ["0000320193-26-000041"], coverage: "indexed_passages", message: "Answers are limited to indexed passages in these exact filings.", filings: [] } });
    const rows = coverageRows({ result, presentation: fallbackPresentation(result), ticker: "AAPL", pending: false, enrich: false })!;
    expect(rows.find((row) => row.label === "Scope")?.text).toBe("Exact filings · AAPL · 0000320193-26-000041. Answers are limited to indexed passages in these exact filings.");
    expect(rows.find((row) => row.label === "Web")?.text).toBe("Off for exact-filing questions");
  });

  it("names the web tier the question was sent with", () => {
    const result = grounded();
    const stamp = { at: 0, issuer: "AAPL", fn: null, accessions: [], enrich: true, webTiers: "press" as const };
    const rows = coverageRows({ result, presentation: fallbackPresentation(result), ticker: "AAPL", pending: true, enrich: true, stamp })!;
    expect(rows.find((row) => row.label === "Web")?.text).toBe("Background searching · Official and press · never filing evidence");
  });

  it("has no coverage block for refusals and service failures", () => {
    for (const route of ["refusal", "out_of_scope", "quota_exceeded", "service_error"]) {
      const result = grounded({ route });
      expect(coverageRows({ result, presentation: fallbackPresentation(result), ticker: "AAPL", pending: false, enrich: false })).toBeNull();
    }
  });

  it("summarizes the scope chip", () => {
    expect([scopeSummary([]), scopeSummary(["a"]), scopeSummary(["a", "b"])]).toEqual(["Company corpus", "1 exact filing", "2 exact filings"]);
  });
});
