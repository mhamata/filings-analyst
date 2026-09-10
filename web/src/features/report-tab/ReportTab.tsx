// The Report tab: the blueprints from the prototype, each a canned question
// for the console symbol. Run asks it through the conversation store and
// returns the workbench to the Ask tab, where the report card renders like
// any other answer. Returning here also reuses the company's last completed
// report from this conversation, without issuing another request.
// The peer card needs a second watchlist symbol; without
// one it is left out rather than asking a question with a blank in it.
import { useCompany } from "../../api/queries";
import { useChatStore, type AssistantMessage, type ChatMessage } from "../../state/chat";
import { useAppStore } from "../../state/store";
import { AnswerCard } from "../chat/AnswerCard";

export type BlueprintKey = "income" | "balance" | "cash_flow" | "review" | "peer" | "changes";

export interface Blueprint {
  key: BlueprintKey;
  title: string;
  description: string;
}

export const BLUEPRINTS: readonly Blueprint[] = [
  { key: "income", title: "Statement analysis · income", description: "Growth, margins, EPS; every figure a cell or a formula." },
  { key: "balance", title: "Statement analysis · balance sheet", description: "Cash, securities, debt, net position; coverage questions." },
  { key: "cash_flow", title: "Statement analysis · cash flow", description: "Operating cash flow, capex, free cash flow." },
  { key: "review", title: "Analytical review", description: "Tie-outs, cash quality, earnings-quality screen; a review, not an audit." },
  { key: "peer", title: "Peer comparison", description: "Side by side with another watchlist company on identical measures." },
  { key: "changes", title: "What changed", description: "Section diff between the two latest 10-Ks with a verified summary." },
];

/** The next watchlist symbol after the console symbol, wrapping around; the
 *  first symbol when the console symbol is not on the list; null when the
 *  list holds nothing else. */
export function peerFor(ticker: string, watchlist: readonly string[]): string | null {
  const symbol = ticker.toUpperCase();
  const start = watchlist.indexOf(symbol) + 1;
  for (let offset = 0; offset < watchlist.length; offset += 1) {
    const candidate = watchlist[(start + offset) % watchlist.length];
    if (candidate !== symbol) return candidate;
  }
  return null;
}

/** The question a blueprint asks; null when the peer card has no peer. */
export function blueprintQuestion(key: BlueprintKey, ticker: string, peer: string | null): string | null {
  const symbol = ticker.toUpperCase();
  switch (key) {
    case "income":
      return `Analyze ${symbol}'s income statement`;
    case "balance":
      return `How strong is ${symbol}'s balance sheet?`;
    case "cash_flow":
      return `Analyze ${symbol}'s cash flow statement`;
    case "review":
      return `Run an analytical review of ${symbol}'s filed statements`;
    case "peer":
      return peer ? `Compare ${symbol} with ${peer} on growth, margins and cash` : null;
    case "changes":
      return `What changed in ${symbol}'s risk factors between its two latest 10-Ks?`;
  }
}

interface BlueprintCard extends Blueprint {
  question: string;
}

export function blueprintCards(ticker: string, watchlist: readonly string[]): BlueprintCard[] {
  const peer = peerFor(ticker, watchlist);
  return BLUEPRINTS.flatMap((blueprint) => {
    const question = blueprintQuestion(blueprint.key, ticker, peer);
    return question ? [{ ...blueprint, question }] : [];
  });
}

export function latestCompanyReport(messages: readonly ChatMessage[], ticker: string): AssistantMessage | null {
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const message = messages[index];
    if (message.role !== "assistant" || message.pending) continue;
    const result = message.result;
    if (!result?.report || result.error_code || result.verification_failed || result.evidence_unavailable) continue;
    if (result.report.ticker !== ticker || !result.tickers.includes(ticker)) continue;
    return message;
  }
  return null;
}

export function ReportTab() {
  const ticker = useAppStore((state) => state.ticker);
  const watchlist = useAppStore((state) => state.watchlist);
  const setWorkTab = useAppStore((state) => state.setWorkTab);
  const streaming = useChatStore((state) => state.streaming);
  const messages = useChatStore((state) => state.messages);
  const company = useCompany(ticker);
  const notIndexed = company.data ? !company.data.ingested : false;
  const cards = blueprintCards(ticker, watchlist);
  const latestReport = latestCompanyReport(messages, ticker);

  const run = (question: string) => {
    void useChatStore.getState().ask(question);
    setWorkTab("ask");
  };

  return (
    <div className="view" data-testid="report-tab">
      <div className="blueprints">
        {cards.map((card) => (
          <div className="bp" key={card.key}>
            <b>{card.title}</b>
            <span>{card.description}</span>
            <button type="button" className="run" disabled={streaming} aria-label={`Run ${card.title}`} title={card.question} onClick={() => run(card.question)}>
              Run
            </button>
          </div>
        ))}
      </div>
      <div className="faint bp-note">
        Blueprints run on <b className="mono">{ticker}</b>
        {notIndexed ? " (not indexed: pick an indexed company first)" : ""}. Each report is verified sentence by sentence before it renders; recommendations and valuation opinions are withheld.
      </div>
      <section aria-label={`Latest completed report for ${ticker}`}>
        <h2>Latest completed report · {ticker}</h2>
        {latestReport ? <><p className="faint">From this conversation · {latestReport.question}{latestReport.ticker !== ticker ? ` · Originally asked with ${latestReport.ticker} selected` : ""}</p><AnswerCard key={latestReport.id} message={latestReport} isLast={false} /></>
          : <p className="document-empty">Run a blueprint to create a report. The latest completed report for {ticker} will remain here during this conversation.</p>}
      </section>
    </div>
  );
}
