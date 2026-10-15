// Research-account mirror for browser-saved records (D7.6). The local save and
// its readback always come first and are never changed here: this layer reads
// the exact JSON string already stored in localStorage, sends that string as
// an immutable account record, and compares the server's SHA-256 with a
// WebCrypto SHA-256 of the same bytes. A failure only changes the account
// state shown; a retry sends the same bytes again and the server answers
// "existing" for an identical record.
import { create } from "zustand";

import { ApiError } from "../../api/client";
import { getRecord, saveRecord, sha256Hex, type RecordInput } from "../../api/work";
import { accountReady, ensureOwner } from "../account/ownerStore";
import { INVESTIGATION_VERSION_PREFIX, useInvestigationStore } from "./investigationStore";
import { ANSWER_PREFIX } from "./store";

/** verified: the account holds these exact bytes. unconfirmed: a save was
 * attempted but not confirmed. none: no account copy (or no linked account). */
export type AccountCopyState = "verified" | "unconfirmed" | "none" | "pending";
export interface AccountCopy { state: AccountCopyState; message: string; sha256?: string; checkedAt?: string }

interface AccountSyncState {
  copies: Record<string, AccountCopy>;
  setCopy: (recordId: string, copy: AccountCopy) => void;
}

export const useAccountSync = create<AccountSyncState>((set) => ({
  copies: {},
  setCopy: (recordId, copy) => set((state) => ({ copies: { ...state.copies, [recordId]: copy } })),
}));

export const ACCOUNT_TEXT = {
  verified: "Saved to your research account (verified)",
  unconfirmed: "Account copy not confirmed",
  none: "Not saved to an account",
  pending: "Saving to your research account…",
} as const;

const notLinked = "Not saved to an account. Link this device to a research account to keep a copy off this browser.";
const failed = "Account copy not confirmed. Your local save is unaffected; retry to send the same saved bytes again.";
const mismatch = "Account copy not confirmed: the account's fingerprint differs from this device's saved bytes. Your local save is unaffected.";

/** Read one stored value without throwing (storage can be unavailable). */
function readStored(key: string, storage: () => Storage): string | null {
  try { return storage().getItem(key); } catch { return null; }
}

/** Send one exact stored string and verify the account copy by SHA-256. */
export async function mirrorExact(input: RecordInput): Promise<AccountCopy> {
  const owner = await ensureOwner();
  if (!accountReady(owner)) return { state: "none", message: notLinked };
  try {
    const [saved, local] = await Promise.all([saveRecord(input), sha256Hex(input.body)]);
    const checkedAt = new Date().toISOString();
    if (saved.record_id !== input.record_id || saved.sha256 !== local) return { state: "unconfirmed", message: mismatch, checkedAt };
    return { state: "verified", message: `${ACCOUNT_TEXT.verified} · SHA-256 ${local.slice(0, 12)}…`, sha256: local, checkedAt };
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return { state: "none", message: notLinked };
    if (error instanceof ApiError && error.status === 409) {
      return { state: "unconfirmed", message: "Account copy not confirmed: the account already holds different content under this record's identity. Neither copy was overwritten." };
    }
    return { state: "unconfirmed", message: failed };
  }
}

/** Compare an existing account copy with the local bytes (no write). */
export async function checkExact(recordId: string, body: string): Promise<AccountCopy> {
  const owner = await ensureOwner();
  if (!accountReady(owner)) return { state: "none", message: notLinked };
  try {
    const [stored, local] = await Promise.all([getRecord(recordId), sha256Hex(body)]);
    if (stored.sha256 === local && stored.body === body) return { state: "verified", message: `${ACCOUNT_TEXT.verified} · SHA-256 ${local.slice(0, 12)}…`, sha256: local, checkedAt: new Date().toISOString() };
    return { state: "unconfirmed", message: mismatch };
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return { state: "none", message: "Not saved to an account yet." };
    if (error instanceof ApiError && error.status === 401) return { state: "none", message: notLinked };
    return { state: "unconfirmed", message: "The account copy could not be checked. Your local save is unaffected." };
  }
}

