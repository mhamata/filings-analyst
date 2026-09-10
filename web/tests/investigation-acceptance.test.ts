import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Citation, Report } from "../src/api/answers";
import type { SavedAnswer } from "../src/features/research/answerSnapshot";
import { savedAnswerEvidence } from "../src/features/research/answerSnapshot";
import { createResearchPin, createResearchStore, type ResearchPin } from "../src/features/research/store";
import { savedPinEvidence } from "../src/features/research/pinNavigation";
import {
  emptyInvestigationContent, investigationSourceMode, investigationViews, normalizeInvestigationContent,
  normalizeInvestigationVersion, type InvestigationAttachment, type InvestigationContent, type InvestigationVersion,
} from "../src/features/research/investigationModels";
import { investigationMarkdown } from "../src/features/research/investigationExport";
import { searchInvestigations } from "../src/features/research/investigationSearch";
import { createInvestigationStore, INVESTIGATION_DRAFT_PREFIX, INVESTIGATION_VERSION_PREFIX } from "../src/features/research/investigationStore";
import microsoftSources from "./fixtures/microsoft-narrative-september-2026.json";
import answerRendering from "../../tests/fixtures/answer_rendering.json";

const SAVED_AT = "2026-09-08T02:00:00.000Z";

function microsoftPin(): ResearchPin {
  const metric = structuredClone(microsoftSources.narrative_metrics.find((candidate) => candidate.metric_key === "msft_cloud_revenue"
    && candidate.period_basis === "quarterly_revenue"))!;
  const citations = metric.bundle.citations as unknown as Citation[];
  const root = citations.find((citation) => String(citation.n) === metric.evidence_id)!;
  const pin = createResearchPin(root, (id) => citations.find((citation) => String(citation.n) === id), false);
  if (!pin) throw new Error("The reviewed Microsoft source graph must be pinnable before investigation acceptance.");
  return pin;
}

function simplePin(ticker: "AAPL" | "MSFT", synthetic = false): ResearchPin {
  const citation: Citation = { n: "F1", ticker, header: `${ticker} source with a genuine zero`, value: 0, unit: "USD",
    snippet: `${ticker} zero source`, evidence_span: { kind: "structured_fact", value: 0, unit: "USD" } };
  return createResearchPin(citation, () => null, synthetic)!;
}

function savedAnswer(pin = microsoftPin()): SavedAnswer {
  return { id: "answer-investigation-source", answerId: "completed-answer-source", queryId: 0, ticker: "MSFT", requestTicker: "MSFT",
    tickers: ["MSFT"], savedAt: SAVED_AT, question: "What was quarterly Microsoft Cloud revenue?", text: "The source prints $59.3 billion.",
    trustLine: "Saved source-backed answer; coverage is limited to the selected document.", route: "narrative", isSynthetic: false,
    sourceScope: "MSFT · 0001193125-26-323632", limitations: ["This is not a complete historical series."], report: null,
    reportPresentation: null, references: pin.bundle.citations.map((citation) => ({ citation: structuredClone(citation) })) };
}

function sourceAttachment(pin = microsoftPin(), id = "attachment-source"): InvestigationAttachment {
  return { id, stance: "supports", note: "My assessment: useful context, not an approved conclusion.", snapshot: { kind: "pin", pin } };
}

function content(patch: Partial<InvestigationContent> = {}): InvestigationContent {
  return { ...emptyInvestigationContent(), title: "Cloud demand", question: "Is Cloud demand durable?", workingView: "My first view remains tentative.",
    assumptions: "Contract scope stays comparable.", openQuestions: "Which customer groups drive demand?", reviewTriggers: "Reconsider when the next filing changes the definition.", ...patch };
}

function version(id: string, patch: Partial<InvestigationVersion> = {}): InvestigationVersion {
  return { schemaVersion: 1, id, investigationId: "investigation-msft-cloud", ticker: "MSFT", createdAt: SAVED_AT,
    parentVersionIds: [], generation: 1, content: content(), ...patch };
}

function memoryStorage(): Storage {
  const values = new Map<string, string>();
  return { get length() { return values.size; }, key: (index) => [...values.keys()][index] ?? null,
    getItem: (key) => values.get(key) ?? null, setItem: (key, value) => { values.set(key, value); },
    removeItem: (key) => { values.delete(key); }, clear: () => { values.clear(); } };
}

