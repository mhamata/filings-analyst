// The conversation: user bubbles, the status line while a question streams,
// answer cards, and the hero with example questions when nothing has been
// asked yet. The view scrolls to the newest message on every change, as the
// prototype does after each render.
import { Fragment, useEffect, useRef } from "react";

import { useCompany, useRuntime } from "../../api/queries";
import { shortCompanyName } from "../../lib/format";
import { isAssistant, useChatStore } from "../../state/chat";
import { useAppStore } from "../../state/store";
import { AnswerCard } from "./AnswerCard";
import { StatusLine } from "./StatusLine";
import { SuggestionChips } from "./SuggestionChips";

function Hero() {
  const ticker = useAppStore((state) => state.ticker);
  const runtime = useRuntime();
  const company = useCompany(ticker);
  const ask = useChatStore((state) => state.ask);
  const streaming = useChatStore((state) => state.streaming);
  const name = company.data ? shortCompanyName(company.data.name) : ticker;
  const synthetic = runtime.data?.is_synthetic ?? false;
  return (
    <>
      <div className="hero">
        <h1>Ask the filings<span>.</span></h1>
        <p>Plain-English questions over {name}'s annual reports, quarterly reports and earnings releases. Every figure is bound to a filing cell or a formula, or it is withheld and you are told why.</p>
        <div className="feats">
          <span><b>Cited passages</b> you can open</span><span>·</span>
          <span><b>{synthetic ? "Synthetic values" : "Numbers from XBRL"}</b>{synthetic ? " clearly labelled" : ", not prose"}</span><span>·</span>
          <span><b>Refuses</b> when the evidence is missing</span>
        </div>
      </div>
      {company.data?.example_note && <div className="empty">{company.data.example_note}</div>}
      <SuggestionChips questions={company.data?.examples ?? []} disabled={streaming} onPick={(question) => void ask(question)} label="Example questions" />
    </>
  );
}

export function MessageList() {
  const messages = useChatStore((state) => state.messages);
  const view = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const element = view.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [messages]);

  return (
    <div className="view" ref={view}>
      {messages.length === 0 ? (
        <Hero />
      ) : (
        <div className="convo">
          {messages.map((message, index) => {
            if (!isAssistant(message)) return <div className="msg-user" key={message.id}>{message.text}</div>;
            return (
              <Fragment key={message.id}>
                {message.pending && <StatusLine label={message.label} step={message.step} />}
                {message.result && <AnswerCard message={message} isLast={index === messages.length - 1} />}
              </Fragment>
            );
          })}
        </div>
      )}
    </div>
  );
}