/** The account record for one locally saved investigation update, built from
 * the exact stored string. Null when the local record is missing or unreadable. */
export function investigationRecordInput(versionId: string, storage: () => Storage = () => localStorage): RecordInput | null {
  // A restored update is held in its restore journal rather than under its
  // own key; the store serialises it exactly as a native save would. The
  // account check compares SHA-256, so any difference shows as unconfirmed.
  const restored = useInvestigationStore.getState().versions[versionId];
  const raw = readStored(INVESTIGATION_VERSION_PREFIX + versionId, storage)
    ?? (restored && useInvestigationStore.getState().persistence[versionId] === "saved" ? JSON.stringify(restored) : null);
  if (raw === null) return null;
  try {
    const version = JSON.parse(raw) as { id: string; investigationId: string; ticker: string; parentVersionIds: string[]; schemaVersion: number; createdAt: string };
    if (version.id !== versionId) return null;
    return { record_id: version.id, kind: "investigation_version", subject: version.ticker, lineage_id: version.investigationId,
      parent_ids: version.parentVersionIds, schema_version: version.schemaVersion, client_created_at: version.createdAt, body: raw };
  } catch { return null; }
}

/** The account record for one locally saved answer snapshot. The browser
 * stores `{version: 1, id, answer}`; the account record is the answer
 * snapshot itself, serialised exactly as the store serialised it. */
export function answerRecordInput(answerId: string, storage: () => Storage = () => localStorage): RecordInput | null {
  const raw = readStored(ANSWER_PREFIX + answerId, storage);
  if (raw === null) return null;
  try {
    const record = JSON.parse(raw) as { version: number; id: string; answer?: { id: string; ticker: string; savedAt: string } };
    const answer = record.answer;
    if (record.version !== 1 || record.id !== answerId || !answer || answer.id !== answerId) return null;
    return { record_id: answer.id, kind: "answer_snapshot", subject: answer.ticker, lineage_id: answer.id, parent_ids: [], schema_version: 1,
      client_created_at: answer.savedAt, body: JSON.stringify(answer) };
  } catch { return null; }
}

const inFlight = new Map<string, Promise<AccountCopy>>();

/** Mirror one stored record and publish its account state. Never throws and
 * never touches local storage. Concurrent calls for one record share a run. */
export function mirrorStored(recordId: string, build: () => RecordInput | null): Promise<AccountCopy> {
  const running = inFlight.get(recordId);
  if (running) return running;
  const { setCopy } = useAccountSync.getState();
  const input = build();
  if (!input) {
    const copy: AccountCopy = { state: "none", message: "Not saved to an account: this record is not confirmed in this browser's storage." };
    setCopy(recordId, copy); return Promise.resolve(copy);
  }
  setCopy(recordId, { state: "pending", message: ACCOUNT_TEXT.pending });
  const run = mirrorExact(input).then((copy) => { setCopy(recordId, copy); return copy; }).finally(() => inFlight.delete(recordId));
  inFlight.set(recordId, run);
  return run;
}

export const mirrorInvestigationVersion = (versionId: string, storage?: () => Storage) =>
  mirrorStored(versionId, () => investigationRecordInput(versionId, storage));
export const mirrorSavedAnswer = (answerId: string, storage?: () => Storage) =>
  mirrorStored(answerId, () => answerRecordInput(answerId, storage));

/** Learn whether a stored record already has a verified account copy. */
export async function refreshStored(recordId: string, build: () => RecordInput | null): Promise<AccountCopy> {
  const { setCopy } = useAccountSync.getState();
  const input = build();
  const copy = input ? await checkExact(recordId, input.body) : { state: "none" as const, message: "Not saved to an account." };
  // A check that finishes after a save never hides that save's result.
  const current = useAccountSync.getState().copies[recordId]?.state;
  if (!inFlight.has(recordId) && (copy.state === "verified" || (current !== "verified" && current !== "pending"))) setCopy(recordId, copy);
  return copy;
}
