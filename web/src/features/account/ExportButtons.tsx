// Server exports from one saved account record (D7.8). Each file is built on
// the server from the stored bytes; the X-Export-Lint header reports whether
// every sourced claim carries a resolvable citation and dates.
import { useState } from "react";

import { fetchExport, workErrorText, type ExportOptions } from "../../api/work";

export interface ExportChoice { label: string; options: ExportOptions }

export const MEMO_EXPORTS: ExportChoice[] = [
  { label: "Export memo (private, Markdown)", options: { format: "md", audience: "private" } },
  { label: "Export memo for a client (Markdown)", options: { format: "md", audience: "client" } },
  { label: "Export memo (private, HTML)", options: { format: "html", audience: "private" } },
  { label: "Export table (CSV)", options: { format: "csv" } },
];

export const ANSWER_EXPORTS: ExportChoice[] = [
  { label: "Export cited answer (Markdown)", options: { format: "md" } },
  { label: "Export answer table (CSV)", options: { format: "csv" } },
];

function download(bytes: ArrayBuffer, filename: string, contentType: string) {
  const url = URL.createObjectURL(new Blob([bytes], { type: contentType }));
  const link = document.createElement("a");
  try {
    link.href = url; link.download = filename;
    document.body.appendChild(link); link.click();
  } finally { link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000); }
}

export function ExportButtons({ recordId, choices, label }: { recordId: string; choices: ExportChoice[]; label: string }) {
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  async function run(choice: ExportChoice) {
    setBusy(true); setNotice(null);
    try {
      const file = await fetchExport(recordId, choice.options);
      download(file.bytes, file.filename, file.contentType);
      setNotice(`${file.filename} downloaded.${file.lint ? ` Citation check: ${file.lint}.` : ""}`);
    } catch (error) {
      setNotice(`The export could not be prepared. ${workErrorText(error, "Retry the export.")}`);
    } finally { setBusy(false); }
  }
  return <div className="account-exports" role="group" aria-label={label}>
    {choices.map((choice) => <button type="button" key={choice.label} disabled={busy} onClick={() => void run(choice)}>{choice.label}</button>)}
    {notice && <p role="status" className="source-note">{notice}</p>}
  </div>;
}
