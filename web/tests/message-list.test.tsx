// The conversation view scrolls when a message arrives and while the newest
// answer streams, not when an older card is rated; and the final status label
// is announced through a live region that outlives the status line.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/api/queries", () => ({
  useCompany: () => ({ data: undefined }),
  useRuntime: () => ({ data: undefined, dataUpdatedAt: 0 }),
}));

import type { AnswerResult } from "../src/api/answers";
import { MessageList } from "../src/features/chat/MessageList";
import { useChatStore, type AssistantMessage, type ChatMessage } from "../src/state/chat";

const grounded: AnswerResult = {
  answer: "Revenue was $94.0 billion.",
  route: "numeric",
  tier: 1,
  citations: [],
  suggestions: [],
  enrichment: null,
  tickers: ["AAPL"],
  latency_ms: 0,
  can_rate: false,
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

function assistant(id: string, patch: Partial<AssistantMessage> = {}): AssistantMessage {
  return {
    id,
    role: "assistant",
    pending: false,
    label: "Done",
    node: "finish",
    step: 4,
    draft: 1,
    words: 0,
    result: null,
    background: null,
    rating: 0,
    webRating: 0,
    ratingError: null,
    showNegativeFeedback: false,
    question: "q",
    ticker: "AAPL",
    charge: true,
    enrich: false,
    ...patch,
  };
}

const user = (id: string): ChatMessage => ({ id, role: "user", text: "q" });

// The answer card's next actions read the query client; the data hooks themselves are stubbed above.
const renderList = () => render(<QueryClientProvider client={new QueryClient()}><MessageList /></QueryClientProvider>);

// jsdom lays nothing out; the scrolls the view makes are counted instead.
const scrolls = vi.fn();

beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, "scrollTop", { configurable: true, get: () => 0, set: scrolls });
  Object.defineProperty(HTMLElement.prototype, "scrollHeight", { configurable: true, get: () => 400 });
});

afterAll(() => {
  Reflect.deleteProperty(HTMLElement.prototype, "scrollTop");
  Reflect.deleteProperty(HTMLElement.prototype, "scrollHeight");
});

beforeEach(() => {
  useChatStore.getState().reset();
  scrolls.mockClear();
});

describe("MessageList", () => {
  it("scrolls when a message arrives and while the newest answer streams, not when an older card is rated", () => {
    useChatStore.setState({ messages: [user("u1"), assistant("a1")] });
    renderList();
    expect(scrolls).toHaveBeenCalledTimes(1);

    act(() => useChatStore.getState().setRating("a1", 1));
    expect(scrolls).toHaveBeenCalledTimes(1);

    act(() => useChatStore.setState((state) => ({ messages: [...state.messages, user("u2"), assistant("a2", { pending: true, label: "Reading the filings" })] })));
    expect(scrolls).toHaveBeenCalledTimes(2);

    act(() => useChatStore.getState().applyEvent("a2", { event: "progress", data: { words: 25 } }));
    expect(scrolls).toHaveBeenCalledTimes(3);

    act(() => useChatStore.getState().setRating("a1", -1));
    expect(scrolls).toHaveBeenCalledTimes(3);

    act(() => useChatStore.getState().applyEvent("a2", { event: "done", data: grounded }));
    expect(scrolls).toHaveBeenCalledTimes(4);

    act(() => useChatStore.getState().setRating("a2", 1));
    expect(scrolls).toHaveBeenCalledTimes(4);
  });

  it("announces the final label once the status line is gone", () => {
    useChatStore.setState({ messages: [user("u1"), assistant("a1", { pending: true, label: "Reading the filings" })] });
    const { container } = renderList();
    const live = () => container.querySelector(".sr-only[role=status]") as HTMLElement;
    expect(container.querySelector(".stage")).toHaveTextContent("Reading the filings");
    expect(live().textContent).toBe("");

    act(() => useChatStore.getState().applyEvent("a1", { event: "done", data: grounded }));
    expect(container.querySelector(".stage")).toBeNull();
    expect(live().textContent).toBe("Done");

    act(() => useChatStore.setState({ messages: [user("u2"), assistant("a2", { pending: true })] }));
    act(() => useChatStore.getState().applyEvent("a2", { event: "error", data: { route: "service_error", error_code: "pipeline_failed", message: "Down." } }));
    expect(live().textContent).toBe("Service unavailable");
  });
});

describe("a rejected model key in the classic workspace", () => {
  const rejected = (patch: Partial<AnswerResult>): AnswerResult => ({ ...grounded, tier: null, tickers: [], source_state: "unavailable", ...patch });

  it("shows the operator's words and no Retry button when the server's key was rejected", () => {
    const answer = "The answer service's model key was rejected; the operator needs to update it.";
    useChatStore.setState({ messages: [user("u1"), assistant("a1", { result: rejected({ route: "service_error", error_code: "provider_auth", answer, next_actions: [] }) })] });
    renderList();
    expect(screen.getByText(answer)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry this question" })).toBeNull();
  });

  it("asks the visitor to check their key and keeps Retry for after the fix", () => {
    const answer = "Your API key was rejected; check it and try again.";
    useChatStore.setState({ messages: [user("u1"), assistant("a1", { result: rejected({ route: "setup_required", error_code: "provider_auth", answer, next_actions: [{ kind: "retry" }] }) })] });
    renderList();
    expect(screen.getByText(answer)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry this question" })).toBeInTheDocument();
  });
});
