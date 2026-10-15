// Research account owner panel (D7.1, D7.2). An account is identified by a
// recovery key, not by this browser: create one, keep the key (shown once),
// link another device with it, rotate it, unlink this device, or delete the
// account and everything saved to it. The demo store is labelled not durable.
import { useEffect, useState, type FormEvent, type ReactNode } from "react";

import {
  createOwner, deleteOwner, linkOwner, rotateOwnerKey, unlinkOwner, workErrorText, DELETE_CONFIRMATION,
} from "../../api/work";
import { SpaceDeletionWarnings } from "../spaces/DeletionWarnings";
import { useOwnerStore } from "./ownerStore";
import "./account.css";

function RecoveryKey({ value, onDone }: { value: string; onDone: () => void }) {
  const [notice, setNotice] = useState<string | null>(null);
  const copy = async () => {
    try { await navigator.clipboard.writeText(value); setNotice("Recovery key copied."); }
    catch { setNotice("Clipboard unavailable. Download the key or copy it by hand."); }
  };
  const download = () => {
    const url = URL.createObjectURL(new Blob([`Filings Analyst research account recovery key\n${value}\n`], { type: "text/plain;charset=utf-8" }));
    const link = document.createElement("a");
    try { link.href = url; link.download = "filings-analyst-recovery-key.txt"; document.body.appendChild(link); link.click(); }
    finally { link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000); }
    setNotice("Recovery key downloaded.");
  };
  return <section className="account-key" aria-label="Recovery key">
    <h5>Your recovery key</h5>
    <p>This key is shown once. Anyone with it can open your saved research. The server keeps only a fingerprint of it and cannot show it again.</p>
    <code aria-label="Recovery key value">{value}</code>
    <div className="account-actions">
      <button type="button" onClick={() => void copy()}>Copy recovery key</button>
      <button type="button" onClick={download}>Download recovery key</button>
      <button type="button" onClick={onDone}>I have stored the key</button>
    </div>
    {notice && <p role="status">{notice}</p>}
  </section>;
}

export function AccountPanel({ children }: { children?: ReactNode }) {
  const { status, unavailable, refresh, setStatus } = useOwnerStore();
  const [key, setKey] = useState<string | null>(null);
  const [linkKey, setLinkKey] = useState("");
  const [signOut, setSignOut] = useState(false);
  const [confirm, setConfirm] = useState("");
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  useEffect(() => { void refresh(); }, [refresh]);

  async function act(work: () => Promise<string | null>, fallback: string) {
    setBusy(true); setNotice(null);
    try { setNotice(await work()); }
    catch (error) { setNotice(workErrorText(error, fallback)); }
    finally { setBusy(false); await refresh(); }
  }
  const create = () => act(async () => {
    const created = await createOwner(); setKey(created.recovery_key);
    return "Research account created and linked to this device.";
  }, "The account could not be created.");
  const link = (event: FormEvent) => {
    event.preventDefault();
    const value = linkKey.trim();
    if (!value) { setNotice("Enter your recovery key."); return; }
    void act(async () => { await linkOwner(value); setLinkKey(""); return "This device is now linked to your research account."; },
      "The key was not accepted.");
  };
  const rotate = () => act(async () => {
    const rotated = await rotateOwnerKey(signOut); setKey(rotated.recovery_key);
    return signOut ? "New key issued. Other devices were signed out and must link again with the new key." : "New key issued. The old key no longer links devices.";
  }, "The key could not be rotated.");
  const unlink = () => act(async () => { await unlinkOwner(); setKey(null); return "This device is no longer linked. Your saved research remains in the account."; },
    "This device could not be unlinked.");
  const remove = (event: FormEvent) => {
    event.preventDefault();
    if (confirm !== DELETE_CONFIRMATION) return;
    void act(async () => {
      const result = await deleteOwner(confirm); setConfirm(""); setKey(null); setStatus(null);
      return `Research account deleted with ${result.deleted_records} saved records. Research in this browser is unchanged.`;
    }, "The account could not be deleted.");
  };

  if (!status) {
    return <section className="account-panel" aria-label="Research account"><h4>Research account</h4>
      <p>{unavailable ? "The research account could not be reached. Work in this browser is unaffected." : "Checking the research account…"}</p>
      {unavailable && <button type="button" onClick={() => void refresh()}>Check again</button>}
    </section>;
  }
  if (!status.enabled) {
    return <section className="account-panel" aria-label="Research account"><h4>Research account</h4>
      <p>Saving research to an account is not available on this server. Your work stays in this browser.</p></section>;
  }
  return <section className="account-panel" aria-label="Research account">
    <h4>Research account</h4>
    {!status.durable && <p className="account-demo" role="note"><strong>Not durable.</strong> This demo server keeps account copies in memory; they are lost when it restarts. Keep your own backups.</p>}
    <p>Saved versions are mirrored to an account identified by a recovery key, so they survive cleared site data and open on another device. Drafts stay in this browser.</p>
    {key && <RecoveryKey value={key} onDone={() => setKey(null)} />}
    {status.linked ? <>
      <p className="account-status">Linked on this device · account created {status.created_at?.slice(0, 10) ?? "unknown"} · {status.record_count} saved records · {status.stored_chars.toLocaleString("en-US")} characters</p>
      <div className="account-actions">
        <label><input type="checkbox" checked={signOut} onChange={(event) => setSignOut(event.target.checked)} />Sign out other devices</label>
        <button type="button" disabled={busy} onClick={() => void rotate()}>Rotate recovery key</button>
        <button type="button" disabled={busy} onClick={() => void unlink()}>Unlink this device</button>
      </div>
      {children}
      <details className="account-delete" onToggle={(event) => setDeleteOpen(event.currentTarget.open)}><summary>Delete research account</summary>
        <form onSubmit={remove} aria-label="Delete research account">
          <p>This permanently removes the account and every record saved to it, on every device. Research in this browser is not changed. Type <code>{DELETE_CONFIRMATION}</code> to confirm.</p>
          <SpaceDeletionWarnings active={deleteOpen || confirm.length > 0} />
          <input aria-label="Deletion confirmation" autoComplete="off" value={confirm} onChange={(event) => setConfirm(event.target.value)} />
          <button type="submit" disabled={busy || confirm !== DELETE_CONFIRMATION}>Delete account and saved research</button>
        </form>
      </details>
    </> : <>
      <p className="account-status">This device is not linked to a research account.</p>
      <div className="account-actions"><button type="button" disabled={busy} onClick={() => void create()}>Create research account</button></div>
      <form className="account-link" onSubmit={link} aria-label="Link with a recovery key">
        <label>Recovery key<input type="password" autoComplete="off" spellCheck={false} value={linkKey} onChange={(event) => setLinkKey(event.target.value)} /></label>
        <button type="submit" disabled={busy}>Link this device</button>
      </form>
    </>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
