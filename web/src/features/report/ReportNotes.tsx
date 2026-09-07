// The report's data notes (derived quarters, untagged lines, restatements),
// shown under the report only when the narrative has no Data notes section.
export function ReportNotes({ label, notes }: { label: string; notes: string[] }) {
  if (!notes.length) return null;
  return (
    <div className="notes">
      <b>{label}</b>
      <ul>
        {notes.map((note, index) => <li key={index}>{note}</li>)}
      </ul>
    </div>
  );
}
