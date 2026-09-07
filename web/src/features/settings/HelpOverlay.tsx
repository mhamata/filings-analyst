// The keyboard help overlay ("?"). Click outside or Esc closes it; the Close
// button takes focus while it is open and gives it back after.
import { useRef } from "react";

import { useDialogFocus } from "./useDialogFocus";

const ROWS: [React.ReactNode, string][] = [
  [<><span className="kbd">/</span> or <span className="kbd">⌘K</span></>, "Focus the command bar"],
  [<span className="kbd">Enter</span>, "Open the highlighted company, or ask the typed question"],
  [<span className="kbd">&gt;</span>, "Type > in the command bar to find tools and actions"],
  [<span className="kbd">1–9</span>, "Open a workbench tab in its displayed order"],
  [<><span className="kbd">[</span> <span className="kbd">]</span></>, "Step through the sources of the latest answer"],
  [<span className="kbd">E</span>, "Show or hide the evidence pane"],
  [<><span className="kbd">Shift</span> <span className="kbd">N</span></>, "New conversation"],
  [<><span className="kbd">T</span> <span className="kbd">D</span></>, "Toggle theme, toggle density"],
  [<span className="kbd">?</span>, "Show this help"],
  [<span className="kbd">Esc</span>, "Close menus and drawers"],
];

export function HelpOverlay({ open, onClose }: { open: boolean; onClose: () => void }) {
  const root = useRef<HTMLDivElement>(null);
  useDialogFocus(open, root, onClose);
  if (!open) return null;
  return (
    <div className="overlay" onClick={onClose}>
      <div className="card" ref={root} role="dialog" aria-modal="true" aria-label="Keyboard shortcuts" onClick={(event) => event.stopPropagation()}>
        <h2>Keyboard</h2>
        <table>
          <tbody>
            {ROWS.map(([keys, what], index) => (
              <tr key={index}><td>{keys}</td><td>{what}</td></tr>
            ))}
          </tbody>
        </table>
        <div className="row end"><button type="button" onClick={onClose}>Close</button></div>
      </div>
    </div>
  );
}
