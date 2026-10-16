// Conversation state, memory only: the message list, the stream in flight,
// the soft quota counter, the held question and the evidence selection. The
// stream is consumed here so components only render; reduceEvent is the pure
// step that decides every status-line label, and tests exercise it directly.
import { create } from "zustand";

import { askStream, type AnswerRequest, type AnswerResult, type AnswerStreamEvent, type Enrichment, type ErrorEvent, type FilingScope } from "../api/answers";
import { KEY_REQUIRED_NOTICE, REFUNDABLE_ROUTES, UNEXPECTED_ERROR_MESSAGE, clientErrorResult, limitReachedMessage } from "../features/chat/fallbacks";
import { ANSWER_READY_LABEL, DONE_LABEL, INITIAL_LABEL, STEP_COUNT, failureLabel, stageLabel, stepForNode, writingPulse } from "../features/chat/stages";
import { evidenceCitation } from "../lib/report";
import { useSettingsStore, webEnabledOf } from "./settings";
import { useAppStore } from "./store";
import { useEvidenceStore } from "./evidence";

export type Rating = 0 | 1 | -1;

export interface UserMessage {
  id: string;
  role: "user";
  text: string;
}

export interface AssistantMessage {
  id: string;
  role: "assistant";
  pending: boolean;
  label: string;
  node: string;
  step: number;
  draft: number;
  words: number;
  result: AnswerResult | null;
  background: Enrichment | null;
  rating: Rating;
  webRating: Rating;
  ratingError: string | null;
  showNegativeFeedback: boolean;
  /** The question and console symbol the request carried, for retries. */
  question: string;
  ticker: string;
  charge: boolean;
  enrich: boolean;
  filingScope?: FilingScope;
}

export type ChatMessage = UserMessage | AssistantMessage;
export type EvidenceTab = "company" | "evidence" | "research" | "document";
export type MobilePane = "nav" | "work" | "evid";

export interface EvidenceRef {
  answerId: string;
  n: string;
}

export interface AskOptions {
  charge?: boolean;
  ticker?: string;
  filingScope?: FilingScope;
}

const MOBILE_BREAKPOINT = 960;
const DEFAULT_QUESTION_LIMIT = 40;

export function newId(): string {
  const webCrypto = globalThis.crypto;
  if (webCrypto && typeof webCrypto.randomUUID === "function") return webCrypto.randomUUID();
  // A runtime without WebCrypto: the id only has to be unique within this tab.
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

export function isAssistant(message: ChatMessage): message is AssistantMessage {
  return message.role === "assistant";
}

/** The readiness refusals the server answers with 409 before any stream. */
export function isReadinessRefusal(error: ErrorEvent): boolean {
  return error.status === 409 || error.error_code === "api_key_required" || error.error_code === "backend_unavailable";
}

/** One stream event applied to the pending assistant message. */
export function reduceEvent(message: AssistantMessage, event: AnswerStreamEvent): AssistantMessage {
  switch (event.event) {
    case "status": {
      const { label, node, draft } = event.data;
      return { ...message, node, draft, label: stageLabel(label, draft), step: Math.max(message.step, stepForNode(node)) };
    }
    case "progress":
      return { ...message, words: event.data.words, label: writingPulse(event.data.words) };
    case "answer":
      // The verified answer renders now; the web background may still follow.
      return { ...message, result: event.data, step: STEP_COUNT, label: message.enrich ? ANSWER_READY_LABEL : DONE_LABEL };
    case "background":
      return { ...message, background: event.data.enrichment };
    case "done":
      return { ...message, result: event.data, background: null, pending: false, label: DONE_LABEL, step: STEP_COUNT };
    case "error": {
      const result = clientErrorResult(event.data);
      return { ...message, result, background: null, pending: false, label: failureLabel(result.route) };
    }
  }
}

export function latestAnswer(messages: readonly ChatMessage[]): AssistantMessage | null {
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const message = messages[index];
    if (isAssistant(message) && message.result && !message.pending) return message;
  }
  return null;
}

function findAssistant(messages: readonly ChatMessage[], id: string): AssistantMessage | undefined {
  const message = messages.find((candidate) => candidate.id === id);
  return message && isAssistant(message) ? message : undefined;
}

function replaceMessage(messages: readonly ChatMessage[], next: ChatMessage): ChatMessage[] {
  return messages.map((message) => (message.id === next.id ? next : message));
}

