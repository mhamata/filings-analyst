// The command bar's symbol search: a real combobox that ranks on every
// keystroke with the shared scorer, jumps on Enter only when the top match is
// confident, and offers to watch a company from the same row.
import { useEffect, useId, useMemo, useRef, useState } from "react";

import { useIngested, useSymbols } from "../../api/queries";
import { useAppStore } from "../../state/store";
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

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const typing = target && /INPUT|TEXTAREA|SELECT/.test(target.tagName);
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

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((index) => Math.min(index + 1, Math.max(matches.length - 1, 0)));
      setOpen(true);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((index) => Math.max(index - 1, 0));
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (!matches.length) return;
      if (topIsConfident(matches) || open) pick(matches[Math.min(active, matches.length - 1)]);
    } else if (event.key === "Escape") {
      setOpen(false);
      inputRef.current?.blur();
    }
  };

  const showList = open && query.trim().length > 0;

  return (
    <div className="cmd">
      <span className="lens" aria-hidden="true">⌕</span>
      <label htmlFor={`${listId}-input`} className="sr-only">Search companies by ticker or name</label>
      <input
        id={`${listId}-input`}
        ref={inputRef}
        type="text"
        autoComplete="off"
        spellCheck={false}
        placeholder="Ticker or company name"
        role="combobox"
        aria-expanded={showList}
        aria-controls={`${listId}-list`}
        aria-autocomplete="list"
        aria-activedescendant={showList && matches[active] ? `${listId}-opt-${matches[active].ticker}` : undefined}
        value={query}
        onFocus={() => { setFocused(true); setOpen(true); }}
        onBlur={() => setTimeout(() => setOpen(false), 120)}
        onChange={(event) => { setQuery(event.target.value); setActive(0); setOpen(true); }}
        onKeyDown={onKeyDown}
      />
      <span className="kbd" aria-hidden="true">⌘K</span>
      {showList && (
        <ul id={`${listId}-list`} className="menu" role="listbox" aria-label="Matching companies">
          {matches.map((match, index) => (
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
                <button type="button" className="watch" onMouseDown={(event) => { event.preventDefault(); event.stopPropagation(); watch(match.ticker); }}>
                  Watch
                </button>
              )}
            </li>
          ))}
          {!matches.length && symbols.data && <li className="hint">No company matches.</li>}
          {symbols.isLoading && <li className="hint">Loading the EDGAR directory…</li>}
          {matches.length > 0 && (
            <li className="hint" aria-hidden="true">
              <span><span className="kbd">↑↓</span> move</span>
              <span><span className="kbd">Enter</span> open</span>
              <span><span className="kbd">Esc</span> close</span>
            </li>
          )}
        </ul>
      )}
      <div className="sr-only" role="status" aria-live="polite">
        {showList ? `${matches.length} matching companies` : ""}
      </div>
    </div>
  );
}
