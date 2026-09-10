import type { InvestigationContent } from "./investigationModels";
import type { EconomicSnapshot } from "./economicSnapshot";

/** Both direct attachments and calendar publications contribute original files.
 * Never let a calendar comparison disappear from backup scope accounting. */
export function economicSnapshotsInContent(content: InvestigationContent): EconomicSnapshot[] {
  const snapshots = content.attachments.map((attachment) => attachment.snapshot);
  const publications = (content.calendarPreparations ?? []).flatMap((preparation) => preparation.publications.map((publication) => publication.snapshot));
  return [...snapshots, ...publications].flatMap((snapshot) => snapshot.kind === "economic" ? [snapshot.economic] : []);
}
export function hasEconomicOriginalReferences(content: InvestigationContent): boolean {
  return economicSnapshotsInContent(content).some((snapshot) => Boolean(snapshot.release.original_sources));
}
export const ECONOMIC_RESEARCH_ONLY_WARNING = "Research-only backup: original economic source files and their extracted views are not included. Source references and saved readings remain intact. Recovering this file does not establish that the originals are available in this browser.";
