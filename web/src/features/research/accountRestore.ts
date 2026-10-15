// D7.6 restore from account, for any number of investigations.
//
// The listing follows GET /api/work/records?kind=investigation_version until
// its cursor is exhausted (with a safety cap), and the version-1 envelope is
// requested in batches that respect the server's `ids` limits. Several batch
// envelopes are each checked by the unchanged strict parser, then joined into
// one version-1 envelope text that the panel parses, previews and restores on
// the existing path. A single batch is passed through byte for byte.
import { fetchInvestigationEnvelope, listRecords } from "../../api/work";
import {
  INVESTIGATION_BACKUP_LIMIT, INVESTIGATION_BACKUP_RECORD_LIMIT, parseInvestigationBackup,
  type InvestigationBackup, type InvestigationBackupRecord,
} from "./investigationTransfer";

/** Saved updates read from the listing before it stops. */
export const ACCOUNT_LISTING_RECORD_CAP = 10_000;
/** `MAX_EXPORT_INVESTIGATIONS` in api/routes/work.py. */
export const EXPORT_IDS_PER_REQUEST = 50;
/** The `ids` query's `max_length` in api/routes/work.py. */
export const EXPORT_IDS_MAX_CHARS = 8_200;
const LISTING_PAGE = 200;
// Room for the joined envelope's own fields and warnings.
const ENVELOPE_OVERHEAD_BYTES = 8_192;

export interface AccountInvestigationIds {
  /** Investigation (lineage) ids, newest saved update first. */
  ids: string[];
  /** True when the listing stopped at the cap with more updates left. */
  capped: boolean;
}

/** Every investigation id in the account, following the listing cursor. */
export async function listAccountInvestigationIds(cap = ACCOUNT_LISTING_RECORD_CAP): Promise<AccountInvestigationIds> {
  const ids = new Set<string>();
  const cursors = new Set<string>();
  let cursor: string | undefined;
  let seen = 0;
  for (;;) {
    const page = await listRecords({ kind: "investigation_version", limit: Math.min(LISTING_PAGE, cap - seen), ...(cursor ? { cursor } : {}) });
    seen += page.records.length;
    for (const meta of page.records) if (meta.lineage_id) ids.add(meta.lineage_id);
    if (!page.next_cursor) return { ids: [...ids], capped: false };
    if (seen >= cap) return { ids: [...ids], capped: true };
    // A repeated cursor would loop forever; treat it as a failed read.
    if (cursors.has(page.next_cursor) || !page.records.length) throw new Error("The research account listing did not advance. Existing research remains unchanged; retry later.");
    cursors.add(page.next_cursor);
    cursor = page.next_cursor;
  }
}

/** Ids split so each request stays within the server's count and length limits. */
export function exportIdBatches(ids: string[], perRequest = EXPORT_IDS_PER_REQUEST, maxChars = EXPORT_IDS_MAX_CHARS): string[][] {
  const batches: string[][] = [];
  let current: string[] = [];
  let length = 0;
  for (const id of ids) {
    if (current.length && (current.length >= perRequest || length + 1 + id.length > maxChars)) {
      batches.push(current); current = []; length = 0;
    }
    length += current.length ? id.length + 1 : id.length;
    current.push(id);
  }
  if (current.length) batches.push(current);
  return batches;
}

export interface AccountEnvelope {
  /** Version-1 envelope text for `parseInvestigationBackup`. */
  text: string;
  /** Investigations whose updates are in `text`. */
  loaded: number;
  /** Investigations left out because the recovery limits were reached. */
  omitted: number;
  requests: number;
}

const byteLength = (text: string) => new TextEncoder().encode(text).byteLength;

/** The account's envelope for `ids`, requested in batches and joined when needed. */
export async function readAccountEnvelope(ids: string[], fetchBatch: (batch: string[]) => Promise<string> = fetchInvestigationEnvelope): Promise<AccountEnvelope> {
  const batches = exportIdBatches(ids);
  if (batches.length <= 1) return { text: await fetchBatch(ids), loaded: ids.length, omitted: 0, requests: 1 };
  const records: InvestigationBackupRecord[] = [];
  const warnings: string[] = [];
  let bytes = ENVELOPE_OVERHEAD_BYTES;
  let loaded = 0;
  let requests = 0;
  for (const batch of batches) {
    requests += 1;
    // Each batch passes the same strict parser as a backup file.
    const part = parseInvestigationBackup(await fetchBatch(batch));
    const partBytes = part.records.reduce((sum, item) => sum + byteLength(JSON.stringify(item)) + 1, 0);
    if (records.length + part.records.length > INVESTIGATION_BACKUP_RECORD_LIMIT || bytes + partBytes > INVESTIGATION_BACKUP_LIMIT) {
      if (!records.length) throw new Error("The account copy exceeds the 25 MB recovery limit. Existing research remains unchanged.");
      break;
    }
    records.push(...part.records); bytes += partBytes; loaded += batch.length;
    for (const warning of part.warnings) if (!warnings.includes(warning)) warnings.push(warning);
  }
  const joined: InvestigationBackup = { format: "filings-analyst-investigations", schemaVersion: 1, id: `backup-${crypto.randomUUID()}`,
    createdAt: new Date().toISOString(), scope: "selected-investigations", records, warnings: warnings.slice(0, 100) };
  return { text: JSON.stringify(joined), loaded, omitted: ids.length - loaded, requests };
}

/** What the panel says about a capped or shortened account read, if anything. */
export function accountRestoreNotice(listing: AccountInvestigationIds, envelope: AccountEnvelope): string | null {
  const notes: string[] = [];
  if (listing.capped) notes.push(`The account listing stopped at its safety cap of ${ACCOUNT_LISTING_RECORD_CAP.toLocaleString("en-US")} saved updates, so older investigations were not read. Restore them from a backup file.`);
  if (envelope.omitted) notes.push(`${envelope.omitted.toLocaleString("en-US")} of ${(envelope.loaded + envelope.omitted).toLocaleString("en-US")} investigations did not fit the 25 MB, 10,000-update recovery limit and were not loaded. Restore the loaded ones first, then restore the rest from a backup file.`);
  return notes.length ? notes.join(" ") : null;
}
