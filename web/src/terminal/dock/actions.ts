// How the dock asks: through the shared chat store's ask() (one answer
// client, the real stream), with the issuer as context_ticker, the issuer
// thread's own conversation id, an exact filing scope when one is chosen,
// and a stamp recording what the question was sent with.
import { isAssistant, useChatStore, type AssistantMessage } from "../../state/chat";
import { useSettingsStore } from "../../state/settings";
import type { FnCode } from "../catalog";
import { useTerminalStore } from "../store";
import { useDockStore } from "./dockStore";

export interface DockAsk {
  issuer: string;
  fn?: FnCode | null;
  /** One or two accessions for an exact-filing question; empty for the company corpus. */
  accessions?: readonly string[];
  charge?: boolean;
}

export type AskOutcome = "sent" | "held" | "busy" | "refused";

/** Point the shared conversation at the issuer's thread before a request. */
function pointAtThread(issuer: string): void {
  useChatStore.setState({ conversationId: useDockStore.getState().conversationFor(issuer) });
}

/** Record the stamp on the message ask() just appended, if it appended one. */
function stampNew(before: number, issuer: string, fn: FnCode | null, accessions: readonly string[]): boolean {
  const after = useChatStore.getState().messages;
  const last = after.at(-1);
  if (after.length <= before || !last || !isAssistant(last)) return false;
  useDockStore.getState().stamp(last.id, {
    at: Date.now(), issuer, fn, accessions: [...accessions], enrich: last.enrich, webTiers: useSettingsStore.getState().webTiers,
  });
  return true;
}

export function askInDock(question: string, { issuer, fn = null, accessions = [], charge = true }: DockAsk): AskOutcome {
  const text = question.trim();
  const chat = useChatStore.getState();
  if (!text) return "refused";
  if (chat.streaming) return "busy";
  const symbol = issuer.toUpperCase();
  pointAtThread(symbol);
  const before = chat.messages.length;
  const filingScope = accessions.length ? { ticker: symbol, accessions: [...accessions] } : undefined;
  void useChatStore.getState().ask(text, { ticker: symbol, charge, ...(filingScope ? { filingScope } : {}) });
  if (stampNew(before, symbol, fn, accessions)) return "sent";
  return useChatStore.getState().heldQuestion ? "held" : "refused";
}

/** "Ask now" for a held question, in the thread it was asked for. */
export function askHeldInDock(fn: FnCode | null): AskOutcome {
  const chat = useChatStore.getState();
  if (!chat.heldQuestion) return "refused";
  if (chat.streaming) return "busy";
  const issuer = (chat.heldOptions?.filingScope?.ticker ?? chat.heldOptions?.ticker ?? "").toUpperCase();
  if (issuer) pointAtThread(issuer);
  const before = chat.messages.length;
  void chat.askHeld();
  if (stampNew(before, issuer, fn, chat.heldOptions?.filingScope?.accessions ?? [])) return "sent";
  return useChatStore.getState().heldQuestion ? "held" : "refused";
}

/** Retry without charge, keeping the question's ticker and filing scope. */
export function retryInDock(message: AssistantMessage, fn: FnCode | null): AskOutcome {
  return askInDock(message.question, { issuer: message.ticker, fn, accessions: message.filingScope?.accessions ?? [], charge: false });
}

/** "Switch to T and ask again": the dock's issuer becomes T (the focused
 *  window's group when following focus, the lock otherwise), then the
 *  question is asked again without charge. */
export function switchInDock(ticker: string, message: AssistantMessage, fn: FnCode | null): AskOutcome {
  const symbol = ticker.toUpperCase();
  const dock = useDockStore.getState();
  if (dock.follow) useTerminalStore.getState().loadTicker(symbol);
  else dock.lockTo(symbol);
  return askInDock(message.question, { issuer: symbol, fn, charge: false });
}

/** Drop one issuer's thread and give it a fresh conversation id. */
export function newThreadInDock(issuer: string): void {
  const chat = useChatStore.getState();
  if (chat.streaming) return;
  const symbol = issuer.toUpperCase();
  const removed = new Set<string>();
  chat.messages.forEach((message, index) => {
    if (!isAssistant(message) || message.ticker.toUpperCase() !== symbol) return;
    removed.add(message.id);
    const previous = chat.messages[index - 1];
    if (previous && !isAssistant(previous)) removed.add(previous.id);
  });
  if (chat.evidence && removed.has(chat.evidence.answerId)) chat.closeEvidence();
  useChatStore.setState({ messages: chat.messages.filter((message) => !removed.has(message.id)) });
  useDockStore.getState().newThread(symbol);
}
