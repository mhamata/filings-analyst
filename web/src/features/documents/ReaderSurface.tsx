import { DocumentTab } from "./DocumentTab";
import "./reader-surface.css";

/** Only one copy of the exact Reader mounts, even when both tabs are selected. */
export function ReaderSurface({ placement, onMove, elsewhere = false, onReturn }: {
  placement: "pane" | "workbench";
  onMove: () => void;
  elsewhere?: boolean;
  onReturn?: () => void;
}) {
  // Normal mounting leaves focus with the source block or tablist. The shell
  // moves focus only after an explicit narrow/wide placement action.
  if (elsewhere) return <div className="reader-placement-empty">
    <p>The selected filing is open in the workbench.</p>
    <button onClick={onReturn}>Back to the reader pane</button>
  </div>;
  return <div className={`reader-surface reader-surface-${placement}`}>
    <div className="reader-placement"><span>{placement === "pane" ? "Read alongside your work" : "Document workspace"}</span>
      <button onClick={onMove}>{placement === "pane" ? "Wide view" : "Read alongside workspace"}</button>
    </div>
    <DocumentTab />
  </div>;
}