function pendingMessage(question: string, ticker: string, charge: boolean, enrich: boolean): AssistantMessage {
  return {
    id: newId(),
    role: "assistant",
    pending: true,
    label: INITIAL_LABEL,
    node: "start",
    step: 0,
    draft: 0,
    words: 0,
    result: null,
    background: null,
    rating: 0,
    webRating: 0,
    ratingError: null,
    showNegativeFeedback: false,
    question,
    ticker,
    charge,
    enrich,
  };
}

function isMobileViewport(): boolean {
  return typeof window !== "undefined" && window.innerWidth <= MOBILE_BREAKPOINT;
}

interface ChatData {
  conversationId: string;
  messages: ChatMessage[];
  streaming: boolean;
  questionsAsked: number;
  questionLimit: number;
  requireUserKey: boolean;
  filingScopeSupported: boolean;
  heldQuestion: string | null;
  heldOptions: AskOptions | null;
  setupNotice: string | null;
  /** Why the question is held (api_key_required, backend_unavailable), so a
   *  saved key can release a key hold and nothing else. */
  setupCode: string | null;
  limitNotice: string | null;
  evidence: EvidenceRef | null;
  /** Set when a chip opens a citation; the pane takes focus once and clears it. */
  evidenceFocusPending: boolean;
  etab: EvidenceTab;
  mobile: MobilePane;
}

interface ChatState extends ChatData {
  configure: (runtime: { requireUserKey: boolean; questionLimit: number; filingScopeSupported?: boolean }) => void;
  ask: (question: string, options?: AskOptions) => Promise<void>;
  applyEvent: (id: string, event: AnswerStreamEvent) => void;
  newConversation: () => void;
  retry: (messageId: string) => Promise<void>;
  switchTicker: (ticker: string, messageId: string) => Promise<void>;
  holdQuestion: (question: string, notice: string, code?: string | null) => void;
  askHeld: () => Promise<void>;
  clearSetupNotice: () => void;
  dismissLimitNotice: () => void;
  setRating: (id: string, rating: Rating) => void;
  setRatingError: (id: string, error: string | null) => void;
  setShowNegativeFeedback: (id: string, show: boolean) => void;
  setWebRating: (id: string, rating: Rating) => void;
  openEvidence: (answerId: string, n: string) => void;
  closeEvidence: () => void;
  consumeEvidenceFocus: () => void;
  stepEvidence: (delta: 1 | -1) => void;
  setEtab: (etab: EvidenceTab) => void;
  setMobile: (mobile: MobilePane) => void;
  reset: () => void;
}

const initialData = (): ChatData => ({
  conversationId: newId(),
  messages: [],
  streaming: false,
  questionsAsked: 0,
  questionLimit: DEFAULT_QUESTION_LIMIT,
  requireUserKey: false,
  filingScopeSupported: false,
  heldQuestion: null,
  heldOptions: null,
  setupNotice: null,
  setupCode: null,
  limitNotice: null,
  evidence: null,
  evidenceFocusPending: false,
  etab: "company",
  mobile: "work",
});

// The stream in flight; module-level so "New conversation" can abort it
// without the controller living in React state.
let activeStream: AbortController | null = null;

