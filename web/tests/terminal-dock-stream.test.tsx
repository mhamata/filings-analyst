// The AI dock on the real answer stream (A7-A9, D11, D12), with askStream
// replaced by a channel the test feeds frame by frame: status and progress
// show a label, a word count and a caret; the verified answer renders at
// `answer`; the web background at `background`; rating at `done`. Coverage,
// refusal routes, the error and 409 paths, follow and lock, and citation
// clicks are each pinned here.
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/api/answers", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/api/answers")>();
  return { ...actual, askStream: vi.fn() };
});
vi.mock("../src/terminal/windows/openSource", () => ({
  openCitationInTerminal: vi.fn(() => ({ ok: true, uid: "w9", link: "red", pinned: null, reason: null })),
}));
const runtime = { mode: "live", is_synthetic: false, live_ready: true, detail: "Live", label: "Live", require_user_key: false, question_limit: 40, web_enrich_default: false, filing_scope_supported: true };
vi.mock("../src/api/queries", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/api/queries")>();
  const filings = { filings: [{ form: "10-Q", filed: "2026-08-01", accession: "0000320193-26-000041" }, { form: "10-K", filed: "2025-10-31", accession: "0000320193-25-000079" }, { form: "8-K", filed: "2025-07-31", accession: "0000320193-25-000071" }], source: "edgar", availability: "healthy", is_synthetic: false, message: "" };
  return {
    ...actual,
    useRuntime: () => ({ data: runtime, isError: false, isLoading: false, dataUpdatedAt: 1 }),
    useCompany: (ticker: string) => ({ data: { ticker, name: `${ticker} Inc.`, indexed: true, coverage: { filings: 12, oldest: "2022-01-01", newest: "2026-08-01", years: 4 }, examples: [] }, isError: false, isLoading: false }),
    useFilings: () => ({ data: filings, isError: false, isLoading: false }),
    useIngested: () => ({ data: ["AAPL", "MSFT", "NVDA", "AMZN"], isError: false, isLoading: false }),
  };
});

import answerRendering from "../../tests/fixtures/answer_rendering.json";
import { askStream, type AnswerResult, type AnswerStreamEvent, type Presentation } from "../src/api/answers";
import { fallbackPresentation } from "../src/features/chat/fallbacks";
import { useChatStore } from "../src/state/chat";
import { useSettingsStore } from "../src/state/settings";
import { AiDock } from "../src/terminal/dock/AiDock";
import { useDockStore } from "../src/terminal/dock/dockStore";
import { defaultPrefs } from "../src/terminal/layout";
import { focusedWindow, useTerminalStore } from "../src/terminal/store";
import { openCitationInTerminal } from "../src/terminal/windows/openSource";

const streamMock = vi.mocked(askStream);
const openMock = vi.mocked(openCitationInTerminal);

/** A stream the test feeds; the dock's for-await waits between frames. */
function channel() {
  const queue: AnswerStreamEvent[] = [];
  let wake: (() => void) | null = null;
  let closed = false;
  const poke = () => { const next = wake; wake = null; next?.(); };
  return {
    push: (...events: AnswerStreamEvent[]) => { queue.push(...events); poke(); },
    close: () => { closed = true; poke(); },
    async *stream(): AsyncGenerator<AnswerStreamEvent> {
      for (;;) {
        if (queue.length) { yield queue.shift()!; continue; }
        if (closed) return;
        await new Promise<void>((resolve) => { wake = resolve; });
      }
    },
  };
}

const flush = () => act(async () => { for (let k = 0; k < 6; k += 1) await Promise.resolve(); });

