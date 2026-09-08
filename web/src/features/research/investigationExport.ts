import type { InvestigationDraft, InvestigationVersion, InvestigationAttachment } from "./investigationModels";
import { answerText } from "./answerSnapshot";
import { pinReferenceText } from "./export";
import { economicSnapshotText } from "./economicSnapshotText";
import { calendarPreparationText } from "./calendarPreparation";
import { earningsCitationResolver } from "../financials/earningsMeaning";

type InvestigationRecord = InvestigationDraft | InvestigationVersion;
export type InvestigationSaveState = "saved" | "unsaved" | "unconfirmed";
const STANCE = { supports: "Supporting evidence", challenges: "Opposing evidence", context: "Context" };
const SAVE_STATE = { saved: "Saved in this browser", unsaved: "Unsaved work in this tab", unconfirmed: "Save status unavailable" };
const headingText = (text: string): string => text.replace(/[\r\n]+/g, " ").replace(/[\\`*_{}[\]()#+.!<>|&~]/g, "\\$&");

/** A dynamic fence keeps source text, hostile Markdown and HTML literal in a
 * reusable document, including a source containing its own code fences. */
function literal(text: string): string {
  let length = 3;
  for (const match of text.matchAll(/`+/g)) length = Math.max(length, match[0].length + 1);
  const fence = "`".repeat(length);
  return `${fence}text\n${text}\n${fence}`;
}

function attachmentText(attachment: InvestigationAttachment, index: number): string {
  const snapshot = attachment.snapshot;
  // Economic publishers keep their own source class and capture provenance.
  const synthetic = snapshot.kind === "pin" ? snapshot.pin.bundle.is_synthetic : snapshot.kind === "economic" ? snapshot.economic.provenance.is_synthetic : snapshot.answer.isSynthetic;
  const resolve = earningsCitationResolver(snapshot.kind === "pin" ? snapshot.pin.bundle.citations : []);
  const details = snapshot.kind === "pin"
    ? snapshot.pin.bundle.citations.map((citation) => pinReferenceText(citation, snapshot.pin.ticker, resolve)).join("\n\n")
    : snapshot.kind === "economic" ? economicSnapshotText(snapshot.economic) : answerText(snapshot.answer);
  return [
    `### ${index + 1}. ${STANCE[attachment.stance]} · ${snapshot.kind === "pin" ? "Evidence snapshot" : snapshot.kind === "economic" ? "Economic release snapshot" : "Answer snapshot"}`,
    "Classification and explanation are the client's judgment, separate from the source.",
    synthetic ? "SYNTHETIC DEMO SNAPSHOT" : "Saved source material; current coverage has not been rechecked.",
    attachment.note ? `Personal explanation:\n\n${literal(attachment.note)}` : "Personal explanation: None recorded.",
    literal(details),
    "Complete original saved snapshot:",
    literal(JSON.stringify(snapshot, null, 2)),
  ].join("\n\n");
}

/** Export the selected draft or immutable update itself. Never substitute the
 * latest library source, another draft, or a newer investigation conclusion. */
export function investigationMarkdown(record: InvestigationRecord, state: InvestigationSaveState): string {
  const version = "generation" in record;
  const content = record.content;
  const parents = version ? record.parentVersionIds : record.baseVersionIds;
  return [
    `# ${headingText(content.title || content.question || "Untitled investigation")}`,
    `${record.ticker} · Personal investigation · ${version ? `Saved update ${record.generation}` : "Working draft"}`,
    "Browser-local research. This document does not establish shared access, reviewer approval, or automatic monitoring.",
    `Save status: ${SAVE_STATE[state]}`,
    `${version ? "Update created" : "Draft edited"}: ${version ? record.createdAt : record.updatedAt}`,
    `Investigation ID: ${record.investigationId}\nSelected record ID: ${record.id}\n${version ? "Parent updates" : "Draft based on updates"}: ${parents.join(", ") || "None"}`,
    "## Research question", literal(content.question || "No question recorded."),
    "## My conclusion", "Client judgment; not a verified filing answer.", literal(content.workingView || "No conclusion recorded."),
    "## Assumptions", literal(content.assumptions || "No assumptions recorded."),
    "## Open questions", literal(content.openQuestions || "No open questions recorded."),
    "## What would make me reconsider", literal(content.reviewTriggers || "No triggers recorded."),
    "These are recorded research intentions. No monitor or notification is created by this document.",
    ...(content.calendarPreparations?.length ? ["## Calendar preparation and publication review",
      ...content.calendarPreparations.map((preparation) => literal(calendarPreparationText(preparation)))] : []),
    "## Attached research",
    content.attachments.length ? content.attachments.map(attachmentText).join("\n\n") : "No research snapshots attached.",
    "## Exact investigation record", literal(JSON.stringify(record, null, 2)),
  ].join("\n\n") + "\n";
}

export function downloadInvestigation(record: InvestigationRecord, state: InvestigationSaveState): void {
  const text = investigationMarkdown(record, state);
  const url = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `${record.ticker}-${record.investigationId}-${record.id}.md`.replace(/[^A-Za-z0-9_.-]/g, "_");
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
