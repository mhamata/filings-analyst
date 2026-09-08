import { useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useDialogFocus } from "../settings/useDialogFocus";
import "./research-reading-view.css";

/** Inspection keeps the caller's exact source-access context. A wider surface
 * must never turn a file preview into permission to read another stored source. */
export function ResearchReadingView({ title, buttonLabel, children }: {
  title: string; buttonLabel: string; children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLElement>(null);
  useDialogFocus(open, root, () => setOpen(false));
  return <>
    <button type="button" onClick={() => setOpen(true)}>{buttonLabel}</button>
    {open && createPortal(<section ref={root} role="dialog" aria-modal="true" aria-label={title} className="research-reading-view">
      <header className="research-reading-header"><strong>{title}</strong>
        <button type="button" onClick={() => setOpen(false)}>Close reading view</button>
      </header>
      <div className="research-reading-content">{children}</div>
    </section>, document.body)}
  </>;
}
