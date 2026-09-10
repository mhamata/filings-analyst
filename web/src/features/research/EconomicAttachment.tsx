import { EconomicReleaseDetail } from "../economic-releases/EconomicReleaseDetail";
import { releaseTime } from "../economic-releases/models";
import type { EconomicSnapshot } from "./economicSnapshot";
import { SourceLink } from "../documents/SourceLink";
import { EconomicOriginalSources, type EconomicOriginalAccess } from "./EconomicOriginalSources";

/** Read only the embedded vintage. Opening an investigation never requests
 * today's publisher response or replaces the facts available to its author. */
export function EconomicAttachment({ economic, originalSourceAccess }: { economic: EconomicSnapshot; originalSourceAccess?: EconomicOriginalAccess }) {
  const { release, provenance } = economic;
  return <div className="economic-investigation-snapshot">
    <p className="source-note">Economic publisher: {provenance.source}. This is economic context for your company question, separate from company filing evidence.</p>
    <p>{provenance.is_synthetic ? "Synthetic economic snapshot" : "Saved economic publisher snapshot"} · Captured <time dateTime={economic.savedAt}>{releaseTime(economic.savedAt)}</time></p>
    <p className="economic-capture-status">At capture: {release.is_latest_release ? "latest listed release in that response" : "an earlier listed release in that response"}. This does not establish which release is latest now.</p>
    <p className="source-note">Publisher links may now show newer content. The readings saved here remain the captured vintage.</p>
    <EconomicReleaseDetail release={release} label="Saved published economic release" />
    {/* Calendar publications and recovered versions reuse this retained view;
        original-file access stays explicit in every saved-research context. */}
    <EconomicOriginalSources release={release} originalSourceAccess={originalSourceAccess} />
    <details className="economic-release-provenance"><summary>Coverage when this snapshot was captured</summary>
      <p>Source status at capture: {provenance.availability}. Sources checked {releaseTime(provenance.checked_at)}.</p>
      <p>{provenance.message}</p><p>{provenance.coverage_note}</p>
      <SourceLink url={provenance.source_url} label="Publisher coverage source ↗" />
      {provenance.more_available && <p>Earlier releases existed beyond the captured response.</p>}
      {provenance.notes.length > 0 && <ul>{provenance.notes.map((note, index) => <li key={index}>{note}</li>)}</ul>}
      <p>These retained coverage statements describe the source check at capture; they are not a fresh availability check.</p>
    </details>
  </div>;
}