const base = (patch: Partial<AnswerResult> = {}): AnswerResult => {
  const result: AnswerResult = {
    answer: "Revenue rose on iPhone demand [1]. Revenue was $94.0B [F1]. Gross margin was 46.3% [D1].",
    route: "numeric", tier: 1,
    citations: [
      { n: 1, ticker: "AAPL", company: "Apple Inc.", form: "10-Q", accession: "0000320193-26-000041", section: "Item 2", snippet: "iPhone net sales increased", evidence_span: { kind: "filing_text", text: "iPhone net sales increased due to higher demand." } },
      { n: "F1", ticker: "AAPL", company: "Apple Inc.", form: "10-Q", accession: "0000320193-26-000041", metric: "Revenue", value: 94.0e9, unit: "USD", period_end: "2026-06-27", evidence_span: { kind: "structured_fact", concept: "us-gaap:Revenues" } },
      { n: "D1", ticker: "AAPL", company: "Apple Inc.", form: "10-Q", accession: "0000320193-26-000041", evidence_span: { kind: "derived_fact", formula: "GrossProfit / Revenues", value: 0.463, unit: "ratio", inputs: ["F1"] } },
    ],
    suggestions: ["How has revenue trended?"], enrichment: null, tickers: ["AAPL"], latency_ms: 900, can_rate: true,
    verification_failed: false, evidence_unavailable: false, outside_corpus_transcript: false, error_code: null, source_state: "xbrl",
    omitted_sentences: 0, omitted_details: [], next_actions: [], report: null, query_id: null, is_synthetic: false, ...patch,
  };
  return { ...result, presentation: fallbackPresentation(result) };
};

function renderDock(narrow = false) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><AiDock narrow={narrow} /></QueryClientProvider>);
}
const composer = () => screen.getByRole("textbox", { name: "Ask a question" }) as HTMLTextAreaElement;
function ask(text: string) {
  fireEvent.change(composer(), { target: { value: text } });
  fireEvent.keyDown(composer(), { key: "Enter" });
}
const coverage = () => screen.getByRole("group", { name: "Coverage" });
const answerCard = () => screen.getByRole("article", { name: /^Answer · / });

beforeEach(() => {
  localStorage.clear();
  useChatStore.getState().reset();
  useDockStore.getState().reset();
  useTerminalStore.setState({ ...defaultPrefs(), undo: [], history: [], toasts: [], helpOpen: false, flash: null });
  useSettingsStore.setState({ apiKey: null, webEnabled: null, webDefault: false, webTiers: "all" });
  streamMock.mockReset();
  openMock.mockClear();
});
afterEach(() => cleanup());

describe("stream frames in the dock (D11)", () => {
  it("shows the status label, word count and caret, then the answer, then rating at done", async () => {
    const live = channel();
    streamMock.mockImplementation(() => live.stream());
    renderDock();
    ask("What was Apple's revenue?");
    await flush();
    expect(composer()).toHaveValue("");
    expect(screen.getByText("What was Apple's revenue?")).toBeInTheDocument();

    live.push({ event: "status", data: { label: "Reading the filings", node: "start", draft: 0 } });
    await flush();
    const stage = screen.getByTestId("dock-caret").parentElement!;
    expect(stage).toHaveAttribute("role", "status");
    expect(stage).toHaveTextContent("Reading the filings");
    expect(screen.queryByTestId("dock-words")).toBeNull();

    live.push({ event: "status", data: { label: "Drafting with citations", node: "generate", draft: 1 } }, { event: "progress", data: { words: 25 } });
    await flush();
    expect(screen.getByTestId("dock-words")).toHaveTextContent("25 words drafted");
    expect(screen.getByTestId("dock-caret")).toBeInTheDocument();
    expect(screen.queryByRole("article", { name: /^Answer · / })).toBeNull();

    live.push({ event: "answer", data: base() });
    await flush();
    expect(screen.queryByTestId("dock-caret")).toBeNull();
    expect(answerCard()).toHaveTextContent("Revenue rose on iPhone demand");
    expect(screen.queryByRole("button", { name: "Helpful" })).toBeNull();

    live.push({ event: "done", data: base({ query_id: 7 }) });
    live.close();
    await flush();
    expect(screen.getByRole("button", { name: "Helpful" })).toBeEnabled();
    expect(screen.getByRole("group", { name: "Follow-up questions" })).toHaveTextContent("How has revenue trended?");
  });

  it("shows the web background card while it streams, under the verified answer", async () => {
    useSettingsStore.setState({ webEnabled: true });
    const live = channel();
    streamMock.mockImplementation(() => live.stream());
    renderDock();
    ask("What was Apple's revenue?");
    await flush();
    expect(streamMock.mock.calls[0][0]).toMatchObject({ enrich: true, web_tiers: "all" });
    live.push({ event: "answer", data: base() });
    await flush();
    expect(screen.getByText("Answer ready · searching the web for background")).toBeInTheDocument();
    live.push({ event: "background", data: { enrichment: { text: "- Apple reported record services revenue. [W1]", sources: [{ n: 1, url: "https://example.com/a", domain: "example.com", tier: "press" }], streaming: true } } });
    await flush();
    const card = screen.getByRole("region", { name: /Background from the web/ });
    expect(card).toHaveTextContent("Apple reported record services revenue.");
    expect(coverage()).toHaveTextContent("Background searching · Everything, including forums · never filing evidence");
    live.close();
    await flush();
  });
});

