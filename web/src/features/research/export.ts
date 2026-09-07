import { safeSourceUrl } from "../documents/SourceLink";
import { normalizeCitation, type ResearchPin } from "./store";
import { answerText, type SavedAnswer } from "./answerSnapshot";

// Saved filing text is quoted literally; it must not become executable HTML
// if this Markdown memo is later opened in a renderer.
const literalText = (text: string) => text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

export function researchMemo(ticker: string, note: string, pins: ResearchPin[], answers: SavedAnswer[] = []): string {
  const lines = [`# ${ticker} research memo`, "", "Personal notes and saved source snapshots from this browser.", "", "## Notes", "", note || "No notes recorded.", "", "## Saved evidence", ""];
  pins.forEach((pin, index) => {
    lines.push(`### ${index + 1}. ${pin.bundle.is_synthetic ? "Synthetic demo source" : "Filing source"}`, "", `Saved: ${pin.savedAt}`, "");
    pin.bundle.citations.forEach((savedCitation) => {
      const citation = normalizeCitation(savedCitation);
      if (!citation) { lines.push("This saved source could not be exported because its evidence is malformed.", ""); return; }
      lines.push(literalText(`[${citation.n}] ${citation.header ?? citation.metric ?? "Evidence"}`), literalText(`${citation.ticker ?? ticker} · ${citation.form ?? "Form unavailable"} · ${citation.accession ?? "Accession unavailable"} · Period: ${citation.period_end ?? citation.period ?? "Unavailable"}`), "");
      const passage = citation.evidence_span?.text || citation.snippet;
      if (passage) lines.push(literalText(passage), "");
      if (citation.value !== undefined && citation.value !== null) lines.push(literalText(`Exact value: ${citation.value} ${citation.unit ?? ""}`), "");
      else if (citation.derived || citation.evidence_span?.kind === "derived_fact" || citation.evidence_span?.kind === "structured_fact") lines.push("Exact value: Unavailable", "");
      if (citation.formula) lines.push(literalText(`Formula: ${citation.formula}`), `Inputs: ${(citation.inputs ?? []).join(", ")}`, "");
      const url = safeSourceUrl(citation.source_url ?? citation.url);
      if (url) lines.push(`Source: ${url}`, "");
    });
  });
  if (answers.length) lines.push("## Saved answers", "", ...answers.filter((answer) => answer.ticker === ticker)
    .flatMap((answer, index) => [`### ${index + 1}. Saved answer`, `Snapshot created: ${answer.savedAt}`, "", literalText(answerText(answer)), ""]));
  return lines.join("\n");
}

export function downloadMemo(ticker: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `${ticker}-research-memo.md`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
