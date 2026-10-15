// The conversation store consumes the answer stream: every status-line label,
// the early answer, the quota counter and its refunds, the error card and the
// held question come from reduceEvent and applyEvent, with askStream mocked.
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/api/answers", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/api/answers")>();
  return { ...actual, askStream: vi.fn() };
});

import answerRendering from "../../tests/fixtures/answer_rendering.json";
import { askStream, type AnswerResult, type AnswerStreamEvent, type Presentation } from "../src/api/answers";
import { KEY_REQUIRED_NOTICE, presentationOf } from "../src/features/chat/fallbacks";
import { isAssistant, useChatStore, type AssistantMessage } from "../src/state/chat";
import { useSettingsStore } from "../src/state/settings";
import { useAppStore } from "../src/state/store";

const streamMock = vi.mocked(askStream);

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

const grounded: AnswerResult = {
  answer: "Revenue was $94.0 billion. [F1]",
  route: "numeric",
  tier: 1,
  citations: [{ n: "F1", company: "Apple Inc.", ticker: "AAPL", form: "10-Q", accession: "0000320193-26-000001" }],
  suggestions: ["How has it trended?"],
  enrichment: null,
  tickers: ["AAPL"],
  latency_ms: 1200,
  can_rate: true,
  verification_failed: false,
  evidence_unavailable: false,
  outside_corpus_transcript: false,
  error_code: null,
  source_state: "xbrl",
  omitted_sentences: 0,
  omitted_details: [],
  next_actions: [],
  report: null,
  query_id: null,
  is_synthetic: false,
};

const status = (label: string, node: string, draft = 0): AnswerStreamEvent => ({ event: "status", data: { label, node, draft } });

function assistant(): AssistantMessage {
  const message = useChatStore.getState().messages.find(isAssistant);
  if (!message) throw new Error("no assistant message");
  return message;
}

/** Every distinct status-line label, in order, as the store publishes them. */
function recordLabels(): { labels: string[]; stop: () => void } {
  const labels: string[] = [];
  const stop = useChatStore.subscribe((state) => {
    const message = state.messages.find(isAssistant);
    if (message && labels[labels.length - 1] !== message.label) labels.push(message.label);
  });
  return { labels, stop };
}

beforeEach(() => {
  useChatStore.getState().reset();
  useSettingsStore.setState({ apiKey: null, webEnabled: null, webDefault: true, webTiers: "all" });
  useAppStore.getState().setTicker("AAPL");
  streamMock.mockReset();
});

