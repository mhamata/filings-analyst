// The command bar's symbol search: a real combobox that ranks on every
// keystroke with the shared scorer, jumps on Enter only when the top match is
// confident, and offers to watch a company from the same row.
import { useEffect, useId, useMemo, useRef, useState } from "react";

import { useIngested, useSymbols } from "../../api/queries";
import { useAppStore } from "../../state/store";
import { useChatStore } from "../../state/chat";
import { isTypingTarget } from "../../lib/hotkeys";
import { hasActiveDialog } from "../settings/useDialogFocus";
import { matchingCommands, showWorkbench, type WorkspaceCommand } from "./commands";
import { rankSymbols, topIsConfident, type SymbolMatch } from "./rank";

export function SymbolSearch() {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [focused, setFocused] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const listId = useId();
  const symbols = useSymbols(focused || query.length > 0);
  const ingested = useIngested();
  const { setTicker, watch, watchlist } = useAppStore();

  const ingestedSet = useMemo(() => new Set(ingested.data ?? []), [ingested.data]);
  const matches: SymbolMatch[] = useMemo(
    () => (symbols.data ? rankSymbols(query, symbols.data, ingestedSet) : []),
    [query, symbols.data, ingestedSet],
  );
  const commandMode = query.trimStart().startsWith(">");
  const commands = commandMode ? matchingCommands(query) : [];
  const question = query.trim();
  const offerQuestion = !commandMode && question.length > 0 && (question.includes(" ") || question.endsWith("?"));
  const itemCount = commandMode ? commands.length : matches.length + Number(offerQuestion);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || hasActiveDialog()) return;
      const typing = isTypingTarget(event.target);
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        inputRef.current?.focus();
        inputRef.current?.select();
      } else if (event.key === "/" && !typing) {
        event.preventDefault();
        inputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const pick = (match: SymbolMatch) => {
    setTicker(match.ticker);
    setQuery("");
    setOpen(false);
    inputRef.current?.blur();
  };

  const runCommand = (command: WorkspaceCommand) => {
    setQuery(""); setOpen(false); inputRef.current?.blur(); command.run();
  };
  const askQuestion = () => {
    setQuery(""); setOpen(false); inputRef.current?.blur(); showWorkbench("ask");
    void useChatStore.getState().ask(question, { ticker: useAppStore.getState().ticker });
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((index) => Math.min(index + 1, Math.max(itemCount - 1, 0)));
      setOpen(true);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((index) => Math.max(index - 1, 0));
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (commandMode) { if (commands[active]) runCommand(commands[active]); return; }
      if (offerQuestion && active >= matches.length) { askQuestion(); return; }
      if (!matches.length) return;
      if (topIsConfident(matches) || open) pick(matches[Math.min(active, matches.length - 1)]);
    } else if (event.key === "Escape") {
      setOpen(false);
      inputRef.current?.blur();
    }
  };

  const showList = open && query.trim().length > 0;
  const selectedId = commandMode ? commands[active] && `${listId}-command-${active}` :
    matches[active] ? `${listId}-opt-${matches[active].ticker}` : offerQuestion ? `${listId}-ask` : undefined;

  useEffect(() => {
    if (showList && selectedId) document.getElementById(selectedId)?.scrollIntoView?.({ block: "nearest" });
  }, [showList, selectedId]);

  return (
    <div className="cmd" onBlurCapture={(event) => {
      // Keep results open while keyboard focus moves into a Watch control.
      // Leaving this search replaces the previous delayed input-only dismissal.
      if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOpen(false);
    }}>
      <span className="lens" aria-hidden="true">⌕</span>
      <label htmlFor={`${listId}-input`} className="sr-only">Search companies by ticker or name</label>
      <input
        id={`${listId}-input`}
        ref={inputRef}
        type="text"
        autoComplete="off"
        spellCheck={false}
        placeholder="Company, question, or > command"
        role="combobox"
        aria-expanded={showList}
        aria-controls={`${listId}-list`}
        aria-autocomplete="list"
        aria-activedescendant={showList ? selectedId : undefined}
        value={query}
        onFocus={() => { setFocused(true); setOpen(true); }}
        onChange={(event) => { setQuery(event.target.value); setActive(0); setOpen(true); }}
        onKeyDown={onKeyDown}
      />
      <span className="kbd" aria-hidden="true">⌘K</span>
      {showList && (
        <ul id={`${listId}-list`} className="menu" role="listbox" aria-label={commandMode ? "Workspace commands" : "Matching companies"}>
          {commands.map((command, index) => <li key={command.key} id={`${listId}-command-${index}`} role="option" aria-selected={active === index}
            onMouseDown={(event) => { event.preventDefault(); runCommand(command); }} onMouseEnter={() => setActive(index)}><span className="t">&gt;</span><span className="n">{command.label}</span></li>)}
          {!commandMode && matches.map((match, index) => (
            <li
              key={match.ticker}
              id={`${listId}-opt-${match.ticker}`}
              role="option"
              aria-selected={index === active}
              onMouseDown={(event) => { event.preventDefault(); pick(match); }}
              onMouseEnter={() => setActive(index)}
            >
              <span className="t">{match.ticker}</span>
              <span className="n">{match.name}</span>
              <span className={`tag ${match.ingested ? "" : "off"}`}>{match.ingested ? "indexed" : "not indexed"}</span>
              {watchlist.includes(match.ticker) ? (
                <span className="tag off">watching</span>
              ) : (
                <button type="button" className="watch" onMouseDown={(event) => { event.preventDefault(); event.stopPropagation(); }}
                  onClick={(event) => { event.stopPropagation(); watch(match.ticker); inputRef.current?.focus(); }}>
                  Watch
                </button>
              )}
            </li>
          ))}
          {offerQuestion && <li id={`${listId}-ask`} role="option" aria-selected={active === matches.length}
            onMouseEnter={() => setActive(matches.length)} onMouseDown={(event) => { event.preventDefault(); askQuestion(); }}><span className="t">Ask</span><span className="n">{question}</span><span className="tag">Uses a question</span></li>}
          {!itemCount && <li className="hint">{commandMode ? "No command matches." : "No company matches. Use > to find tools."}</li>}
          {!commandMode && symbols.isLoading && <li className="hint">Loading the EDGAR directory…</li>}
          {itemCount > 0 && (
            <li className="hint" aria-hidden="true">
              <span><span className="kbd">↑↓</span> move</span>
              <span><span className="kbd">Enter</span> open</span>
              <span><span className="kbd">Esc</span> close</span>
              <span><span className="kbd">&gt;</span> commands</span>
            </li>
          )}
        </ul>
      )}
      <div className="sr-only" role="status" aria-live="polite">
        {showList ? `${itemCount} ${commandMode ? "matching commands" : "results"}` : ""}
      </div>
    </div>
  );
}
