import { useId, useRef, useState } from "react";
import { normalizeCitation } from "./citations";
import { openIndexedPin, savedPinEvidence } from "./pinNavigation";
import { useResearchStore } from "./store";
import "./saved-pin-index.css";
import { useAppStore } from "../../state/store";
import { PreferenceStorageNotice } from "../settings/PreferenceStorageNotice";

const PAGE_SIZE = 10;

export function SavedPinIndex() {
  const { pins, storageError, removePin, retryPersistence } = useResearchStore();
  const settingsOpen = useAppStore((state) => state.settingsOpen);
  const [company, setCompany] = useState("");
  const [page, setPage] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const filterId = useId();
  const companies = [...new Set(pins.map((pin) => pin.ticker))].sort();
  const matching = pins.filter((pin) => !company || pin.ticker === company)
    .sort((left, right) => Date.parse(right.savedAt) - Date.parse(left.savedAt) || left.id.localeCompare(right.id));
  const pages = Math.max(1, Math.ceil(matching.length / PAGE_SIZE));
  const currentPage = Math.min(page, pages - 1);
  const shown = matching.slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE);
  const changePage = (next: number) => { setPage(next); heading.current?.focus(); };

  return <section className="saved-pin-index sec" aria-label="Saved pins across companies">
    <h2 ref={heading} tabIndex={-1}>Pins <span className="badge">{pins.length}</span></h2>
    <p className="saved-pin-index-note">Saved sources from every company in this browser. Opening evidence keeps your current company.</p>
    {!settingsOpen && <PreferenceStorageNotice />}
    {storageError && <div className="saved-pin-storage" role="alert"><p>{storageError}</p><button type="button" onClick={retryPersistence}>Retry saving research</button></div>}
    {notice && <p role="status">{notice}</p>}
    {pins.length > 0 && <label className="saved-pin-filter" htmlFor={filterId}>Pins by company<select id={filterId} value={company} onChange={(event) => { setCompany(event.target.value); setPage(0); setNotice(null); }}>
      <option value="">All companies</option>
      {company && !companies.includes(company) && <option value={company}>{company} · no pins</option>}
      {companies.map((ticker) => <option key={ticker} value={ticker}>{ticker} · {pins.filter((pin) => pin.ticker === ticker).length}</option>)}
    </select></label>}
    {!shown.length && <p className="saved-pin-empty">{pins.length ? `No saved pins for ${company}. Choose another company above.` : "Pin a sentence, figure or source to find it here, even after changing companies."}</p>}
    {shown.map((pin) => {
      const source = normalizeCitation(pin.bundle.citations.find((citation) => String(citation.n) === pin.rootId));
      const title = source?.header || source?.metric || "Saved source details unavailable";
      const excerpt = source?.evidence_span?.text || source?.snippet;
      const canOpen = Boolean(savedPinEvidence(pin));
      return <article key={pin.id} aria-label={`${pin.ticker} saved pin ${title}`} className="saved-pin-summary">
        <div className="saved-pin-context"><strong>{pin.ticker}</strong><span>{pin.bundle.is_synthetic ? "Synthetic demo" : "Filing snapshot"}</span></div>
        <h3>{title}</h3>
        <p className="saved-pin-identity">{[source?.form, source?.accession, source?.section].filter(Boolean).join(" · ") || `Source ${pin.rootId}`}</p>
        {excerpt && <p className="saved-pin-preview">{excerpt.length > 240 ? `${excerpt.slice(0, 240)}…` : excerpt}</p>}
        <p className="saved-pin-date">Saved <time dateTime={pin.savedAt}>{pin.savedAt.slice(0, 10)}</time></p>
        {!canOpen && <p className="saved-pin-empty">Missing or conflicting source details. The retained snapshot is available in company notes.</p>}
        <div className="saved-pin-actions">
          <button type="button" disabled={!canOpen} onClick={() => setNotice(openIndexedPin(pin.id, "evidence"))}>Open saved source</button>
          <button type="button" onClick={() => setNotice(openIndexedPin(pin.id, "notes"))}>Open {pin.ticker} notes</button>
          <button type="button" aria-label={`Remove ${pin.ticker} pin ${title}`} onClick={() => { removePin(pin.id); setNotice(`${pin.ticker} pin removed from this view. Any saving problem is shown above.`); heading.current?.focus(); }}>Remove pin</button>
        </div>
      </article>;
    })}
    {matching.length > PAGE_SIZE && <nav className="saved-pin-pages" aria-label="Saved pin pages">
      <button type="button" disabled={currentPage === 0} onClick={() => changePage(currentPage - 1)}>Previous pins</button>
      <span>Page {currentPage + 1} of {pages}</span>
      <button type="button" disabled={currentPage + 1 >= pages} onClick={() => changePage(currentPage + 1)}>Next pins</button>
    </nav>}
  </section>;
}
