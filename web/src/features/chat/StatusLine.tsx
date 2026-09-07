// The progress line under a pending question: a spinner, the stage label and
// four step bars that fill as the graph advances. Reduced motion stops the
// spinner in CSS; the label carries the state either way.
import { STEP_COUNT } from "./stages";

export function StatusLine({ label, step }: { label: string; step: number }) {
  return (
    <div className="stage" role="status" aria-live="polite">
      <span className="spin" aria-hidden="true" />
      <span className="lbl">{label}</span>
      <span className="steps" aria-hidden="true">
        {Array.from({ length: STEP_COUNT }, (_, k) => (
          <i key={k} className={k < step ? "done" : ""} />
        ))}
      </span>
    </div>
  );
}
