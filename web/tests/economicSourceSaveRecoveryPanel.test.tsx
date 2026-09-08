/** UI action boundaries use mocked journal/coordinator I/O. Independent model,
 * persistence and real-browser tests establish those lower-level guarantees. */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import golden from "../src/features/research/__fixtures__/economic-sources/cross-language-golden.json";
import { emptyInvestigationContent, type InvestigationDraft } from "../src/features/research/investigationModels";
import type { EconomicSnapshot } from "../src/features/research/economicSnapshot";
import type { EconomicSourceSaveReview, EconomicSourceSaveResult } from "../src/features/research/economicSourceSaveRecovery";
import { EconomicSourceSaveRecoveryPanel } from "../src/features/research/EconomicSourceSaveRecoveryPanel";

const calls = vi.hoisted(() => ({ list: vi.fn(), review: vi.fn(), commit: vi.fn(), open: vi.fn() }));
vi.mock("../src/features/research/economicSourceSaveJournal", () => ({ listEconomicSourceSaveIntents: calls.list }));
vi.mock("../src/features/research/economicSourceSaveRecovery", () => ({ reviewEconomicSourceSave: calls.review, commitEconomicSourceSave: calls.commit }));
vi.mock("../src/features/research/investigationNavigation", () => ({ openInvestigation: calls.open }));

function fixture(): EconomicSourceSaveReview {
  const source = structuredClone(golden.snapshots.find((entry) => entry.name === "retained-michigan")!.retained) as EconomicSnapshot;
  const candidate: InvestigationDraft = { schemaVersion: 3, id: "draft-fixture-result", investigationId: "investigation-fixture", ticker: "MSFT",
    updatedAt: "2026-09-08T06:00:00.000Z", baseVersionIds: [], content: { ...emptyInvestigationContent(), title: "Exact pending question",
      question: "PRIVATE_UI_REVIEW: What changed?", attachments: [{ id: "attachment-fixed", stance: "context", note: "Retain original meaning", snapshot: { kind: "economic", economic: source } }] } };
  return { intent: { schemaVersion: 1, id: "source-save-fixture", createdAt: candidate.updatedAt, kind: "economic_attachment", source,
    target: null, baselineSha256: "a".repeat(64), candidate, captureIds: source.release.original_sources!.captures.map((capture) => capture.capture_id),
    candidateSha256: "b".repeat(64), assetSetSha256: "c".repeat(64), status: "pending", completedAt: null, completionMode: null },
    canCommit: true, alreadySaved: false, destinationChanged: false, message: "Review the exact retained question.", currentTarget: null,
    missingCaptureIds: [], unreadableCaptureIds: [], sourceCompleteness: "complete" };
}

let reviewed: EconomicSourceSaveReview;
beforeEach(() => {
  vi.clearAllMocks(); reviewed = fixture();
  calls.list.mockImplementation(async () => [{ ...reviewed.intent, ticker: "MSFT", title: "Exact pending question", resultDraftId: reviewed.intent.candidate.id, targetId: null }]);
  calls.review.mockImplementation(async () => reviewed);
  calls.commit.mockResolvedValue({ status: "saved", message: "Exact reviewed draft saved.", draft: reviewed.intent.candidate });
});
afterEach(cleanup);

async function openReview() {
  const result = render(<EconomicSourceSaveRecoveryPanel />);
  fireEvent.click(screen.getByText("Interrupted source saves", { exact: true }));
  fireEvent.click(screen.getByRole("button", { name: "Check saved source attempts" }));
  fireEvent.click(await screen.findByRole("button", { name: "Review source save: source-save-fixture" }));
  await screen.findByRole("region", { name: "Interrupted source save review" });
  return result;
}

