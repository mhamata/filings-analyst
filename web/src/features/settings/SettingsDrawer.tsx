// The settings drawer: the key panel, the web background switch and source
// tiers, theme and density. Opened from the command bar; Esc closes it. The
// first control takes focus while it is open and gives it back after.
import { useRef } from "react";

import type { WebTiers } from "../../api/answers";
import { useSettingsStore } from "../../state/settings";
import { useAppStore, type Density, type Theme } from "../../state/store";
import { KeyPanel } from "./KeyPanel";
import { useDialogFocus } from "./useDialogFocus";
import { useChatStore, isAssistant } from "../../state/chat";
import { printConversation } from "../chat/print";
import { DemoReset } from "./DemoReset";
import { PreferenceStorageNotice } from "./PreferenceStorageNotice";

const TIERS: { value: WebTiers; label: string }[] = [
  { value: "all", label: "Everything, including forums" },
  { value: "press", label: "Official and press" },
  { value: "official", label: "Official only" },
];
const THEMES: { value: Theme; label: string }[] = [
  { value: "dark", label: "Dark terminal" },
  { value: "light", label: "Light paper" },
  { value: "system", label: "Follow system" },
];
const DENSITIES: { value: Density; label: string }[] = [
  { value: "comfortable", label: "Comfortable density" },
  { value: "compact", label: "Compact density" },
];

export function SettingsDrawer({ open, onClose, isDemo = false }: { open: boolean; onClose: () => void; isDemo?: boolean }) {
  const { theme, density, setTheme, setDensity } = useAppStore();
  const { webEnabled, webDefault, setWebEnabled, webTiers, setWebTiers } = useSettingsStore();
  const web = webEnabled ?? webDefault;
  const root = useRef<HTMLElement>(null);
  const printable = useChatStore((state) => !state.streaming && state.messages.some((message) => isAssistant(message) && Boolean(message.result)));
  useDialogFocus(open, root, onClose);
  if (!open) return null;
  return (
    <aside className="drawer" ref={root} role="dialog" aria-modal="true" aria-label="Settings">
      <div className="row head">
        <h2>Settings</h2>
        <button type="button" onClick={onClose} aria-label="Close settings">Close</button>
      </div>
      <h3>OpenAI API key</h3>
      <KeyPanel />
      <h3>Web background</h3>
      <label>
        <button type="button" role="switch" aria-checked={web} className={`switch${web ? " on" : ""}`} aria-label="Include web background under answers" onClick={() => setWebEnabled(!web)} />
        {" "}Include web background under answers
      </label>
      <p className="hint">Displayed separately and never treated as filing evidence. Off for faster, filings-only answers.</p>
      <div role="radiogroup" aria-label="Web sources">
        {TIERS.map((tier) => (
          <label key={tier.value}>
            <input type="radio" name="tiers" value={tier.value} checked={webTiers === tier.value} disabled={!web} onChange={() => setWebTiers(tier.value)} /> {tier.label}
          </label>
        ))}
      </div>
      <h3>Appearance</h3>
      <PreferenceStorageNotice />
      <div role="radiogroup" aria-label="Theme">
        {THEMES.map((option) => (
          <label key={option.value}>
            <input type="radio" name="theme" value={option.value} checked={theme === option.value} onChange={() => setTheme(option.value)} /> {option.label}
          </label>
        ))}
      </div>
      <div role="radiogroup" aria-label="Density">
        {DENSITIES.map((option) => (
          <label key={option.value}>
            <input type="radio" name="density" value={option.value} checked={density === option.value} onChange={() => setDensity(option.value)} /> {option.label}
          </label>
        ))}
      </div>
      <h3>Export</h3>
      <button type="button" disabled={!printable} onClick={() => { onClose(); printConversation(); }}>Export conversation as PDF</button>
      <p className="hint">Save through your browser's print dialog. The export includes available exact values, full source text and formulas. Start a conversation to enable it.</p>
      {isDemo && <DemoReset />}
    </aside>
  );
}