describe("coverage block (A8)", () => {
  it("lists answered, withheld, sources with the tier chip and the exact source scope", async () => {
    const scoped = base({ tier: 2, omitted_sentences: 1, filing_scope: { ticker: "AAPL", accessions: ["0000320193-26-000041"], coverage: "indexed_passages", message: "Answers are limited to indexed passages in these exact filings.", filings: [] } });
    const presentation: Presentation = { ...scoped.presentation!, withheld_summary: "1 sentence withheld", withheld_items: [{ sentence: "Margins doubled.", reason: "The figure is not in the cited passage." }], tier_chip: "press release · pre-XBRL" };
    streamMock.mockImplementation(async function* () { yield { event: "done", data: { ...scoped, presentation } }; });
    renderDock();
    fireEvent.click(screen.getByRole("button", { name: /^Sources/ }));
    fireEvent.click(screen.getByRole("checkbox", { name: /0000320193-26-000041/ }));
    ask("Brief this filing");
    await flush();
    expect(streamMock.mock.calls[0][0]).toMatchObject({ context_ticker: "AAPL", filing_scope: { ticker: "AAPL", accessions: ["0000320193-26-000041"] }, enrich: false });
    const block = coverage();
    const rows = within(block).getAllByText(/^(Answered|Withheld|Sources|Scope|Web)$/).map((node) => node.textContent);
    expect(rows).toEqual(["Answered", "Withheld", "Sources", "Scope", "Web"]);
    expect(block).toHaveTextContent("1 sentence withheld");
    expect(block).toHaveTextContent("“Margins doubled.” — The figure is not in the cited passage.");
    expect(block).toHaveTextContent("press release · pre-XBRL");
    expect(block).toHaveTextContent("Exact filings · AAPL · 0000320193-26-000041. Answers are limited to indexed passages in these exact filings.");
    expect(block).toHaveTextContent("Off for exact-filing questions");
  });

  it("allows at most two exact filings", () => {
    renderDock();
    fireEvent.click(screen.getByRole("button", { name: /^Sources/ }));
    const boxes = screen.getAllByRole("checkbox", { name: /0000320193/ });
    fireEvent.click(boxes[0]);
    fireEvent.click(boxes[1]);
    expect(boxes[2]).toBeDisabled();
    expect(screen.getByRole("button", { name: /^Sources/ })).toHaveTextContent("2 exact filings");
  });
});

describe("refusal routes", () => {
  const fixture = (answerRendering as unknown as { cases: { name: string; result: AnswerResult; presentation: Presentation }[] }).cases;
  it.each([
    ["refusal", () => { const found = fixture.find((entry) => entry.name === "demo refusal")!; return { ...found.result, presentation: found.presentation } as AnswerResult; }],
    ["out_of_scope", () => base({ route: "out_of_scope", answer: "That company is outside the indexed filings.", citations: [] })],
    ["quota_exceeded", () => base({ route: "quota_exceeded", answer: "Question limit reached for this session.", citations: [] })],
  ])("renders %s as a refusal with no coverage block", async (route, make) => {
    const result = make();
    streamMock.mockImplementation(async function* () { yield { event: "done", data: result }; });
    renderDock();
    ask("Should I buy Apple?");
    await flush();
    const card = answerCard();
    expect(card).toHaveAttribute("data-route", route);
    expect(card).toHaveClass("refusal");
    expect(card).toHaveTextContent(result.presentation!.badge.label);
    expect(screen.queryByRole("group", { name: "Coverage" })).toBeNull();
  });
});