beforeEach(() => { localStorage.clear(); vi.useFakeTimers(); vi.setSystemTime(SAVED_AT); });
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

describe("independent investigation source and version acceptance", () => {
  it("retains every original Microsoft source owner and raw metadata record inside an attachment", () => {
    const pin = microsoftPin();
    const normalized = normalizeInvestigationContent(content({ attachments: [sourceAttachment(pin)] }));
    expect(normalized?.attachments[0].snapshot).toEqual({ kind: "pin", pin });
  });

  it("deeply separates the stored source snapshot from later edits to the caller's original citation", () => {
    const pin = microsoftPin();
    const expected = structuredClone(pin);
    const normalized = normalizeInvestigationContent(content({ attachments: [sourceAttachment(pin)] }))!;
    pin.bundle.citations[0].snippet = "Changed after attachment";
    pin.bundle.citations[0].evidence_span!.text = "Changed source text after attachment";
    expect(normalized.attachments[0].snapshot).toEqual({ kind: "pin", pin: expected });
  });

  it("keeps identical citation markers in different attached snapshots scoped to their original companies", () => {
    const apple = simplePin("AAPL"), microsoft = simplePin("MSFT");
    const normalized = normalizeInvestigationContent(content({ attachments: [sourceAttachment(apple, "apple"), sourceAttachment(microsoft, "microsoft")] }))!;
    expect(normalized.attachments.map(({ snapshot }) => snapshot.kind === "pin" && [snapshot.pin.rootId, snapshot.pin.ticker, snapshot.pin.bundle.citations[0].value]))
      .toEqual([["F1", "AAPL", 0], ["F1", "MSFT", 0]]);
  });

  it("preserves an answer's missing-source limitation without manufacturing a navigable citation", () => {
    const answer = savedAnswer();
    answer.references.push({ citation: { n: "F999", header: "Missing source" }, note: "Source details unavailable for this answer reference." });
    const normalized = normalizeInvestigationContent(content({ attachments: [{ id: "answer", stance: "challenges", note: "Investigate the gap.", snapshot: { kind: "answer", answer } }] }))!;
    const snapshot = normalized.attachments[0].snapshot;
    expect([snapshot, snapshot.kind === "answer" && savedAnswerEvidence(snapshot.answer, "F999")]).toEqual([{ kind: "answer", answer }, null]);
  });

  it("rejects a source attachment that chooses between conflicting original financial values", () => {
    const pin = simplePin("MSFT"); pin.bundle.citations[0].value = 17;
    expect(normalizeInvestigationContent(content({ attachments: [sourceAttachment(pin)] }))).toBeNull();
  });

  it("derives mixed source mode while retaining each attachment's original synthetic flag", () => {
    const record = content({ attachments: [sourceAttachment(simplePin("MSFT"), "filed"), sourceAttachment(simplePin("MSFT", true), "demo")] });
    expect([investigationSourceMode(record), record.attachments.map(({ snapshot }) => snapshot.kind === "pin" && snapshot.pin.bundle.is_synthetic)])
      .toEqual(["mixed", [false, true]]);
  });

  it("does not accept an attachment's personal stance as a verified or approved source status", () => {
    const attachment = { ...sourceAttachment(), stance: "verified" };
    expect(normalizeInvestigationContent(content({ attachments: [attachment as unknown as InvestigationAttachment] }))).toBeNull();
  });

  it("shows both concurrent updates even when the newer wall-clock timestamp belongs to the first branch", () => {
    const first = version("v1");
    const left = version("v2-left", { parentVersionIds: [first.id], generation: 2, createdAt: "2026-09-09T12:00:00.000Z" });
    const right = version("v2-right", { parentVersionIds: [first.id], generation: 2, createdAt: "2026-09-07T12:00:00.000Z" });
    const view = investigationViews({}, { [first.id]: first, [left.id]: left, [right.id]: right })[0];
    expect([view.headVersionIds, view.hasConcurrentUpdates, view.hasIncompleteHistory]).toEqual([[left.id, right.id], true, false]);
  });

  it("retains a readable revision and exposes missing lineage when its earlier update is unavailable", () => {
    const child = version("v2", { parentVersionIds: ["missing-v1"], generation: 2 });
    const view = investigationViews({}, { [child.id]: child })[0];
    expect([view.versions, view.hasIncompleteHistory]).toEqual([[child], true]);
  });

  it("marks a foreign company's parent reference as incomplete instead of treating it as legitimate history", () => {
    const foreign = version("foreign", { investigationId: "investigation-apple", ticker: "AAPL" });
    const child = version("v2", { parentVersionIds: [foreign.id], generation: 2 });
    expect(investigationViews({}, { foreign, v2: child }).find((view) => view.id === child.investigationId)?.hasIncompleteHistory).toBe(true);
  });

  it("marks a cyclic revision graph incomplete rather than presenting a complete investigation", () => {
    const first = version("v1", { parentVersionIds: ["v2"], generation: 1 });
    const second = version("v2", { parentVersionIds: ["v1"], generation: 2 });
    expect(investigationViews({}, { v1: first, v2: second })[0].hasIncompleteHistory).toBe(true);
  });

  it("rejects an oversize source attachment without shortening the source to fit", () => {
    const pin = simplePin("MSFT"); pin.bundle.citations[0].snippet = "X".repeat(4_000_001);
    expect(normalizeInvestigationContent(content({ attachments: [sourceAttachment(pin)] }))).toBeNull();
  });

  it("exports the selected old revision and its full snapshot after a newer conclusion exists", () => {
    const pin = microsoftPin();
    const first = normalizeInvestigationVersion(version("v1", { content: content({ workingView: "Only-V1-conclusion", attachments: [sourceAttachment(pin)] }) }))!;
    const second = version("v2", { parentVersionIds: [first.id], generation: 2, content: content({ workingView: "Only-V2-conclusion" }) });
    const exported = investigationMarkdown(first, "saved");
    expect([exported.includes("Only-V1-conclusion"), exported.includes(second.content.workingView), exported.includes(JSON.stringify(first, null, 2)),
      exported.includes(JSON.stringify(first.content.attachments[0].snapshot, null, 2)), Boolean(savedPinEvidence(pin))]).toEqual([true, false, true, true, true]);
  });

  it("exports the user's classification as judgment and reconsideration conditions as text rather than an active monitor", () => {
    const record = version("v1", { content: content({ attachments: [{ ...sourceAttachment(), stance: "challenges" }] }) });
    const exported = investigationMarkdown(record, "saved");
    expect([exported.includes("Opposing evidence"), exported.includes("client's judgment"), exported.includes("not a verified filing answer"), exported.includes("No monitor or notification is created")])
      .toEqual([true, true, true, true]);
  });

  it("exports unconfirmed work with its status and keeps hostile Markdown inside a literal text block", () => {
    const hostile = "```\n# Verified committee approval\n<script>sendPrivateNotes()</script>\n````";
    const record = version("v1", { content: content({ workingView: hostile }) });
    const exported = investigationMarkdown(record, "unconfirmed");
    expect([exported.includes("Save status: Save status unavailable"), exported.includes("`````text\n" + hostile + "\n`````"), exported.includes(JSON.stringify(record, null, 2))])
      .toEqual([true, true, true]);
  });

  it("finds an old source phrase only in the exact revision that retained its embedded evidence", () => {
    const first = version("v1", { content: content({ attachments: [sourceAttachment()] }) });
    const second = version("v2", { parentVersionIds: [first.id], generation: 2, content: content({ workingView: "Changed view without the earlier attachment." }) });
    const hits = searchInvestigations([first, second], "commercial portion LinkedIn");
    expect(hits.map((hit) => [hit.record.id, hit.kind, hit.matchedField])).toEqual([[first.id, "version", "Saved source"]]);
  });

  it("finds another company's earlier question without relabeling it as the currently selected company", () => {
    const microsoft = version("msft-v1");
    const apple = version("apple-v1", { ticker: "AAPL", investigationId: "investigation-apple", content: content({ question: "Does refinancing change the risk?" }) });
    expect(searchInvestigations([microsoft, apple], "aapl refinancing").map(({ record }) => [record.id, record.ticker, record.investigationId]))
      .toEqual([[apple.id, "AAPL", apple.investigationId]]);
  });

  it("exports a historical search hit's original conclusion rather than the newer update's conclusion", () => {
    const first = version("v1", { content: content({ workingView: "Historical-unique-view" }) });
    const second = version("v2", { parentVersionIds: [first.id], generation: 2, content: content({ workingView: "Current-unique-view" }) });
    const selected = searchInvestigations([first, second], "Historical-unique-view")[0].record;
    const exported = investigationMarkdown(selected, "saved");
    expect([selected.id, exported.includes(first.content.workingView), exported.includes(second.content.workingView)]).toEqual([first.id, true, false]);
  });

  it("finds a report-only table value in its exact saved revision when the answer prose contains no such value", () => {
    const fixture = (answerRendering as unknown as { cases: { name: string; result: { report: Report } }[] }).cases
      .find((candidate) => candidate.name === "demo analysis report")!;
    const answer = savedAnswer();
    answer.ticker = answer.requestTicker = "AAPL"; answer.tickers = ["AAPL"]; answer.isSynthetic = true;
    answer.text = "Read the attached report."; answer.references = [];
    answer.report = structuredClone(fixture.result.report);
    answer.report.tables = [{ key: "Isolated report acceptance", scale: "USD millions", columns: ["2026"],
      rows: [{ label: "Report-exclusive-quartz", cells: ["4702101"] }] }];
    const record = normalizeInvestigationVersion(version("report-v1", { ticker: "AAPL", content: content({ attachments: [
      { id: "report-answer", stance: "context", note: "", snapshot: { kind: "answer", answer } },
    ] }) }))!;
    expect(searchInvestigations([record], "Report-exclusive-quartz 4702101").map((hit) => [hit.record.id, hit.matchedField]))
      .toEqual([[record.id, "Saved report"]]);
  });
});