describe("chat store", () => {
  it("keeps selected filing IDs and disables web background through a retry", async () => {
    const filingScope = { ticker: "AAPL", accessions: ["0000320193-26-000001"] };
    useChatStore.setState({ filingScopeSupported: true });
    streamMock.mockImplementation(async function* () { yield { event: "done", data: { ...grounded, filing_scope: { ...filingScope, coverage: "indexed_passages", message: "Selected indexed source", filings: [] } } }; });
    await useChatStore.getState().ask("Brief this filing", { filingScope });
    await useChatStore.getState().retry(assistant().id);
    expect(streamMock.mock.calls.map(([request]) => [request.filing_scope, request.enrich, request.charge])).toEqual([[filingScope, false, true], [filingScope, false, false]]);
  });
  it("preserves exact filing scope when a held key question is released after changing company", async () => {
    const filingScope = { ticker: "AAPL", accessions: ["0000320193-26-000001"] };
    useChatStore.setState({ filingScopeSupported: true, requireUserKey: true });
    await useChatStore.getState().ask("Brief this filing", { filingScope });
    useAppStore.getState().setTicker("MSFT"); useSettingsStore.setState({ apiKey: "test-key" });
    streamMock.mockImplementation(async function* () { yield { event: "error", data: { route: "service_error", error_code: "offline", message: "Offline" } }; });
    await useChatStore.getState().askHeld();
    expect(streamMock.mock.calls[0][0]).toMatchObject({ context_ticker: "AAPL", filing_scope: filingScope, enrich: false });
  });
  it("withholds an answer frame that does not retain requested filing scope", async () => {
    useChatStore.setState({ filingScopeSupported: true });
    streamMock.mockImplementation(async function* () { yield { event: "answer", data: grounded }; });
    await useChatStore.getState().ask("Brief this filing", { filingScope: { ticker: "AAPL", accessions: ["0000320193-26-000001"] } });
    expect(assistant().result?.error_code).toBe("filing_scope_mismatch");
  });
  it("does not spend a question on an older server without exact-scope support", async () => {
    await useChatStore.getState().ask("Brief this filing", { filingScope: { ticker: "AAPL", accessions: ["0000320193-26-000001"] } });
    expect([streamMock.mock.calls.length, useChatStore.getState().questionsAsked, useChatStore.getState().setupCode]).toEqual([0, 0, "filing_scope_unsupported"]);
  });
  it("clears filing scope for an ordinary question after a scoped answer", async () => {
    const filingScope = { ticker: "AAPL", accessions: ["0000320193-26-000001"] };
    useChatStore.setState({ filingScopeSupported: true });
    streamMock.mockImplementation(async function* () { yield { event: "done", data: { ...grounded, filing_scope: { ...filingScope, coverage: "indexed_passages", message: "Indexed", filings: [] } } }; });
    await useChatStore.getState().ask("Brief", { filingScope });
    await useChatStore.getState().ask("What is the latest revenue?");
    expect(streamMock.mock.calls[1][0].filing_scope).toBeUndefined();
  });
  it("narrates the stages, the redraft and the word pulse, and shows the answer before done", async () => {
    let onAnswer: AssistantMessage | null = null;
    let onBackground: AssistantMessage | null = null;
    streamMock.mockImplementation(async function* () {
      yield status("Reading the filings", "start");
      yield status("Understanding the question", "rewrite");
      yield status("Drafting with citations", "generate", 1);
      yield { event: "progress", data: { words: 25 } };
      yield status("Drafting with citations", "generate", 2);
      yield { event: "answer", data: grounded };
      onAnswer = assistant();
      yield { event: "background", data: { enrichment: { text: "- Background. [W1]", sources: [{ n: 1, url: "https://example.com/a", domain: "example.com", tier: "press" }], streaming: true } } };
      onBackground = assistant();
      yield { event: "done", data: { ...grounded, query_id: 7, questions_asked: 3, question_limit: 40 } };
    });
    const { labels, stop } = recordLabels();

    await useChatStore.getState().ask("What was revenue?");
    stop();

    expect(labels).toEqual([
      "Reading the filings",
      "Understanding the question",
      "Drafting with citations",
      "Drafting with citations · about 25 words",
      "Verifier flagged an issue · redrafting",
      "Answer ready · searching the web for background",
      "Done",
    ]);
    expect(onAnswer).toMatchObject({ pending: true, step: 4 });
    expect(onAnswer!.result?.answer).toBe(grounded.answer);
    expect(onBackground!.background?.text).toBe("- Background. [W1]");

    const final = assistant();
    expect(final).toMatchObject({ pending: false, label: "Done", background: null });
    expect(final.result?.query_id).toBe(7);
    expect(useChatStore.getState()).toMatchObject({ questionsAsked: 3, questionLimit: 40, streaming: false });
    expect(useChatStore.getState().messages[0]).toMatchObject({ role: "user", text: "What was revenue?" });

    expect(streamMock).toHaveBeenCalledTimes(1);
    const [request, options] = streamMock.mock.calls[0];
    expect(request).toMatchObject({ question: "What was revenue?", context_ticker: "AAPL", charge: true, enrich: true, web_tiers: "all" });
    expect(request.conversation_id).toBe(useChatStore.getState().conversationId);
    expect(options?.apiKey).toBeNull();
  });

  it("says Done on the answer event when the web background is off", async () => {
    useSettingsStore.setState({ webDefault: false });
    streamMock.mockImplementation(async function* () {
      yield { event: "answer", data: grounded };
      yield { event: "done", data: { ...grounded, query_id: 8, questions_asked: 1 } };
    });
    const { labels, stop } = recordLabels();
    await useChatStore.getState().ask("q");
    stop();
    expect(labels).toEqual(["Reading the filings", "Done"]);
    expect(streamMock.mock.calls[0][0].enrich).toBe(false);
  });

  it("charges on send and refunds an out_of_scope answer when done carries no counter", async () => {
    let during = -1;
    streamMock.mockImplementation(async function* () {
      yield status("Reading the filings", "start");
      during = useChatStore.getState().questionsAsked;
      yield { event: "done", data: { ...grounded, route: "out_of_scope", answer: "Outside the indexed companies.", citations: [] } };
    });
    await useChatStore.getState().ask("What about ACME?");
    expect(during).toBe(1);
    expect(useChatStore.getState().questionsAsked).toBe(0);
    expect(assistant().result?.route).toBe("out_of_scope");
  });

  it("turns an error frame into a service_error card with a retry action and refunds the question", async () => {
    streamMock.mockImplementation(async function* () {
      yield status("Reading the filings", "start");
      yield { event: "error", data: { route: "service_error", error_code: "pipeline_failed", message: "The answer service was unavailable." } };
    });
    await useChatStore.getState().ask("q");
    const message = assistant();
    expect(message).toMatchObject({ pending: false, label: "Service unavailable" });
    expect(message.result).toMatchObject({ route: "service_error", answer: "The answer service was unavailable.", can_rate: false, error_code: "pipeline_failed" });
    expect(presentationOf(message.result!).actions.map((action) => action.label)).toEqual(["Retry this question"]);
    expect(presentationOf(message.result!).badge.label).toBe("SERVICE UNAVAILABLE");
    expect(useChatStore.getState()).toMatchObject({ questionsAsked: 0, streaming: false });
  });

  it("turns a rejected server key into an operator card with no retry action", async () => {
    const message = "The answer service's model key was rejected; the operator needs to update it.";
    streamMock.mockImplementation(async function* () {
      yield { event: "error", data: { route: "service_error", error_code: "provider_auth", message } };
    });
    await useChatStore.getState().ask("q");
    expect(assistant()).toMatchObject({ pending: false, label: "Service unavailable" });
    expect(assistant().result).toMatchObject({ route: "service_error", error_code: "provider_auth", answer: message });
    expect(presentationOf(assistant().result!).actions).toEqual([]);
    expect(useChatStore.getState().questionsAsked).toBe(0);
  });

  it("turns a rejected visitor key into a setup card that keeps the retry for after the fix", async () => {
    const message = "Your API key was rejected; check it and try again.";
    streamMock.mockImplementation(async function* () {
      yield { event: "error", data: { route: "setup_required", error_code: "provider_auth", message } };
    });
    await useChatStore.getState().ask("q");
    expect(assistant()).toMatchObject({ pending: false, label: "Setup required" });
    expect(assistant().result).toMatchObject({ route: "setup_required", error_code: "provider_auth", answer: message });
    expect(presentationOf(assistant().result!).actions.map((action) => action.label)).toEqual(["Retry this question"]);
    expect(presentationOf(assistant().result!).badge.label).toBe("SETUP REQUIRED");
  });

  it("pins the counter at the limit and shows the notice on a quota error", async () => {
    const notice = "Session limit reached (40 questions). Start a new browser session later or contact the operator for access.";
    streamMock.mockImplementation(async function* () {
      yield { event: "error", data: { route: "quota_exceeded", error_code: "session_question_limit", message: notice } };
    });
    await useChatStore.getState().ask("q");
    expect(useChatStore.getState()).toMatchObject({ questionsAsked: 40, limitNotice: notice });
    expect(assistant().result?.route).toBe("quota_exceeded");
    expect(presentationOf(assistant().result!).actions).toEqual([]);
  });

  it("holds the question on a readiness refusal and asks it once released", async () => {
    streamMock.mockImplementationOnce(async function* () {
      yield { event: "error", data: { route: "service_error", error_code: "api_key_required", message: "Add a key first.", status: 409 } };
    });
    await useChatStore.getState().ask("What was revenue?");
    expect(useChatStore.getState()).toMatchObject({
      messages: [],
      heldQuestion: "What was revenue?",
      setupNotice: "Add a key first.",
      setupCode: "api_key_required",
      questionsAsked: 0,
      streaming: false,
    });

    streamMock.mockImplementationOnce(async function* () {
      yield { event: "done", data: { ...grounded, query_id: 9, questions_asked: 1 } };
    });
    useChatStore.getState().clearSetupNotice();
    await useChatStore.getState().askHeld();
    expect(useChatStore.getState()).toMatchObject({ heldQuestion: null, setupNotice: null, questionsAsked: 1 });
    expect(useChatStore.getState().messages).toHaveLength(2);
  });

  it("holds the question locally when the runtime requires a key and none is set", async () => {
    useChatStore.getState().configure({ requireUserKey: true, questionLimit: 40 });
    await useChatStore.getState().ask("q");
    expect(streamMock).not.toHaveBeenCalled();
    expect(useChatStore.getState()).toMatchObject({ heldQuestion: "q", setupNotice: KEY_REQUIRED_NOTICE, setupCode: "api_key_required" });

    useSettingsStore.getState().setKey("sk-proj-abcdefghijklmnopqrstuvwxyz");
    streamMock.mockImplementation(async function* () {
      yield { event: "done", data: { ...grounded, query_id: 10, questions_asked: 1 } };
    });
    await useChatStore.getState().askHeld();
    expect(streamMock.mock.calls[0][1]?.apiKey).toBe("sk-proj-abcdefghijklmnopqrstuvwxyz");
    expect(useChatStore.getState().messages).toHaveLength(2);
  });

  it("refuses a charged question at the session limit without calling the API", async () => {
    useChatStore.getState().configure({ requireUserKey: false, questionLimit: 1 });
    streamMock.mockImplementation(async function* () {
      yield { event: "done", data: { ...grounded, query_id: 11 } };
    });
    await useChatStore.getState().ask("first");
    await useChatStore.getState().ask("second");
    expect(streamMock).toHaveBeenCalledTimes(1);
    expect(useChatStore.getState().limitNotice).toBe("Session limit reached (1 questions). Start a new browser session later or contact the operator for access.");
    expect(useChatStore.getState().messages).toHaveLength(2);
  });

  it("re-asks without charge from a retry and keeps the counter across a new conversation", async () => {
    streamMock.mockImplementation(async function* () {
      yield { event: "done", data: { ...grounded, query_id: 12 } };
    });
    await useChatStore.getState().ask("first");
    const first = assistant();
    await useChatStore.getState().retry(first.id);
    expect(streamMock.mock.calls[1][0]).toMatchObject({ question: "first", charge: false, context_ticker: "AAPL" });
    expect(useChatStore.getState().questionsAsked).toBe(1);

    const before = useChatStore.getState().conversationId;
    useChatStore.getState().newConversation();
    expect(useChatStore.getState()).toMatchObject({ messages: [], questionsAsked: 1, evidence: null });
    expect(useChatStore.getState().conversationId).not.toBe(before);
  });

  it("opens the evidence pane at a citation and steps through the latest answer", async () => {
    streamMock.mockImplementation(async function* () {
      yield { event: "done", data: { ...grounded, citations: [...grounded.citations, { n: "F2" }], query_id: 13 } };
    });
    await useChatStore.getState().ask("q");
    const message = assistant();
    useAppStore.getState().setEvidenceOpen(false);

    useChatStore.getState().openEvidence(message.id, "F2");
    expect(useChatStore.getState()).toMatchObject({ evidence: { answerId: message.id, n: "F2" }, etab: "evidence" });
    expect(useAppStore.getState().evidenceOpen).toBe(true);

    useChatStore.getState().stepEvidence(1);
    expect(useChatStore.getState().evidence?.n).toBe("F1");
    useChatStore.getState().stepEvidence(-1);
    expect(useChatStore.getState().evidence?.n).toBe("F2");

    useChatStore.getState().openEvidence(message.id, "F9");
    expect(useChatStore.getState().evidence?.n).toBe("F2");
  });

  it("keeps a verified answer when the stream closes without done: charged, unrated, labelled Done", async () => {
    streamMock.mockImplementation(async function* () {
      yield status("Reading the filings", "start");
      yield { event: "answer", data: grounded };
    });
    await useChatStore.getState().ask("What was revenue?");
    const message = assistant();
    expect(message).toMatchObject({ pending: false, label: "Done" });
    expect(message.result).toMatchObject({ answer: grounded.answer, route: "numeric", query_id: null });
    expect(useChatStore.getState()).toMatchObject({ questionsAsked: 1, streaming: false });
  });

  it("still shows the error card and refunds when the stream closes before any answer", async () => {
    streamMock.mockImplementation(async function* () {
      yield status("Reading the filings", "start");
    });
    await useChatStore.getState().ask("q");
    expect(assistant()).toMatchObject({ pending: false, label: "Service unavailable" });
    expect(assistant().result?.error_code).toBe("stream_ended");
    expect(useChatStore.getState()).toMatchObject({ questionsAsked: 0, streaming: false });
  });

  it("leaves the held question in place when Ask now is pressed while a question streams", async () => {
    useChatStore.setState({ streaming: true, heldQuestion: "held", setupNotice: null, setupCode: null });
    await useChatStore.getState().askHeld();
    expect(streamMock).not.toHaveBeenCalled();
    expect(useChatStore.getState().heldQuestion).toBe("held");
  });

  it("opens a report cell the narrative never cited, asks the pane to take focus, and refuses an id no cell carries", async () => {
    const { result, presentation } = structuredClone(fixtureCase("demo analysis report"));
    const identifier = result.report!.headline!.find((row) => row.key === "net_income")!.prior!.evidence_id!;
    // Keep an explicit incomplete-source case now that the demo graph is complete.
    result.citations = result.citations.filter((citation) => String(citation.n) !== identifier);
    result.report!.sources = result.report!.sources?.filter((row) => row.evidence_id !== identifier);
    streamMock.mockImplementation(async function* () {
      yield { event: "done", data: { ...result, presentation } };
    });
    await useChatStore.getState().ask("q");
    const message = assistant();
    expect(result.citations.some((citation) => String(citation.n) === identifier)).toBe(false);
    expect(result.report?.sources?.some((row) => row.evidence_id === identifier)).toBe(false);

    useChatStore.getState().openEvidence(message.id, identifier);
    expect(useChatStore.getState()).toMatchObject({ evidence: { answerId: message.id, n: identifier }, etab: "evidence", evidenceFocusPending: true });
    useChatStore.getState().consumeEvidenceFocus();
    expect(useChatStore.getState().evidenceFocusPending).toBe(false);

    useChatStore.getState().openEvidence(message.id, "F999999");
    expect(useChatStore.getState()).toMatchObject({ evidence: { answerId: message.id, n: identifier }, evidenceFocusPending: false });
  });
});
