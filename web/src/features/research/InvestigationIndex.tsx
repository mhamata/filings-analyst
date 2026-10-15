import { useMemo, useState } from "react";
import { useInvestigationStore } from "./investigationStore";
import { searchInvestigations } from "./investigationSearch";
import { openInvestigation } from "./investigationNavigation";
import { InvestigationTransfer } from "./InvestigationTransferPanel";
import { AccountPanel } from "../account/AccountPanel";
import { TeamSpaces } from "../spaces/TeamSpaces";
import { EconomicSourceSaveRecoveryPanel } from "./EconomicSourceSaveRecoveryPanel";
import "./investigation-index.css";

const PAGE_SIZE = 8;

/** The research account (D7.1). It contacts the server only once opened, so
 * the backup and restore tools beside it stay free of network requests. */
function AccountSection() {
  const [open, setOpen] = useState(false);
  return <details className="investigation-transfer" onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary>Research account</summary>
    {open && <AccountPanel />}
  </details>;
}

/** Team spaces (D9.10) beside the account; like the account, it contacts the
 * server only once opened. */
function TeamSpacesSection() {
  const [open, setOpen] = useState(false);
  return <details className="investigation-transfer" onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary>Team spaces</summary>
    {open && <TeamSpaces heading="h3" />}
  </details>;
}

export function InvestigationIndex() {
  const { drafts, versions, persistence, issues, hydrate, retryPersistence } = useInvestigationStore();
  const [query, setQuery] = useState("");
  const [company, setCompany] = useState("");
  const [page, setPage] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const records = useMemo(() => [...Object.values(drafts), ...Object.values(versions)], [drafts, versions]);
  const companies = [...new Set(records.map((record) => record.ticker))].sort();
  const matching = useMemo(() => searchInvestigations(records, query, company), [records, query, company]);
  const pages = Math.max(1, Math.ceil(matching.length / PAGE_SIZE));
  const currentPage = Math.min(page, pages - 1);
  const shown = matching.slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE);
  const open = (id: string, kind: "draft" | "version") => {
    hydrate();
    const state = useInvestigationStore.getState();
    const record = kind === "draft" ? state.drafts[id] : state.versions[id];
    if (!record) { setNotice("This record is no longer readable. Saved records have not been replaced."); return; }
    openInvestigation(record.ticker, { investigationId: record.investigationId,
      ...(kind === "draft" ? { draftId: id, inspectDraft: true } : { versionId: id }) });
  };
  return <section className="investigation-index sec" aria-label="Investigations across companies">
    <h2>Investigations</h2>
    <p>Search questions, conclusions, saved answers and source text in this browser. Results open the exact draft or saved update.</p>
    <AccountSection />
    <TeamSpacesSection />
    <InvestigationTransfer />
    <EconomicSourceSaveRecoveryPanel />
    {issues.length > 0 && <div role="alert"><p>Some investigation records need attention. Search results may be incomplete.</p><button type="button" onClick={retryPersistence}>Retry investigation storage</button></div>}
    <label>Search investigations<input type="search" value={query} maxLength={300} onChange={(event) => { setQuery(event.target.value); setPage(0); }} /></label>
    <label>Investigations by company<select value={company} onChange={(event) => { setCompany(event.target.value); setPage(0); }}>
      <option value="">All companies</option>
      {company && !companies.includes(company) && <option value={company}>{company} · no records</option>}
      {companies.map((ticker) => <option key={ticker}>{ticker}</option>)}
    </select></label>
    <p role="status">{notice ?? `${matching.length} matching draft${matching.length === 1 ? " or update" : "s or updates"}`}</p>
    {!records.length && <p>Start an investigation in Company notes and pins to preserve a question and dated updates.</p>}
    {records.length > 0 && !matching.length && <p>No matching research. Try another term or company.</p>}
    {shown.map((hit) => <article key={hit.record.id} className="investigation-search-result">
      <h3>{hit.record.content.title || hit.record.content.question || "Untitled investigation"}</h3>
      <p>{hit.record.ticker} · {hit.kind === "draft" ? "Working draft" : `Saved update ${"generation" in hit.record ? hit.record.generation : ""}`} · <time dateTime={hit.timestamp}>{hit.timestamp.slice(0, 10)}</time>
        {persistence[hit.record.id] !== "saved" && ` · ${persistence[hit.record.id] === "unsaved" ? "Unsaved in this tab" : "Save status unavailable"}`}</p>
      <p>{hit.matchedField}: {hit.excerpt}</p>
      <button type="button" onClick={() => open(hit.record.id, hit.kind)}>Open {hit.kind === "draft" ? "this draft" : "this saved update"}</button>
    </article>)}
    {pages > 1 && <nav aria-label="Investigation search pages"><button type="button" disabled={currentPage === 0} onClick={() => setPage(currentPage - 1)}>Previous investigations</button>
      <span>Page {currentPage + 1} of {pages}</span><button type="button" disabled={currentPage + 1 >= pages} onClick={() => setPage(currentPage + 1)}>Next investigations</button></nav>}
  </section>;
}