describe("setup and error paths (A7)", () => {
  it("holds the question on a 409, shows the setup banner and keeps it in the box", async () => {
    streamMock.mockImplementation(async function* () { yield { event: "error", data: { route: "service_error", error_code: "api_key_required", message: "Add an OpenAI API key to ask live questions.", status: 409 } }; });
    renderDock();
    ask("What was Apple's revenue?");
    await flush();
    const banner = screen.getByText(/Setup required/).closest(".tm-ai-banner")!;
    expect(banner).toHaveTextContent("Add an OpenAI API key to ask live questions.");
    expect(banner).toHaveTextContent("Your question is kept in the box: “What was Apple's revenue?”");
    expect(within(banner as HTMLElement).getByText("Add an OpenAI key")).toBeInTheDocument();
    expect(composer()).toHaveValue("What was Apple's revenue?");
    expect(screen.queryByRole("article", { name: /^Answer · / })).toBeNull();
  });

  it("gives the question back after an error frame and says the service failed", async () => {
    streamMock.mockImplementation(async function* () {
      yield { event: "status", data: { label: "Reading the filings", node: "start", draft: 0 } };
      yield { event: "error", data: { route: "service_error", error_code: "pipeline_failed", message: "The answer service could not complete this question. Please retry." } };
    });
    renderDock();
    ask("What was Apple's revenue?");
    await flush();
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Service unavailable · The answer service could not complete this question. Please retry.");
    expect(alert).toHaveTextContent("Your question is back in the box.");
    expect(composer()).toHaveValue("What was Apple's revenue?");
    expect(answerCard()).toHaveAttribute("data-route", "service_error");
  });

  const serverKeyRejected = "The answer service's model key was rejected; the operator needs to update it.";
  const visitorKeyRejected = "Your API key was rejected; check it and try again.";

  it("says the operator must replace a rejected server key and offers no Retry", async () => {
    const result = base({ route: "service_error", error_code: "provider_auth", answer: serverKeyRejected, citations: [], tier: null, next_actions: [] });
    streamMock.mockImplementation(async function* () { yield { event: "done", data: result }; });
    renderDock();
    ask("What was Apple's revenue?");
    await flush();
    expect(screen.getByRole("alert")).toHaveTextContent(`Service unavailable · ${serverKeyRejected}`);
    expect(answerCard()).toHaveTextContent(serverKeyRejected);
    expect(screen.queryByRole("button", { name: "Retry this question" })).toBeNull();
  });

  it("offers no Retry when a raised server key rejection arrives as an error frame", async () => {
    streamMock.mockImplementation(async function* () {
      yield { event: "error", data: { route: "service_error", error_code: "provider_auth", message: serverKeyRejected } };
    });
    renderDock();
    ask("What was Apple's revenue?");
    await flush();
    expect(screen.getByRole("alert")).toHaveTextContent(`Service unavailable · ${serverKeyRejected}`);
    expect(screen.queryByRole("button", { name: "Retry this question" })).toBeNull();
  });

  it("calls a rejected visitor key a setup to fix and keeps Retry for after the fix", async () => {
    const result = base({ route: "setup_required", error_code: "provider_auth", answer: visitorKeyRejected, citations: [], tier: null, next_actions: [{ kind: "retry" }] });
    streamMock.mockImplementation(async function* () { yield { event: "done", data: result }; });
    renderDock();
    ask("What was Apple's revenue?");
    await flush();
    expect(screen.getByRole("alert")).toHaveTextContent(`Setup required · ${visitorKeyRejected}`);
    expect(composer()).toHaveValue("What was Apple's revenue?");
    expect(screen.getByRole("button", { name: "Retry this question" })).toBeInTheDocument();
  });
});

