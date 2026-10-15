// The command line and its palette: an ARIA combobox over the strict grammar
// (D3). Suggestions come from the symbol directory and the terminal's
// vocabulary; a refused command keeps the typed text and changes nothing.
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from "react";

import { useIngested, useSymbols } from "../api/queries";
import { completeWith, makeDirectory, parseCommand, resolveEnter, suggest, SECTION_TITLE, type Suggestion, type SuggestionKind } from "./parser";
import { useTerminalStore } from "./store";

const ICON_PATHS: Record<SuggestionKind, ReactNode> = {
  issuer: <><rect x="2.5" y="1.5" width="7" height="9" rx="1" /><path d="M4.5 4h.01M7.5 4h.01M4.5 6.2h.01M7.5 6.2h.01M5.2 10.5V8.6h1.6v1.9" /></>,
  function: <><rect x="1.5" y="1.5" width="9" height="9" rx="1.6" /><path d="M1.5 4.6h9M4.6 4.6v5.9" /></>,
  option: <><path d="M1.8 3.6h8.4M1.8 8.4h8.4" /><circle cx="4.4" cy="3.6" r="1.3" fill="currentColor" /><circle cx="7.6" cy="8.4" r="1.3" fill="currentColor" /></>,
  page: <><rect x="1.5" y="3.2" width="9" height="7.3" rx="1.4" /><path d="M3.4 1.5h5.2" /></>,
  command: <path d="M2.4 3.4 5 6 2.4 8.6M6.2 8.6h3.4" />,
};

interface Message { id: number; ok: boolean; text: string }

export function CommandBar({ inputRef }: { inputRef: RefObject<HTMLInputElement | null> }) {
  const [value, setValue] = useState("");
  const [open, setOpen] = useState(false);
  const [selected, setSelected] = useState(0);
  const [moved, setMoved] = useState(false);
  const [message, setMessage] = useState<Message | null>(null);
  const historyIndex = useRef(-1);
  const blurTimer = useRef<number | undefined>(undefined);
  const listId = useId();
  const symbols = useSymbols(true);
  const ingested = useIngested();
  const directory = useMemo(() => makeDirectory(symbols.data, ingested.data), [symbols.data, ingested.data]);
  const rows = useMemo(() => (open ? suggest(value, directory) : []), [open, value, directory]);
  const expanded = open && rows.length > 0;
  const runCommand = useTerminalStore((state) => state.runCommand);

  useEffect(() => {
    if (!message) return;
    const timer = window.setTimeout(() => setMessage(null), message.ok ? 2600 : 7000);
    return () => window.clearTimeout(timer);
  }, [message]);
  useEffect(() => () => window.clearTimeout(blurTimer.current), []);

  const say = (ok: boolean, text: string) => setMessage({ id: Date.now(), ok, text });
  const close = () => { setOpen(false); setSelected(0); setMoved(false); };

  const complete = (row: Suggestion) => {
    setValue(completeWith(value, row, true));
    close();
    inputRef.current?.focus();
  };

  const run = (text: string) => {
    if (!text.trim()) return;
    const parsed = parseCommand(text, directory);
    if (!parsed.ok) {
      // The typed text stays so it can be corrected.
      setValue(text);
      close();
      say(false, parsed.message);
      return;
    }
    const outcome = runCommand(parsed.command, directory.ingested);
    historyIndex.current = -1;
    setValue("");
    close();
    say(outcome.ok, outcome.text);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      if (expanded) {
        setSelected((selected + step + rows.length) % rows.length);
        setMoved(true);
        return;
      }
      const history = useTerminalStore.getState().history;
      if (!history.length) return;
      historyIndex.current = Math.max(-1, Math.min(history.length - 1, historyIndex.current + (step === -1 ? 1 : -1)));
      setValue(historyIndex.current < 0 ? "" : history[historyIndex.current]);
      return;
    }
    if (event.key === "Tab" && expanded && !event.shiftKey) {
      event.preventDefault();
      complete(rows[selected] ?? rows[0]);
      return;
    }
    if (event.key === "Enter") {
      event.preventDefault();
      run(expanded ? resolveEnter(value, rows, selected, moved, directory) : value.trim());
      return;
    }
    if (event.key === "Escape") {
      // Handled here so the terminal's double-Esc close never sees it.
      event.preventDefault();
      event.stopPropagation();
      if (expanded || message) { close(); setMessage(null); }
      else event.currentTarget.blur();
    }
  };

  let lastKind: SuggestionKind | null = null;
  const activeId = expanded ? `${listId}-opt-${selected}` : undefined;

  return (
    <div className="tm-cmd">
      <span className="tm-cmd-prompt" aria-hidden="true">
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round"><circle cx="7" cy="7" r="4.6" /><path d="m10.5 10.5 3 3" /></svg>
      </span>
      <input
        ref={inputRef}
        className="tm-cmd-input"
        value={value}
        autoComplete="off"
        spellCheck={false}
        placeholder="Ticker and function, e.g. AAPL DES · FA Q ADJ · MSFT G 1Y"
        aria-label="Command line"
        role="combobox"
        aria-autocomplete="list"
        aria-controls={listId}
        aria-expanded={expanded}
        aria-activedescendant={activeId}
        onChange={(event) => {
          setValue(event.target.value);
          setOpen(true);
          setSelected(0);
          setMoved(false);
          setMessage(null);
          historyIndex.current = -1;
        }}
        onKeyDown={onKeyDown}
        onFocus={() => window.clearTimeout(blurTimer.current)}
        onBlur={() => { blurTimer.current = window.setTimeout(close, 120); }}
      />
      <kbd className="tm-kbd" title="Press ` or / anywhere to focus the command line">/</kbd>
      <ul id={listId} className="tm-cmd-list" role="listbox" aria-label="Suggestions" hidden={!expanded}>
        {rows.flatMap((row, index) => {
          const items: ReactNode[] = [];
          if (row.kind !== lastKind) items.push(<li key={`sec-${row.kind}-${index}`} className="tm-sec" role="presentation">{SECTION_TITLE[row.kind]}</li>);
          lastKind = row.kind;
          items.push(
            <li
              key={`${row.kind}-${row.key}`}
              id={`${listId}-opt-${index}`}
              role="option"
              aria-selected={index === selected}
              onMouseDown={(event) => { event.preventDefault(); complete(row); }}
            >
              <span className="tm-ic" aria-hidden="true"><svg viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round">{ICON_PATHS[row.kind]}</svg></span>
              <span className="tm-k">{row.key}</span>
              <span className="tm-d">{row.description}</span>
              <span className="tm-kind">{row.detail}</span>
            </li>,
          );
          return items;
        })}
        <li className="tm-foot" role="presentation"><span><kbd className="tm-kbd">↑</kbd> <kbd className="tm-kbd">↓</kbd> move</span><span><kbd className="tm-kbd">Tab</kbd> complete</span><span><kbd className="tm-kbd">↵</kbd> run</span><span><kbd className="tm-kbd">Esc</kbd> close</span></li>
      </ul>
      {message && (
        <div key={message.id} className={`tm-cmd-msg${message.ok ? " ok" : ""}`} role={message.ok ? "status" : "alert"}>{message.text}</div>
      )}
    </div>
  );
}
