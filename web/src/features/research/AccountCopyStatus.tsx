// The account state of one browser-saved record (D7.6): "Saved on this
// device" plus verified, not confirmed (with Retry) or not saved to an
// account. Exports from the account copy appear once it is verified.
import { useEffect } from "react";

import type { RecordInput } from "../../api/work";
import { ExportButtons, type ExportChoice } from "../account/ExportButtons";
import { accountReady, useOwnerStore } from "../account/ownerStore";
import { ACCOUNT_TEXT, mirrorStored, refreshStored, useAccountSync } from "./accountSync";
import "../account/account.css";

export function AccountCopyStatus({ recordId, build, exports, exportLabel, localLabel = "Saved on this device" }: {
  recordId: string; build: () => RecordInput | null; exports?: ExportChoice[]; exportLabel?: string; localLabel?: string;
}) {
  const copy = useAccountSync((state) => state.copies[recordId]);
  const owner = useOwnerStore((state) => state.status);
  const ready = accountReady(owner);
  // Learn the account state of a record opened later (after reload, restore
  // or linking). This only reads; it never writes either copy.
  const known = copy?.state;
  useEffect(() => {
    if (!known || known === "none") void refreshStored(recordId, build);
    // Rechecked when the record or the device's link changes, not on every render.
  }, [recordId, ready]);
  const state = copy?.state ?? "none";
  const headline = ACCOUNT_TEXT[state];
  return <div className="account-sync" role="group" aria-label="Save status">
    <p>{localLabel}</p>
    <p data-account-state={state} aria-live="polite">{state === "unconfirmed" ? `${headline} — Retry` : headline}</p>
    {state === "verified" && copy?.sha256 && <p className="source-note">Account copy SHA-256 {copy.sha256.slice(0, 12)}… matches this device's saved bytes.</p>}
    {copy?.message && !copy.message.startsWith(headline) && <p className="source-note">{copy.message}</p>}
    {state === "unconfirmed" && <button type="button" onClick={() => void mirrorStored(recordId, build)}>Retry account save</button>}
    {state === "none" && ready && <button type="button" onClick={() => void mirrorStored(recordId, build)}>Save to research account</button>}
    {state === "verified" && exports && <ExportButtons recordId={recordId} choices={exports} label={exportLabel ?? "Exports from the account copy"} />}
  </div>;
}