describe("context follows focus or is locked", () => {
  it("sends the focused window's issuer, then the locked one after the group moves", async () => {
    streamMock.mockImplementation(async function* () { yield { event: "done", data: base() }; });
    renderDock();
    const focused = focusedWindow(useTerminalStore.getState())!;
    const group = focused.link;
    ask("First question");
    await flush();
    act(() => { useTerminalStore.setState({ groups: { ...useTerminalStore.getState().groups, [group]: "MSFT" } }); });
    expect(screen.getByRole("group", { name: "Question context" })).toHaveTextContent("MSFT");
    ask("Second question");
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Follows focus" }));
    expect(screen.getByRole("button", { name: "Locked · MSFT" })).toHaveAttribute("aria-pressed", "false");
    act(() => { useTerminalStore.setState({ groups: { ...useTerminalStore.getState().groups, [group]: "NVDA" } }); });
    ask("Third question");
    await flush();
    expect(streamMock.mock.calls.map(([request]) => request.context_ticker)).toEqual(["AAPL", "MSFT", "MSFT"]);
  });

  it("keeps one thread and one conversation per issuer", async () => {
    streamMock.mockImplementation(async function* () { yield { event: "done", data: base() }; });
    renderDock();
    const group = focusedWindow(useTerminalStore.getState())!.link;
    ask("Apple question");
    await flush();
    act(() => { useTerminalStore.setState({ groups: { ...useTerminalStore.getState().groups, [group]: "MSFT" } }); });
    expect(screen.queryByText("Apple question")).toBeNull();
    ask("Microsoft question");
    await flush();
    act(() => { useTerminalStore.setState({ groups: { ...useTerminalStore.getState().groups, [group]: "AAPL" } }); });
    expect(screen.getByText("Apple question")).toBeInTheDocument();
    expect(screen.queryByText("Microsoft question")).toBeNull();
    const [first, second] = streamMock.mock.calls.map(([request]) => request.conversation_id);
    expect(first).not.toBe(second);
  });
});

describe("citations (A9)", () => {
  async function answered() {
    streamMock.mockImplementation(async function* () { yield { event: "done", data: base({ query_id: 7 }) }; });
    renderDock();
    ask("What was Apple's revenue?");
    await flush();
  }

  it("opens a passage citation in the CF reader through openCitationInTerminal", async () => {
    await answered();
    fireEvent.click(screen.getByRole("button", { name: /^Open source passage 1/ }));
    expect(openMock).toHaveBeenCalledTimes(1);
    expect(openMock.mock.calls[0][0]).toMatchObject({ n: 1, accession: "0000320193-26-000041", evidence_span: { text: "iPhone net sales increased due to higher demand." } });
  });

  it("shows a passage's excerpt in the dock when the reader cannot open it", async () => {
    await answered();
    openMock.mockReturnValueOnce({ ok: false, uid: null, link: null, pinned: null, reason: "This citation has no readable filing passage. Nothing was opened." });
    fireEvent.click(screen.getByRole("button", { name: /^Open source passage 1/ }));
    expect(screen.getByRole("region", { name: "Source 1 detail" })).toHaveTextContent("iPhone net sales increased due to higher demand.");
    expect(useTerminalStore.getState().toasts.at(-1)).toMatchObject({ tone: "err", text: "This citation has no readable filing passage. Nothing was opened." });
  });

  it("opens a fact citation's cell detail with its line, period and value", async () => {
    await answered();
    fireEvent.click(screen.getByRole("button", { name: /^Open reported figure F1/ }));
    const detail = screen.getByRole("region", { name: "Source F1 detail" });
    expect(detail).toHaveTextContent("Revenue");
    expect(detail).toHaveTextContent("2026-06-27");
    expect(detail).toHaveTextContent("$94.0B");
    expect(openMock).not.toHaveBeenCalled();
  });

  it("opens a derived citation's formula and inputs, and an input opens its own cell", async () => {
    await answered();
    fireEvent.click(screen.getByRole("button", { name: /^Open calculation D1/ }));
    const detail = screen.getByRole("region", { name: "Source D1 detail" });
    expect(detail).toHaveTextContent("GrossProfit / Revenues = 46.3%");
    fireEvent.click(within(detail).getByRole("button", { name: /^Open reported figure F1/ }));
    expect(screen.getByRole("region", { name: "Source F1 detail" })).toHaveTextContent("$94.0B");
  });
});
