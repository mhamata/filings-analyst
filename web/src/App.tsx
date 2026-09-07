// The three-pane workspace shell. Phase 1 wires the command bar, the
// navigator and the company console to the read-side API; the Ask flow
// arrives with the answer stream in Phase 2.
import { useEffect, useState } from "react";

import { useCompany, useRuntime } from "./api/queries";
import { Console } from "./features/console/Console";
import { Navigator } from "./features/console/Navigator";
import { SymbolSearch } from "./features/symbols/SymbolSearch";
import { shortCompanyName } from "./lib/format";
import { resolvedTheme, useAppStore } from "./state/store";

type MobilePane = "nav" | "work" | "evid";

export default function App() {
  const { ticker, theme, density, evidenceOpen, toggleTheme, toggleDensity, toggleEvidence } = useAppStore();
  const runtime = useRuntime();
  const company = useCompany(ticker);
  const [mobile, setMobile] = useState<MobilePane>("work");

  useEffect(() => {
    const root = document.documentElement;
    root.dataset.theme = resolvedTheme(theme);
    root.dataset.density = density;
  }, [theme, density]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target && /INPUT|TEXTAREA|SELECT/.test(target.tagName)) return;
      if (event.key.toLowerCase() === "e") toggleEvidence();
      if (event.key.toLowerCase() === "t") toggleTheme();
      if (event.key.toLowerCase() === "d") toggleDensity();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggleEvidence, toggleTheme, toggleDensity]);

  const mode = runtime.data;
  const modePill = mode
    ? mode.is_synthetic
      ? <span className="pill demo" title={mode.detail}>Demo data · synthetic</span>
      : mode.live_ready
        ? <span className="pill live" title={mode.detail}>Live · XBRL</span>
        : <span className="pill warn" title={mode.detail}>Live · unavailable</span>
    : <span className="pill off">Connecting…</span>;
  const name = company.data ? shortCompanyName(company.data.name) : ticker;
  const examples = company.data?.examples ?? [];

  return (
    <div className="app">
      <header className="cmdbar">
        <div className="brand" title="Filings Analyst">
          <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
            <rect x="1" y="8" width="3.2" height="7" rx="1" fill="var(--accent)" />
            <rect x="6.4" y="4" width="3.2" height="11" rx="1" fill="var(--accent)" opacity="0.75" />
            <rect x="11.8" y="1" width="3.2" height="14" rx="1" fill="var(--accent)" opacity="0.5" />
          </svg>
          FILINGS<span className="dot">·</span>ANALYST
        </div>
        <SymbolSearch />
        <div className="cmd-right">
          {modePill}
          <button type="button" className="iconbtn" title="Toggle theme (T)" aria-label="Toggle theme" onClick={toggleTheme}>◐</button>
          <button type="button" className="iconbtn" title="Toggle density (D)" aria-label="Toggle density" onClick={toggleDensity}>▤</button>
          <button type="button" className="iconbtn" title="Show or hide the company pane (E)" aria-label="Show or hide the company pane" onClick={toggleEvidence}>▥</button>
        </div>
      </header>

      <main className={`panes ${evidenceOpen ? "" : "evidence-closed"} mobile-${mobile}`}>
        <Navigator />
        <section className="pane work" aria-label="Workbench">
          <div className="tabs" role="tablist">
            <button type="button" role="tab" aria-selected="true" className="active">Ask</button>
            <button type="button" role="tab" aria-selected="false" disabled title="Arrives with the answer stream">Search</button>
            <button type="button" role="tab" aria-selected="false" disabled title="Arrives with the answer stream">Report</button>
          </div>
          <div className="view">
            <div className="hero">
              <h1>Ask the filings<span>.</span></h1>
              <p>Plain-English questions over {name}'s annual reports, quarterly reports and earnings releases. Every figure is bound to a filing cell or a formula, or it is withheld and you are told why.</p>
              <div className="feats">
                <span><b>Cited passages</b> you can open</span><span>·</span>
                <span><b>{mode?.is_synthetic ? "Synthetic values" : "Numbers from XBRL"}</b>{mode?.is_synthetic ? " clearly labelled" : ", not prose"}</span><span>·</span>
                <span><b>Refuses</b> when the evidence is missing</span>
              </div>
            </div>
            {company.data?.example_note && <div className="empty">{company.data.example_note}</div>}
            <div className="chips" aria-label="Example questions">
              {examples.map((question) => (
                <button type="button" key={question} disabled title="The answer stream arrives in Phase 2">{question}</button>
              ))}
            </div>
          </div>
          <div className="composer">
            <div className="setup">
              <b>Phase 1 of the rebuild</b>
              <span>The console, symbol search and filings run on the new API. Questions and the evidence pane arrive with the answer stream in Phase 2.</span>
            </div>
            <div className="box">
              <textarea rows={1} disabled placeholder={company.data?.placeholder ?? `Ask about ${ticker}'s revenue, risks, or SEC filings`} aria-label="Ask a question" />
              <button type="button" className="send" disabled aria-label="Send">↑</button>
            </div>
            <div className="foot">
              <span>Context: {ticker}</span>
              <span>{mode?.web_enrich_default ? "web background on" : "filings only"}</span>
              <span>Explains SEC filings; not investment advice. Verify sources before acting.</span>
            </div>
          </div>
        </section>
        <aside className="pane evid" aria-label="Company pane">
          <div className="etabs" role="tablist">
            <button type="button" role="tab" aria-selected="true" className="active">Company</button>
            <button type="button" role="tab" aria-selected="false" disabled title="Opens from citation chips in Phase 2">Evidence</button>
            <button type="button" className="close" onClick={toggleEvidence} title="Hide pane (E)">Hide</button>
          </div>
          <Console />
        </aside>
      </main>

      <footer className="status">
        <span><b>Context</b> {ticker}</span>
        <span>{mode ? mode.label : "…"}</span>
        {mode && <span><b>Questions</b> 0 / {mode.question_limit}</span>}
        <span className="spacer" />
        <span>Explains SEC filings; not investment advice.</span>
      </footer>

      <nav className="mobiletabs" aria-label="Panes">
        {(["nav", "work", "evid"] as MobilePane[]).map((pane) => (
          <button type="button" key={pane} className={mobile === pane ? "active" : ""} onClick={() => setMobile(pane)}>
            {pane === "nav" ? "Navigator" : pane === "work" ? "Workbench" : "Company"}
          </button>
        ))}
      </nav>
    </div>
  );
}
