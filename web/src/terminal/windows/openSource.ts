// Opening a source inside the terminal. The reader is single-instance (D8):
// CF hosts the existing document reader bound to the documents store, so
// anything that sets that target and opens or focuses CF shows the passage.
//
// openCitationInTerminal(citation) is the entry point the AI dock (S3.4) calls
// for a citation chip. openTargetInTerminal(target) is the same for a filing
// target built elsewhere (a feed row, a chart marker, a statement cell).
// Importing this module also routes the classic openDocument() calls made by
// hosted feature components (calendar exhibits, change cards, the reader's own
// links) to CF, because the classic tabs are not mounted at /terminal.
import type { Citation } from "../../api/answers";
import { documentTargetForCitation } from "../../features/documents/fromCitation";
import { setDocumentOpener, useDocumentStore, type DocumentTarget } from "../../features/documents/state";
import type { GroupId } from "../catalog";
import { useTerminalStore } from "../store";
import { sameIssuer } from "./waKit";

export interface OpenSourceResult {
  /** CF is open and focused on the target. */
  ok: boolean;
  /** The CF window's uid (null when it could not open). */
  uid: string | null;
  /** The link group CF now follows. */
  link: GroupId | null;
  /** The issuer CF was pinned to, when the group showed another issuer. */
  pinned: string | null;
  /** Why nothing was opened (no readable passage, or no room on the page). */
  reason: string | null;
}

const NOT_READABLE = "This citation has no readable filing passage (no ticker and accession, or a raw filing extract). Nothing was opened.";

/** Show the reader in CF for this target: the focused window's link group,
 *  pinned to the target's issuer when that group shows another issuer. */
function showInCf(target: DocumentTarget): OpenSourceResult {
  const terminal = useTerminalStore.getState();
  const layout = terminal.pages[terminal.page];
  const focused = layout.wins.find((win) => win.uid === layout.focus) ?? null;
  const link: GroupId = focused?.link ?? "red";
  const pin = sameIssuer(terminal.groups[link], target.ticker) ? null : target.ticker.toUpperCase();
  // CF shows the reader view, whatever view it was left on.
  const opened = terminal.openFunction("CF", { link, pin, from: focused?.uid ?? null, st: { view: "reader" } });
  if (!opened.ok) return { ok: false, uid: null, link: null, pinned: null, reason: "CF could not open on this page. Close or shrink a window and try again." };
  return { ok: true, uid: opened.uid, link, pinned: pin, reason: null };
}

/** Set the single reader target, then open or focus CF on it. */
export function openTargetInTerminal(target: DocumentTarget): OpenSourceResult {
  useDocumentStore.getState().setTarget(target);
  return showInCf(target);
}

/**
 * Open a citation's exact passage in CF. Converts the citation with the
 * classic `documentTargetForCitation` (ticker, accession, Item, document,
 * chunk, reader block and validated sentence selection), sets the documents
 * target and opens or focuses CF in the focused window's link group, pinned
 * to the cited issuer if the group shows another issuer. The reader then
 * scrolls the cited block into view and marks the server's focus text for
 * that chunk. Returns `ok: false` with a reason, and changes nothing, when the
 * citation has no readable passage.
 */
export function openCitationInTerminal(citation: Citation): OpenSourceResult {
  const target = documentTargetForCitation(citation);
  if (!target) return { ok: false, uid: null, link: null, pinned: null, reason: NOT_READABLE };
  return openTargetInTerminal(target);
}

// Hosted classic components call openDocument(); at /terminal that opens CF.
// The target is already set by openDocument before the opener runs.
setDocumentOpener((target) => {
  showInCf(target);
});
