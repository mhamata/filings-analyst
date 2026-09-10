import { useEffect } from "react";
import type { DocumentOut } from "./models";
import { useDocumentFind } from "./queries";
import { emptyDocumentFind, useDocumentFindStore, useDocumentStore, type DocumentTarget } from "./state";

export function documentFindKey(data: DocumentOut): string {
  return JSON.stringify([data.is_synthetic, data.filing.ticker, data.filing.accession, data.filing.document_id, data.selected_section]);
}

export function ReaderFind({ data, target, reloadSource }: { data: DocumentOut; target: DocumentTarget; reloadSource: () => Promise<unknown> }) {
  const key = documentFindKey(data);
  const state = useDocumentFindStore((store) => store.searches[key] ?? emptyDocumentFind);
  const update = useDocumentFindStore((store) => store.update);
  const exact: DocumentTarget = { ticker: data.filing.ticker, accession: data.filing.accession, documentId: data.filing.document_id, item: data.selected_section };
  const query = useDocumentFind(exact, state.text.trim() === state.query ? state.query : "", state.match);
  const result = query.data;
  const current = Boolean(state.query && state.text.trim() === state.query && !query.isError && !query.isFetching &&
    result?.query === state.query && result.requested_match === state.match &&
    result.is_synthetic === data.is_synthetic && result.filing.ticker === data.filing.ticker &&
    result.filing.accession === data.filing.accession && result.filing.document_id === data.filing.document_id &&
    result.selected_section === data.selected_section);
  const match = current ? result?.match : null;
  const unavailable = query.isError || (current && result?.availability === "unavailable");
  const missingAnchor = Boolean(match && data.offset === match.page_offset && !data.blocks.some((block) => block.id === match.block_id));

  useEffect(() => {
    if (!current || unavailable || missingAnchor || !match || state.appliedNavigation === state.navigation) return;
    // A late response may finish after a new source, query or placement change.
    // Only the still-mounted source and the exact pending navigation may move it.
    if (state.originTarget !== target || useDocumentStore.getState().target !== target || useDocumentFindStore.getState().searches[key] !== state) return;
    update(key, { appliedNavigation: state.navigation });
    useDocumentStore.getState().setTarget({ ...exact, offset: match.page_offset, blockId: match.block_id });
  }, [current, unavailable, missingAnchor, match, state, key, target, update]);

  const navigate = (index: number) => update(key, { match: index, navigation: state.navigation + 1, originTarget: target });
  const count = current && !unavailable ? result!.total_matches : null;
  const refresh = () => {
    update(key, { navigation: state.navigation + 1, originTarget: target });
    void query.refetch();
  };
  return <div className="document-find">
    <form className="document-controls" aria-label="Find within Item" onSubmit={(event) => {
      event.preventDefault();
      update(key, { query: state.text.trim(), match: 0, navigation: state.navigation + 1, originTarget: target });
      // Repeating the same search must actually refresh its cached result.
      if (state.text.trim() === state.query && state.match === 0) void query.refetch();
    }}>
      <label>Find in selected Item<input type="search" maxLength={300} value={state.text} onChange={(event) => update(key, { text: event.target.value, appliedNavigation: state.navigation })} /></label>
      <button type="submit" disabled={!state.text.trim()}>Find</button>
      <button type="button" disabled={!current || unavailable || missingAnchor || !count || state.match <= 0} onClick={() => navigate(state.match - 1)}>Previous match</button>
      <button type="button" disabled={!current || unavailable || missingAnchor || !count || state.match + 1 >= count} onClick={() => navigate(state.match + 1)}>Next match</button>
      <span role="status">{unavailable ? "Find unavailable" : !state.query || state.text.trim() !== state.query ? `${data.total_blocks} blocks in selected Item` : query.isLoading || query.isFetching ? "Finding matching blocks…" : count !== null ? `${count} matching blocks${match ? ` · Match ${match.index + 1} of ${count}` : ""}` : "Find result does not match this source. Search again."}</span>
    </form>
    {(data.coverage.kind === "indexed_passages" || (current && result?.coverage?.kind === "indexed_passages")) && <p className="source-note">Find searches the available indexed passages in this Item. Unindexed text is not included; repeated passages may count as separate blocks.</p>}
    {current && result?.search_truncated && <p role="alert">{result.message}</p>}
    {unavailable && <p role="alert">{query.error instanceof Error ? query.error.message : result?.message || "The selected Item could not be searched."} <button onClick={refresh}>Retry find</button></p>}
    {missingAnchor && <p role="alert">The matching block changed in the available source. <button onClick={async () => {
      await reloadSource();
      if (useDocumentStore.getState().target === target && useDocumentFindStore.getState().searches[key] === state) refresh();
    }}>Reload source and find</button></p>}
    {current && count !== null && count > 0 && !match && <p role="alert">This match is no longer available. Search again to reload matching blocks.</p>}
  </div>;
}
