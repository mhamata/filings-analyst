// Bring your own key. The key is validated against OpenAI through the API,
// kept in this tab's memory when accepted, and never stored or logged.
import { useState, type FormEvent } from "react";

import { validateKey } from "../../api/answers";
import { ApiError } from "../../api/client";
import { useSettingsStore } from "../../state/settings";

export const KEY_HINT = "Use a project-scoped key with a monthly spending cap. Kept in this tab's memory only; never stored or logged. In demo mode no key is needed.";
const LOOKS_WRONG = "That does not look like an OpenAI key.";
const NOT_CHECKED = "Could not reach OpenAI, so the key was not saved. Try again.";

export function looksLikeKey(candidate: string): boolean {
  return candidate.startsWith("sk-") && candidate.length >= 20;
}

export function KeyPanel() {
  const { apiKey, rememberKey, keyStatus, setKey, clearKey, setRememberKey, setKeyMessage } = useSettingsStore();
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    const candidate = draft.trim();
    if (!looksLikeKey(candidate)) {
      setKeyMessage(LOOKS_WRONG);
      return;
    }
    setBusy(true);
    try {
      const verdict = await validateKey(candidate);
      if (verdict.ok) {
        setKey(candidate, verdict.masked, verdict.message);
        setDraft("");
      } else {
        setKeyMessage(verdict.message);
      }
    } catch (error) {
      setKeyMessage(error instanceof ApiError ? error.message : NOT_CHECKED);
    } finally {
      setBusy(false);
    }
  };

  if (apiKey) {
    return (
      <div>
        <div className="row"><span className="mono">Key {keyStatus.masked} is active for this tab and sent to OpenAI through this app's own API and nowhere else.</span></div>
        <div className="row">
          <button type="button" onClick={clearKey}>Remove key</button>
          <label><input type="checkbox" checked={rememberKey} onChange={(event) => setRememberKey(event.target.checked)} /> remember for this tab</label>
        </div>
        {keyStatus.message && <div className="hint" role="status">{keyStatus.message}</div>}
        <p className="hint">{KEY_HINT}</p>
      </div>
    );
  }
  return (
    <form onSubmit={save}>
      <div className="row">
        <input
          type="password"
          value={draft}
          placeholder="sk-..."
          autoComplete="off"
          spellCheck={false}
          aria-label="OpenAI API key"
          onChange={(event) => setDraft(event.target.value)}
        />
        <button type="submit" disabled={busy || !draft.trim()}>Save key</button>
      </div>
      {keyStatus.message && <div className="hint" role="status">{keyStatus.message}</div>}
      <p className="hint">{KEY_HINT}</p>
    </form>
  );
}
