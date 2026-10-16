// Terminal layouts saved to the research account (D7.6 "Save layout as…").
// The local `fa-terminal-v1` record is unchanged: an account layout carries
// the same `{state, version: 0}` preference envelope the browser stores, and
// restoring it goes through the store (and so through the same field rules
// and persistence) rather than writing localStorage directly.
import { listAllRecords, getRecord, type RecordMeta } from "../api/work";
import { mirrorExact, type AccountCopy } from "../features/research/accountSync";
import { TERMINAL_PREF_RULES, completePages, validTerminalPrefs, type TerminalPrefs } from "./layout";
import { useTerminalStore } from "./store";

export const LAYOUT_FORMAT = "fa-terminal-layout";
const NAME_LIMIT = 80;
const PREF_KEYS = Object.keys(TERMINAL_PREF_RULES) as (keyof TerminalPrefs)[];

export interface AccountLayout { format: typeof LAYOUT_FORMAT; name: string; savedAt: string; terminal: { state: TerminalPrefs; version: 0 } }
export interface SavedLayout { meta: RecordMeta; name: string; savedAt: string }

/** The current layout in the same shape `fa-terminal-v1` holds. */
export function currentLayout(name: string, savedAt = new Date().toISOString()): AccountLayout {
  const state = useTerminalStore.getState();
  const prefs = Object.fromEntries(PREF_KEYS.map((key) => [key, structuredClone(state[key])])) as unknown as TerminalPrefs;
  return { format: LAYOUT_FORMAT, name: name.trim().slice(0, NAME_LIMIT), savedAt, terminal: { state: prefs, version: 0 } };
}

/** Parse an account layout body strictly; null when any field is unusable. */
export function parseLayout(body: string): AccountLayout | null {
  try {
    const value = JSON.parse(body) as Partial<AccountLayout>;
    if (!value || value.format !== LAYOUT_FORMAT || typeof value.name !== "string" || typeof value.savedAt !== "string") return null;
    const terminal = value.terminal;
    if (!terminal || terminal.version !== 0 || !terminal.state) return null;
    const state = terminal.state as unknown as Record<string, unknown>;
    if (!PREF_KEYS.every((key) => Object.hasOwn(state, key)) || !validTerminalPrefs(state)) return null;
    return value as AccountLayout;
  } catch { return null; }
}

export async function saveLayoutToAccount(name: string): Promise<{ copy: AccountCopy; recordId: string }> {
  const layout = currentLayout(name || "Untitled layout");
  const recordId = `layout-${crypto.randomUUID()}`;
  const copy = await mirrorExact({ record_id: recordId, kind: "workspace_layout", subject: null, lineage_id: recordId, parent_ids: [],
    schema_version: 1, client_created_at: layout.savedAt, body: JSON.stringify(layout) });
  return { copy, recordId };
}

/** Saved layouts, newest first, with the names read from their bodies. */
export async function listAccountLayouts(limit = 20): Promise<SavedLayout[]> {
  const metas = (await listAllRecords({ kind: "workspace_layout" }, 1)).slice(0, limit);
  const layouts = await Promise.all(metas.map(async (meta) => {
    const parsed = parseLayout((await getRecord(meta.record_id)).body);
    return parsed ? { meta, name: parsed.name, savedAt: parsed.savedAt } : null;
  }));
  return layouts.filter((layout): layout is SavedLayout => layout !== null);
}

/** Restore one account layout into the terminal. Returns an error message or null. */
export async function restoreAccountLayout(recordId: string): Promise<string | null> {
  const parsed = parseLayout((await getRecord(recordId)).body);
  if (!parsed) return "This saved layout could not be read. The current layout was not changed.";
  const { state } = parsed.terminal;
  useTerminalStore.setState({ page: state.page, groups: state.groups, density: state.density, ...completePages(state.pages, state.uidN) });
  return null;
}
