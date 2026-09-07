import { useState } from "react";

export const GRID_COMPANY_LIMIT = 5;

export function GridCompanyPicker({ symbols, selected, onApply, onCancel }: {
  symbols: string[]; selected: string[]; onApply: (symbols: string[]) => void; onCancel: () => void;
}) {
  const [draft, setDraft] = useState(selected);
  // A watchlist can change in another pane while this form is open. Removed
  // companies must not remain selected or occupy one of the five places.
  const included = symbols.filter((symbol) => draft.includes(symbol));
  return <form className="grid-picker" aria-label="Choose Grid companies" onSubmit={(event) => {
    event.preventDefault(); onApply(included);
  }}>
    <fieldset><legend>Choose up to {GRID_COMPANY_LIMIT} watched companies</legend>
      <p id="grid-selection-help">Your watchlist stays the same. Apply your choices to load the comparison.</p>
      <div className="grid-picker-options">{symbols.map((symbol) => {
        const checked = included.includes(symbol);
        return <label key={symbol}><input type="checkbox" checked={checked}
          aria-label={`Include ${symbol}`} aria-describedby="grid-selection-help"
          disabled={!checked && included.length >= GRID_COMPANY_LIMIT}
          onChange={() => setDraft(checked ? included.filter((value) => value !== symbol) : [...included, symbol])} />
          <span className="mono">{symbol}</span></label>;
      })}</div>
    </fieldset>
    <p className="grid-note" role="status">{included.length} of {GRID_COMPANY_LIMIT} selected{included.length === GRID_COMPANY_LIMIT ? ". Remove one to choose another company." : "."}</p>
    <div className="grid-picker-actions"><button type="submit">Apply comparison</button>
      <button type="button" onClick={() => setDraft([])}>Clear selection</button>
      <button type="button" onClick={onCancel}>Cancel</button></div>
  </form>;
}