describe("interrupted source-save review controls", () => {
  it("does not discover, review or recover an attempt merely by opening the library", () => {
    render(<EconomicSourceSaveRecoveryPanel />);
    fireEvent.click(screen.getByText("Interrupted source saves", { exact: true }));
    expect([calls.list.mock.calls.length, calls.review.mock.calls.length, calls.commit.mock.calls.length]).toEqual([0, 0, 0]);
  });

  it("shows the exact private question without starting the reviewed save", async () => {
    await openReview();
    expect(screen.getByText("Research question: PRIVATE_UI_REVIEW: What changed?", { exact: true })).toBeVisible();
    expect(calls.commit).not.toHaveBeenCalled();
  });

  it("requires the archive-labelled action when originals are missing locally", async () => {
    reviewed.missingCaptureIds = [...reviewed.intent.captureIds];
    await openReview();
    expect(screen.getByRole("button", { name: "Save reviewed draft with local originals" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Retrieve exact originals and save reviewed draft" }));
    await waitFor(() => expect(calls.commit).toHaveBeenCalledWith(reviewed, expect.objectContaining({ mode: "with_originals", allowArchive: true })));
  });

  it("keeps a local-originals save distinct from permission to retrieve files", async () => {
    await openReview();
    fireEvent.click(screen.getByRole("button", { name: "Save reviewed draft with local originals" }));
    await waitFor(() => expect(calls.commit).toHaveBeenCalledWith(reviewed, expect.objectContaining({ mode: "with_originals", allowArchive: false })));
  });

  it("preserves useful readings only through the explicitly labelled incomplete action", async () => {
    reviewed.sourceCompleteness = "partial";
    await openReview();
    expect(screen.getByText(/Available files do not make the full source set complete/)).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Save reviewed readings without confirming originals" }));
    await waitFor(() => expect(calls.commit).toHaveBeenCalledWith(reviewed, expect.objectContaining({ mode: "readings_only", allowArchive: false })));
  });

  it("keeps save controls unavailable when the current destination cannot accept the proposal", async () => {
    reviewed.canCommit = false; reviewed.destinationChanged = true;
    await openReview();
    expect(screen.getByRole("alert")).toHaveTextContent("Research has changed");
    expect(screen.getByRole("button", { name: "Save reviewed draft with local originals" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Save reviewed readings without confirming originals" })).toBeDisabled();
  });

  it("treats earlier acknowledgement as history until the selected attempt is checked again", async () => {
    reviewed.intent.status = "complete"; reviewed.intent.completedAt = "2026-09-08T06:01:00.000Z";
    reviewed.intent.completionMode = "originals_checked"; reviewed.alreadySaved = true;
    await openReview();
    expect(screen.getByText("Earlier save acknowledged. Review checks its current state again.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Save reviewed draft with local originals" })).toBeEnabled();
    expect(calls.commit).not.toHaveBeenCalled();
  });

  it("cancels commit authority when the pending review is unmounted", async () => {
    let finish!: (value: EconomicSourceSaveResult) => void;
    calls.commit.mockImplementation(() => new Promise<EconomicSourceSaveResult>((resolve) => { finish = resolve; }));
    const mounted = await openReview();
    fireEvent.click(screen.getByRole("button", { name: "Save reviewed draft with local originals" }));
    const options = calls.commit.mock.calls[0][1]; expect(options.isCurrent()).toBe(true);
    mounted.unmount(); expect(options.isCurrent()).toBe(false);
    await act(async () => finish({ status: "saved", message: "A late acknowledgement", draft: reviewed.intent.candidate }));
    expect(calls.open).not.toHaveBeenCalled();
  });

  it("does not offer a save after a corrupt attempt fails review", async () => {
    calls.review.mockRejectedValue(new Error("The saved attempt failed integrity verification."));
    render(<EconomicSourceSaveRecoveryPanel />); fireEvent.click(screen.getByText("Interrupted source saves", { exact: true }));
    fireEvent.click(screen.getByRole("button", { name: "Check saved source attempts" }));
    fireEvent.click(await screen.findByRole("button", { name: "Review source save: source-save-fixture" }));
    await screen.findByText("The saved attempt failed integrity verification.");
    expect(screen.queryByRole("region", { name: "Interrupted source save review" })).toBeNull();
  });

  it("opens the confirmed exact result for inspection without resuming another draft", async () => {
    await openReview(); fireEvent.click(screen.getByRole("button", { name: "Save reviewed draft with local originals" }));
    fireEvent.click(await screen.findByRole("button", { name: "Inspect saved source draft" }));
    expect(calls.open).toHaveBeenCalledWith("MSFT", { investigationId: "investigation-fixture", draftId: "draft-fixture-result", inspectDraft: true });
  });

  it("keeps a valid proposal and readings-only action available when local originals are unreadable", async () => {
    reviewed.unreadableCaptureIds = [...reviewed.intent.captureIds];
    await openReview();
    expect(screen.getByRole("alert")).toHaveTextContent("could not be verified or read");
    expect(screen.getByRole("button", { name: "Save reviewed draft with local originals" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Read complete proposed draft" })).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "Save reviewed readings without confirming originals" }));
    await waitFor(() => expect(calls.commit).toHaveBeenCalledWith(reviewed, expect.objectContaining({ mode: "readings_only", allowArchive: false })));
  });

  it("opens an already retained draft without implying its recovery completion was confirmed", async () => {
    calls.commit.mockResolvedValue({ status: "unconfirmed", message: "The exact draft is saved; acknowledgement is unconfirmed.", draft: reviewed.intent.candidate });
    await openReview(); fireEvent.click(screen.getByRole("button", { name: "Save reviewed draft with local originals" }));
    fireEvent.click(await screen.findByRole("button", { name: "Inspect retained draft; completion unconfirmed" }));
    expect(calls.open).toHaveBeenCalledWith("MSFT", { investigationId: "investigation-fixture", draftId: "draft-fixture-result", inspectDraft: true });
    expect(screen.queryByRole("button", { name: "Inspect saved source draft" })).toBeNull();
  });
});
