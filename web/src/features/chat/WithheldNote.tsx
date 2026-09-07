// Sentences the verifier withheld, with the plain-words reason for each. The
// summary, intro and reasons are the presentation's; only the disclosure is
// decided here.
import type { Presentation } from "../../api/answers";

export function WithheldNote({ presentation }: { presentation: Presentation }) {
  if (!presentation.withheld_summary) return null;
  return (
    <details className="withheld">
      <summary>{presentation.withheld_title ?? `${presentation.withheld_summary} · why`}</summary>
      <p className="muted">{presentation.withheld_note_intro}</p>
      {presentation.withheld_items.length ? (
        <ul>
          {presentation.withheld_items.map((item, index) => (
            <li key={index}>“{item.sentence}” <span className="why">— {item.reason}</span></li>
          ))}
        </ul>
      ) : (
        <p>{presentation.withheld_none}</p>
      )}
    </details>
  );
}
