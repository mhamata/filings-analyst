// "Save layout as…" and "Restore layout" against the research account. The
// browser layout keeps saving locally as before; these are explicit actions.
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { workErrorText } from "../api/work";
import { listAccountLayouts, restoreAccountLayout, saveLayoutToAccount, type SavedLayout } from "./layoutAccount";

export function LayoutAccountControls() {
  const [name, setName] = useState("");
  const [layouts, setLayouts] = useState<SavedLayout[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const load = useCallback(async () => {
    try { setLayouts(await listAccountLayouts()); }
    catch (error) { setLayouts([]); setNotice(`Saved layouts could not be listed. ${workErrorText(error, "")}`.trim()); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true); setNotice(null);
    try {
      const { copy } = await saveLayoutToAccount(name);
      setNotice(copy.state === "verified" ? `Layout saved to your research account (verified).` : copy.message);
      if (copy.state === "verified") setName("");
      await load();
    } finally { setBusy(false); }
  }
  async function restore(layout: SavedLayout) {
    setBusy(true); setNotice(null);
    try { setNotice(await restoreAccountLayout(layout.meta.record_id) ?? `Layout "${layout.name}" restored.`); }
    catch (error) { setNotice(`The layout could not be restored. ${workErrorText(error, "The current layout was not changed.")}`); }
    finally { setBusy(false); }
  }
  return <section role="group" aria-label="Terminal layouts in your account">
    <h5>Terminal layouts</h5>
    <form className="account-link" onSubmit={(event) => void save(event)}>
      <label>Layout name<input value={name} maxLength={80} onChange={(event) => setName(event.target.value)} /></label>
      <button type="submit" disabled={busy}>Save layout to account</button>
    </form>
    {layouts && !layouts.length && <p>No layouts saved to your account yet.</p>}
    {layouts && layouts.length > 0 && <ul aria-label="Saved layouts">{layouts.map((layout) => <li key={layout.meta.record_id}>
      <span>{layout.name} · saved {layout.savedAt.slice(0, 16).replace("T", " ")}</span>{" "}
      <button type="button" disabled={busy} onClick={() => void restore(layout)}>Restore layout: {layout.name}</button>
    </li>)}</ul>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
