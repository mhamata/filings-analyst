import type { DocumentOut } from "./models";

/** Coverage is always visible; repeated transport explanations belong in one disclosure. */
export function DocumentCoverageNote({ data }: { data: DocumentOut }) {
  const synthetic = data.is_synthetic || data.coverage.kind === "synthetic";
  const fullSource = data.coverage.kind === "full_source";
  // The reader currently returns the same coverage text in both fields for
  // cached sources. Deduplicate only identical text, retaining distinct warnings.
  const notes = [...new Set([data.coverage.detail, data.message].map((note) => note?.trim()).filter(Boolean))];
  const summary = synthetic ? "Synthetic demo document. No text or figure is a real filing."
    : !fullSource ? "Indexed passages only · this is not the whole Item or filing."
    : data.coverage.source_verified ? "Full normalized document · source integrity verified."
    : "Full normalized document · source integrity unverified.";
  return <section className="source-note document-coverage" aria-label="Document source coverage">
    <p>{summary}</p>
    {!synthetic && data.availability === "degraded" && fullSource && <p>Some source coverage is unavailable.</p>}
    {notes.length > 0 && <details><summary>Coverage and reading details</summary>
      {notes.map((note) => <p key={note}>{note}</p>)}
    </details>}
  </section>;
}