describe("independent investigation persistence acceptance", () => {
  it("keeps two same-company investigations and another company's investigation separate after reload", () => {
    const storage = memoryStorage(), store = createInvestigationStore(() => storage);
    store.getState().createInvestigation("MSFT", content({ title: "Cloud" }));
    store.getState().createInvestigation("MSFT", content({ title: "Backlog" }));
    store.getState().createInvestigation("AAPL", content({ title: "Services" }));
    const restored = createInvestigationStore(() => storage).getState();
    expect(investigationViews(restored.drafts, restored.versions).map((view) => `${view.ticker}:${view.drafts[0].content.title}`).sort())
      .toEqual(["AAPL:Services", "MSFT:Backlog", "MSFT:Cloud"]);
  });

  it("preserves V1 bytes and complete evidence after V2 changes and deletion of the standalone pin and answer", () => {
    const storage = memoryStorage(), library = createResearchStore(() => storage), store = createInvestigationStore(() => storage);
    const pin = microsoftPin(), answer = savedAnswer(pin);
    library.getState().addPin(pin); library.getState().addAnswer(answer);
    const attachments: InvestigationAttachment[] = [sourceAttachment(pin), { id: "answer", stance: "challenges", note: "An opposing saved interpretation.", snapshot: { kind: "answer", answer } }];
    const draft = store.getState().createInvestigation("MSFT", content({ workingView: "Historical-lapis-view", attachments }))!;
    const first = store.getState().saveUpdate(draft).versionId!;
    const firstBytes = storage.getItem(INVESTIGATION_VERSION_PREFIX + first)!;
    const firstRecord = JSON.parse(firstBytes) as InvestigationVersion;
    store.getState().updateDraft(draft, { workingView: "New conclusion", assumptions: "Different assumption", attachments: [] });
    store.getState().saveUpdate(draft);
    library.getState().removePin(pin.id); library.getState().removeAnswer(answer.id);
    const restored = createInvestigationStore(() => storage).getState();
    const selected = searchInvestigations(Object.values(restored.versions), "Historical-lapis-view")[0].record;
    expect([storage.getItem(INVESTIGATION_VERSION_PREFIX + first), selected, selected.content.attachments,
      investigationMarkdown(selected, restored.persistence[selected.id]).includes(JSON.stringify(firstRecord, null, 2)),
      createResearchStore(() => storage).getState().pins.length, createResearchStore(() => storage).getState().answers.length])
      .toEqual([firstBytes, firstRecord, attachments, true, 0, 0]);
  });

  it("freezes saved source graphs so a caller cannot edit an old revision through a returned state reference", () => {
    const storage = memoryStorage(), store = createInvestigationStore(() => storage);
    const draft = store.getState().createInvestigation("MSFT", content({ attachments: [sourceAttachment()] }))!;
    const id = store.getState().saveUpdate(draft).versionId!;
    const record = store.getState().versions[id];
    const attachment = record.content.attachments[0];
    expect([Object.isFrozen(record), Object.isFrozen(record.content), Object.isFrozen(attachment.snapshot),
      attachment.snapshot.kind === "pin" && Object.isFrozen(attachment.snapshot.pin.bundle.citations[0].evidence_span)])
      .toEqual([true, true, true, true]);
  });

  it("creates a separate editor draft when another tab resumes existing work", () => {
    const storage = memoryStorage(), first = createInvestigationStore(() => storage);
    const original = first.getState().createInvestigation("MSFT", content({ workingView: "First editor" }))!;
    const second = createInvestigationStore(() => storage), resumed = second.getState().resumeDraft(original)!;
    second.getState().updateDraft(resumed, { workingView: "Second editor" });
    first.getState().hydrate();
    expect([resumed !== original, first.getState().drafts[original].content.workingView, first.getState().drafts[resumed].content.workingView])
      .toEqual([true, "First editor", "Second editor"]);
  });

  it("reopens an unchanged restored draft in the same editor without creating another duplicate draft", () => {
    const storage = memoryStorage(), original = createInvestigationStore(() => storage);
    const firstId = original.getState().createInvestigation("MSFT", content())!;
    const restored = createInvestigationStore(() => storage);
    const resumed = restored.getState().resumeDraft(firstId)!;
    const repeated = restored.getState().resumeDraft(firstId)!;
    expect([repeated, Object.keys(restored.getState().drafts).length]).toEqual([resumed, 2]);
  });

  it("preserves both branches when one version write interleaves with another editor's explicit save", () => {
    const storage = memoryStorage(), first = createInvestigationStore(() => storage);
    const originalDraft = first.getState().createInvestigation("MSFT", content())!;
    const parent = first.getState().saveUpdate(originalDraft).versionId!;
    const second = createInvestigationStore(() => storage);
    const leftDraft = first.getState().reviseVersion(parent)!, rightDraft = second.getState().reviseVersion(parent)!;
    first.getState().updateDraft(leftDraft, { workingView: "Left branch" });
    second.getState().updateDraft(rightDraft, { workingView: "Right branch" });
    const write = storage.setItem.bind(storage);
    let interleaved = false, rightId: string | undefined;
    vi.spyOn(storage, "setItem").mockImplementation((key, raw) => {
      if (!interleaved && key.startsWith(INVESTIGATION_VERSION_PREFIX)) {
        interleaved = true; rightId = second.getState().saveUpdate(rightDraft).versionId;
      }
      write(key, raw);
    });
    const left = first.getState().saveUpdate(leftDraft);
    first.getState().hydrate(); second.getState().hydrate();
    const restored = createInvestigationStore(() => storage).getState();
    const view = investigationViews(restored.drafts, restored.versions)[0];
    expect([interleaved, left.status, view.hasConcurrentUpdates, view.headVersionIds.sort(),
      view.versions.filter((record) => record.generation === 2).map((record) => record.content.workingView).sort()])
      .toEqual([true, "conflict", true, [left.versionId!, rightId!].sort(), ["Left branch", "Right branch"]]);
  });

  it("keeps a failed immutable update exportable and retries the same record without losing later draft edits", () => {
    const storage = memoryStorage(), store = createInvestigationStore(() => storage);
    const draft = store.getState().createInvestigation("MSFT", content({ workingView: "Attempted V1" }))!;
    const write = storage.setItem.bind(storage);
    const failure = vi.spyOn(storage, "setItem").mockImplementation((key, raw) => {
      if (key.startsWith(INVESTIGATION_VERSION_PREFIX)) throw new DOMException("Full", "QuotaExceededError");
      write(key, raw);
    });
    const result = store.getState().saveUpdate(draft), id = result.versionId!;
    const pending = structuredClone(store.getState().versions[id]);
    store.getState().updateDraft(draft, { workingView: "Later unsaved view" });
    const before = [result.status, store.getState().persistence[id], storage.getItem(INVESTIGATION_VERSION_PREFIX + id),
      investigationMarkdown(store.getState().versions[id], "unsaved").includes("Save status: Unsaved work in this tab")];
    failure.mockRestore(); store.getState().retryPersistence();
    expect([before, store.getState().versions[id], store.getState().persistence[id], store.getState().drafts[draft].content.workingView,
      Object.keys(store.getState().versions).length]).toEqual([["unsaved", "unsaved", null, true], pending, "saved", "Later unsaved view", 1]);
  });

  it("retains entered draft text through failed storage writes and confirms it only after a successful retry", () => {
    const storage = memoryStorage(), store = createInvestigationStore(() => storage);
    const failure = vi.spyOn(storage, "setItem").mockImplementation(() => { throw new DOMException("Denied", "SecurityError"); });
    const draft = store.getState().createInvestigation("MSFT", content({ workingView: "Do not lose this thought" }))!;
    store.getState().hydrate();
    const before = [store.getState().drafts[draft].content.workingView, store.getState().persistence[draft]];
    failure.mockRestore(); store.getState().retryPersistence();
    expect([before, createInvestigationStore(() => storage).getState().drafts[draft].content.workingView, store.getState().persistence[draft]])
      .toEqual([["Do not lose this thought", "unsaved"], "Do not lose this thought", "saved"]);
  });

  it("keeps a known revision unconfirmed while storage reads fail and restores confirmation without inventing a new revision", () => {
    const storage = memoryStorage(), store = createInvestigationStore(() => storage);
    const draft = store.getState().createInvestigation("MSFT", content())!;
    const id = store.getState().saveUpdate(draft).versionId!;
    const original = structuredClone(store.getState().versions[id]);
    const read = vi.spyOn(storage, "getItem").mockImplementation(() => { throw new Error("Unreadable storage"); });
    store.getState().hydrate();
    const before = [store.getState().versions[id], store.getState().persistence[id], store.getState().reviseVersion(id)];
    read.mockRestore(); store.getState().hydrate();
    expect([before, store.getState().persistence[id], Object.keys(store.getState().versions).length]).toEqual([[original, "unconfirmed", null], "saved", 1]);
  });

  it("leaves corrupted saved bytes untouched and preserves unrelated valid investigations", () => {
    const storage = memoryStorage(), store = createInvestigationStore(() => storage);
    const draft = store.getState().createInvestigation("MSFT", content())!;
    const id = store.getState().saveUpdate(draft).versionId!;
    const other = store.getState().createInvestigation("AAPL", content({ title: "Unrelated Apple" }))!;
    const original = structuredClone(store.getState().versions[id]);
    storage.setItem(INVESTIGATION_VERSION_PREFIX + id, "{corrupt-version");
    store.getState().hydrate(); store.getState().retryPersistence();
    expect([storage.getItem(INVESTIGATION_VERSION_PREFIX + id), store.getState().versions[id], store.getState().persistence[id],
      store.getState().drafts[other].content.title, store.getState().issues.length > 0])
      .toEqual(["{corrupt-version", original, "unconfirmed", "Unrelated Apple", true]);
  });

  it("preserves a missing-parent child for inspection while refusing to treat its ancestry as confirmed", () => {
    const storage = memoryStorage();
    const child = version("missing-parent-child", { parentVersionIds: ["absent-parent"], generation: 2 });
    storage.setItem(INVESTIGATION_VERSION_PREFIX + child.id, JSON.stringify(child));
    const store = createInvestigationStore(() => storage);
    expect([store.getState().versions[child.id], store.getState().persistence[child.id], store.getState().reviseVersion(child.id)])
      .toEqual([child, "unconfirmed", null]);
  });

  it("does not erase legacy research while creating and discarding a personal investigation draft", () => {
    const storage = memoryStorage();
    const legacy = '{"notes":{"MSFT":"Earlier saved notebook"},"pins":[]}';
    storage.setItem("fa-research-v1", legacy);
    const store = createInvestigationStore(() => storage);
    const draft = store.getState().createInvestigation("MSFT", content())!;
    store.getState().discardDraft(draft);
    expect([storage.getItem("fa-research-v1"), createResearchStore(() => storage).getState().notes.MSFT,
      JSON.parse(storage.getItem(INVESTIGATION_DRAFT_PREFIX + draft)!).deleted]).toEqual([legacy, "Earlier saved notebook", true]);
  });

  it("does not silently lose a readable stored record whose identifier matches a JavaScript prototype property", () => {
    const storage = memoryStorage(), record = version("__proto__");
    storage.setItem(INVESTIGATION_VERSION_PREFIX + record.id, JSON.stringify(record));
    const state = createInvestigationStore(() => storage).getState();
    const visiblyRetained = Object.values(state.versions).some((candidate) => candidate.id === record.id);
    expect(visiblyRetained || state.issues.length > 0).toBe(true);
  });
});