export const useChatStore = create<ChatState>()((set, get) => {
  const patchMessage = (id: string, patch: Partial<AssistantMessage>) =>
    set((state) => ({
      messages: state.messages.map((message) => (message.id === id && isAssistant(message) ? { ...message, ...patch } : message)),
    }));

  return {
    ...initialData(),

    configure: ({ requireUserKey, questionLimit, filingScopeSupported = false }) =>
      set({ requireUserKey, questionLimit: questionLimit > 0 ? questionLimit : get().questionLimit, filingScopeSupported,
        ...(filingScopeSupported && get().setupCode === "filing_scope_unsupported" ? { setupNotice: null, setupCode: null } : {}) }),

    ask: async (question, options = {}) => {
      const text = question.trim();
      if (!text || get().streaming) return;
      const charge = options.charge ?? true;
      const ticker = (options.filingScope?.ticker ?? options.ticker ?? useAppStore.getState().ticker).toUpperCase();
      const requestOptions = { ...options, ticker, ...(options.filingScope ? { filingScope: structuredClone(options.filingScope) } : {}) };
      if (options.filingScope && !get().filingScopeSupported) {
        set({ heldQuestion: text, heldOptions: requestOptions, setupNotice: "This server does not yet support questions limited to selected filings. Refresh after updating the app.", setupCode: "filing_scope_unsupported" });
        return;
      }
      const settings = useSettingsStore.getState();
      if (get().requireUserKey && !settings.apiKey) {
        set({ heldQuestion: text, heldOptions: requestOptions, setupNotice: KEY_REQUIRED_NOTICE, setupCode: "api_key_required" });
        return;
      }
      if (charge && get().questionsAsked >= get().questionLimit) {
        set({ limitNotice: limitReachedMessage(get().questionLimit) });
        return;
      }
      const enrich = options.filingScope ? false : webEnabledOf(settings);
      const user: UserMessage = { id: newId(), role: "user", text };
      const assistant = pendingMessage(text, ticker, charge, enrich);
      assistant.filingScope = requestOptions.filingScope;
      set((state) => ({
        messages: [...state.messages, user, assistant],
        streaming: true,
        heldQuestion: null,
        heldOptions: null,
        setupNotice: null,
        setupCode: null,
        limitNotice: null,
        questionsAsked: charge ? state.questionsAsked + 1 : state.questionsAsked,
      }));

      const controller = new AbortController();
      activeStream = controller;
      const request: AnswerRequest = {
        question: text,
        conversation_id: get().conversationId,
        context_ticker: ticker,
        enrich,
        web_tiers: settings.webTiers,
        charge,
        ...(requestOptions.filingScope ? { filing_scope: requestOptions.filingScope } : {}),
      };
      // Readiness refusal (409): keep the question, show the notice, give the
      // counter back; the composer offers "Ask now" once a key is saved.
      const hold = (error: ErrorEvent) =>
        set((state) => ({
          messages: state.messages.filter((message) => message.id !== user.id && message.id !== assistant.id),
          heldQuestion: text,
          heldOptions: requestOptions,
          setupNotice: error.message,
          setupCode: error.error_code,
          questionsAsked: charge ? Math.max(0, state.questionsAsked - 1) : state.questionsAsked,
        }));
      try {
        for await (const event of askStream(request, { apiKey: settings.apiKey, signal: controller.signal })) {
          if (controller.signal.aborted) return;
          if (event.event === "error" && isReadinessRefusal(event.data)) {
            hold(event.data);
            return;
          }
          if (requestOptions.filingScope && (event.event === "answer" || event.event === "done")) {
            const returned = event.data.filing_scope;
            const expected = requestOptions.filingScope;
            if (!returned || returned.ticker !== ticker || [...returned.accessions].sort().join(",") !== [...expected.accessions].sort().join(",")) {
              // An older or incompatible server must never turn an exact-source
              // question into a silently broadened answer on this client.
              get().applyEvent(assistant.id, { event: "error", data: { route: "service_error", error_code: "filing_scope_mismatch", message: "The answer did not retain the selected filing scope and was withheld. Refresh the app before retrying." } });
              if (typeof event.data.questions_asked === "number") set({ questionsAsked: Math.max(0, event.data.questions_asked) });
              controller.abort(); return;
            }
          }
          get().applyEvent(assistant.id, event);
        }
      } catch {
        if (controller.signal.aborted) return;
        get().applyEvent(assistant.id, { event: "error", data: { route: "service_error", error_code: "stream_failed", message: UNEXPECTED_ERROR_MESSAGE } });
      } finally {
        if (activeStream === controller) {
          activeStream = null;
          set((state) => {
            const message = findAssistant(state.messages, assistant.id);
            if (!message || !message.pending) return { streaming: false };
            if (message.result) {
              // The verified answer arrived and only the done frame was lost:
              // the card stays, the server charged, and rating stays off
              // because the answer frame carries no query_id.
              return { streaming: false, messages: replaceMessage(state.messages, { ...message, pending: false, label: DONE_LABEL }) };
            }
            // The stream closed before any answer: an error card, the question refunded.
            const ended = reduceEvent(message, { event: "error", data: { route: "service_error", error_code: "stream_ended", message: UNEXPECTED_ERROR_MESSAGE } });
            return {
              streaming: false,
              messages: replaceMessage(state.messages, ended),
              questionsAsked: charge ? Math.max(0, state.questionsAsked - 1) : state.questionsAsked,
            };
          });
        }
      }
    },

    applyEvent: (id, event) => {
      const state = get();
      const message = findAssistant(state.messages, id);
      if (!message) return;
      const patch: Partial<ChatData> = { messages: replaceMessage(state.messages, reduceEvent(message, event)) };
      if (event.event === "done") {
        const { questions_asked: asked, question_limit: limit, route } = event.data;
        if (typeof asked === "number") patch.questionsAsked = Math.max(0, asked);
        else if (message.charge && REFUNDABLE_ROUTES.has(route)) patch.questionsAsked = Math.max(0, state.questionsAsked - 1);
        if (typeof limit === "number" && limit > 0) patch.questionLimit = limit;
      }
      if (event.event === "error") {
        if (event.data.route === "quota_exceeded") {
          patch.questionsAsked = state.questionLimit;
          patch.limitNotice = event.data.message;
        } else if (message.charge) {
          patch.questionsAsked = Math.max(0, state.questionsAsked - 1);
        }
      }
      set(patch);
    },

    newConversation: () => {
      activeStream?.abort();
      activeStream = null;
      useEvidenceStore.getState().setBundle(null);
      // The question count carries over: the limit is per browser session.
      set({ conversationId: newId(), messages: [], streaming: false, evidence: null, evidenceFocusPending: false, etab: "company", heldQuestion: null, heldOptions: null, setupNotice: null, setupCode: null, limitNotice: null });
    },

    retry: async (messageId) => {
      const message = findAssistant(get().messages, messageId);
      if (message) await get().ask(message.question, { charge: false, ticker: message.ticker, ...(message.filingScope ? { filingScope: message.filingScope } : {}) });
    },

    switchTicker: async (ticker, messageId) => {
      const symbol = ticker.toUpperCase();
      const message = findAssistant(get().messages, messageId);
      useAppStore.getState().setTicker(symbol);
      set({ evidence: null, etab: "company" });
      if (message) await get().ask(message.question, { charge: false, ticker: symbol });
    },

    holdQuestion: (question, notice, code = null) => set({ heldQuestion: question.trim() || null, heldOptions: null, setupNotice: notice, setupCode: code }),

    askHeld: async () => {
      const held = get().heldQuestion;
      const options = get().heldOptions;
      // ask() returns early while a question streams; the held question must
      // survive that so the button still works once the stream ends.
      if (!held || get().streaming) return;
      set({ heldQuestion: null, heldOptions: null, setupNotice: null, setupCode: null });
      await get().ask(held, options ?? {});
    },

    dismissLimitNotice: () => set({ limitNotice: null }),

    // A saved key satisfies a key hold; the composer then offers "Ask now".
    clearSetupNotice: () => set({ setupNotice: null, setupCode: null }),

    setRating: (id, rating) => patchMessage(id, { rating, ratingError: null, showNegativeFeedback: false }),
    setRatingError: (id, error) => patchMessage(id, { ratingError: error }),
    setShowNegativeFeedback: (id, show) => patchMessage(id, { showNegativeFeedback: show }),
    setWebRating: (id, rating) => patchMessage(id, { webRating: rating }),

    // A marker opens when the answer cites it or a report cell carries it;
    // the pane then takes focus once, so keyboard and screen-reader users
    // land on what they opened.
    openEvidence: (answerId, n) => {
      const bundle = useEvidenceStore.getState().bundle;
      const result = findAssistant(get().messages, answerId)?.result;
      const standalone = bundle?.id === answerId && bundle.citations.some((citation) => String(citation.n) === n);
      if (!standalone && (!result || !evidenceCitation(result, n))) return;
      if (!standalone) useEvidenceStore.getState().setBundle(null);
      useAppStore.getState().setEvidenceOpen(true);
      set({ evidence: { answerId, n }, evidenceFocusPending: true, etab: "evidence", mobile: isMobileViewport() ? "evid" : get().mobile });
    },

    closeEvidence: () => {
      useEvidenceStore.getState().setBundle(null);
      set({ evidence: null, evidenceFocusPending: false, etab: "company" });
    },

    consumeEvidenceFocus: () => set({ evidenceFocusPending: false }),

    stepEvidence: (delta) => {
      const current = get().evidence;
      const bundle = useEvidenceStore.getState().bundle;
      // Stay with the selected source collection, including older answers.
      const answer = (current ? findAssistant(get().messages, current.answerId) : null) ?? latestAnswer(get().messages);
      const standalone = bundle && current?.answerId === bundle.id;
      const citations = standalone ? bundle.citations : answer?.result?.citations ?? [];
      const answerId = standalone ? bundle.id : answer?.id;
      if (!answerId || !citations.length) return;
      const index = current?.answerId === answerId ? citations.findIndex((citation) => String(citation.n) === current.n) : -1;
      const next = (index + delta + citations.length) % citations.length;
      get().openEvidence(answerId, String(citations[next].n));
    },

    setEtab: (etab) => set({ etab }),
    setMobile: (mobile) => set({ mobile }),

    reset: () => {
      activeStream?.abort();
      activeStream = null;
      useEvidenceStore.getState().setBundle(null);
      set(initialData());
    },
  };
});
