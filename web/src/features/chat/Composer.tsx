// The question box. Enter sends, Shift+Enter breaks a line, the textarea grows
// to six rows. The setup banner, the held question and the quota notice sit
// next to the input they gate, as the Streamlit shell placed them.
import { useEffect, useRef, useState, type KeyboardEvent } from "react";

import { useCompany, useRuntime } from "../../api/queries";
import { useChatStore } from "../../state/chat";
import { useSettingsStore, webEnabledOf } from "../../state/settings";
import { useAppStore } from "../../state/store";
import { SERVICE_UNAVAILABLE_LABEL, SETUP_REQUIRED_LABEL } from "./stages";

export const MAX_ROWS = 6;
/** Matches the textarea's max-height in global.css. */
const MAX_HEIGHT_PX = 120;
export const DISCLAIMER = "Explains SEC filings; not investment advice. Verify sources before acting.";
// The words live in stages.ts so the failure label and this banner agree.
export const SETUP_REQUIRED_TITLE = SETUP_REQUIRED_LABEL;

/** One row per line, capped, so a pasted paragraph never swallows the pane. */
export function rowsFor(text: string): number {
  return Math.min(MAX_ROWS, Math.max(1, text.split("\n").length));
}

export function Composer() {
  const ticker = useAppStore((state) => state.ticker);
  const company = useCompany(ticker);
  const runtime = useRuntime();
  const streaming = useChatStore((state) => state.streaming);
  const ask = useChatStore((state) => state.ask);
  const askHeld = useChatStore((state) => state.askHeld);
  const heldQuestion = useChatStore((state) => state.heldQuestion);
  const setupNotice = useChatStore((state) => state.setupNotice);
  const setupCode = useChatStore((state) => state.setupCode);
  const clearSetupNotice = useChatStore((state) => state.clearSetupNotice);
  const limitNotice = useChatStore((state) => state.limitNotice);
  const dismissLimitNotice = useChatStore((state) => state.dismissLimitNotice);
  const questionsAsked = useChatStore((state) => state.questionsAsked);
  const questionLimit = useChatStore((state) => state.questionLimit);
  const apiKey = useSettingsStore((state) => state.apiKey);
  const webOn = useSettingsStore(webEnabledOf);
  const [text, setText] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);

  // A key arriving satisfies a key hold; the notice gives way to "Ask now".
  useEffect(() => {
    if (apiKey && setupCode === "api_key_required") clearSetupNotice();
  }, [apiKey, setupCode, clearSetupNotice]);

  // The backend coming back satisfies a backend hold the same way. The
  // runtime snapshot the hold was raised under may predate the outage, so
  // only a snapshot fetched after the hold can release it.
  const liveReady = runtime.data?.live_ready === true;
  const runtimeAt = runtime.dataUpdatedAt;
  const holdRuntimeAt = useRef<number | null>(null);
  useEffect(() => {
    if (setupCode !== "backend_unavailable") {
      holdRuntimeAt.current = null;
      return;
    }
    holdRuntimeAt.current ??= runtimeAt;
    if (liveReady && runtimeAt > holdRuntimeAt.current) clearSetupNotice();
  }, [setupCode, liveReady, runtimeAt, clearSetupNotice]);

  // Grow with the content up to the row cap. jsdom reports no scroll height,
  // so the rows attribute carries the same rule where there is no layout.
  useEffect(() => {
    const element = box.current;
    if (!element || !element.scrollHeight) return;
    element.style.height = "auto";
    element.style.height = `${Math.min(element.scrollHeight, MAX_HEIGHT_PX)}px`;
  }, [text]);

  const canSend = text.trim().length > 0 && !streaming;

  const send = () => {
    if (!canSend) return;
    const question = text;
    setText("");
    void ask(question);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    send();
  };

  const placeholder = company.data?.placeholder ?? `Ask about ${ticker}'s revenue, risks, or SEC filings`;
  const showAskNow = Boolean(heldQuestion) && !setupNotice;

  return (
    <div className="composer">
      {(setupNotice || heldQuestion) && (
        <div className="setup" role="status">
          {setupNotice && (
            <>
              <b>{setupCode === "backend_unavailable" ? SERVICE_UNAVAILABLE_LABEL : SETUP_REQUIRED_TITLE}</b>
              <span>{setupNotice}</span>
            </>
          )}
          {setupNotice && heldQuestion && <span className="held">Saved question: “{heldQuestion}”</span>}
          {showAskNow && (
            <button type="button" disabled={streaming} onClick={() => void askHeld()}>Ask now: {heldQuestion}</button>
          )}
        </div>
      )}
      {limitNotice && (
        <div className="setup limit" role="alert">
          <span>{limitNotice}</span>
          <button type="button" className="dismiss" onClick={dismissLimitNotice}>Dismiss</button>
        </div>
      )}
      <div className="box">
        <textarea
          ref={box}
          rows={rowsFor(text)}
          value={text}
          placeholder={placeholder}
          aria-label="Ask a question"
          onChange={(event) => setText(event.target.value)}
          onKeyDown={onKeyDown}
        />
        <button type="button" className="send" disabled={!canSend} aria-label="Send" onClick={send}>↑</button>
      </div>
      <div className="foot">
        <span>Context: {ticker}</span>
        <span>{webOn ? "web background on" : "filings only"}</span>
        <span>{DISCLAIMER}</span>
        <span className="quota">Questions {questionsAsked} / {questionLimit}</span>
      </div>
    </div>
  );
}
