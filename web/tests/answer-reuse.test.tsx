import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AnswerResult, Citation } from "../src/api/answers";
import type { AssistantMessage } from "../src/state/chat";
import { useChatStore } from "../src/state/chat";
import { useAppStore } from "../src/state/store";
import { useEvidenceStore } from "../src/state/evidence";
import { AnswerActions } from "../src/features/chat/AnswerActions";
import { answerText, normalizeSavedAnswer, savedAnswerEvidence, snapshotAnswer } from "../src/features/research/answerSnapshot";
import { ANSWER_PREFIX, createResearchStore, useResearchStore } from "../src/features/research/store";
import { researchMemo } from "../src/features/research/export";
import { SavedAnswerCard } from "../src/features/research/SavedAnswerCard";
import { ResearchPane } from "../src/features/research/ResearchPane";
import answerRendering from "../../tests/fixtures/answer_rendering.json";

vi.mock("../src/features/alerts/AlertsPane", () => ({ AlertsPane: () => null }));
const fixture = (answerRendering as unknown as { cases: { name: string; result: AnswerResult }[] }).cases.find((entry) => entry.name === "demo analysis report")!.result;
const writeText = vi.fn().mockResolvedValue(undefined);
function message(overrides: Partial<AssistantMessage> = {}): AssistantMessage {
  return { id: "answer-original", role: "assistant", pending: false, label: "Done", node: "final", step: 4, draft: 0, words: 0,
    result: structuredClone(fixture), background: null, rating: 0, webRating: 0, ratingError: null, showNegativeFeedback: false,
    question: "Analyze Apple's income statement", ticker: "AAPL", charge: false, enrich: false, ...overrides };
}
const fact = (n = "F1", value = 0): Citation => ({ n, ticker: "AAPL", form: "10-Q", accession: "0000320193-26-000001", period_end: "2026-06-30", value, unit: "USD", header: "Filed revenue", url: "https://www.sec.gov/Archives/source.htm", evidence_span: { kind: "structured_fact" } });
function numeric(citations: Citation[], text = "Revenue was zero [D1]."): AssistantMessage {
  const item = message(); item.result = { ...item.result!, answer: text, report: null, citations, route: "numeric", tickers: ["AAPL"], query_id: 12 }; return item;
}
function memoryStorage(): Storage {
  const values = new Map<string, string>();
  return { get length() { return values.size; }, key: (index) => [...values.keys()][index] ?? null, getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => { values.set(key, value); }, removeItem: (key) => { values.delete(key); }, clear: () => values.clear() };
}

beforeEach(() => {
  vi.restoreAllMocks(); localStorage.clear(); useResearchStore.getState().hydrate(); useChatStore.getState().reset();
  useAppStore.setState({ ticker: "AAPL" }); useEvidenceStore.getState().setBundle(null);
  writeText.mockReset().mockResolvedValue(undefined); Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
});
afterEach(cleanup);

describe("answer snapshots", () => {
  it("copies span-only formulas, nested inputs, exact zero and filing identities", () => {
    const saved = snapshotAnswer(numeric([{ n: "D1", ticker: "AAPL", evidence_span: { kind: "derived_fact", formula: "D2 + F2", inputs: ["D2", "F2"], value: 0, unit: "USD" } },
      { n: "D2", ticker: "AAPL", evidence_span: { kind: "derived_fact", formula: "F1 - F2", inputs: ["F1", "F2"], value: 0, unit: "USD" } }, fact(), fact("F2")]))!;
    const copied = answerText(saved);
    expect([copied.includes("Exact value: 0 USD"), copied.includes("D2 + F2 · Inputs: D2, F2"), copied.includes("F1 - F2 · Inputs: F1, F2"), copied.includes("0000320193-26-000001"), savedAnswerEvidence(saved, "D1")?.citations.map((source) => source.n)]).toEqual([true, true, true, true, ["F1", "F2", "D2", "D1"]]);
  });
  it("keeps missing narrative and formula references explicit without substituting the first fact", () => {
    const saved = snapshotAnswer(numeric([{ n: "D1", ticker: "AAPL", derived: true, formula: "F1 + F9", inputs: ["F1", "F9"] }, fact()], "Answer [D1] [F88]."))!;
    expect([answerText(saved).includes("[F88] Answer reference"), answerText(saved).includes("Source details unavailable for this formula input"), savedAnswerEvidence(saved, "D1"), savedAnswerEvidence(saved, "F88")]).toEqual([true, true, null, null]);
  });
  it("retains conflicting source records without choosing a numeric winner", () => {
    const saved = snapshotAnswer(numeric([fact(), { ...fact(), value: 999 }, { ...fact("F2"), evidence_span: { value: 12 } }], "Answer [F1] [F2]."))!;
    const copied = answerText(saved);
    expect([saved.references.filter((entry) => entry.citation.n === "F1").length, copied.includes("Multiple source records"), copied.includes('"value":[0,12]'), savedAnswerEvidence(saved, "F1"), savedAnswerEvidence(saved, "F2")]).toEqual([2, true, true, null, null]);
  });
  it("withholds evidence navigation for cycles and case-mismatched dependency IDs", () => {
    const cyclic = snapshotAnswer(numeric([{ n: "D1", ticker: "AAPL", derived: true, formula: "D1", inputs: ["D1"] }]))!;
    const mismatched = snapshotAnswer(numeric([{ n: "D1", ticker: "AAPL", derived: true, formula: "f1", inputs: ["f1"] }, fact()]))!;
    expect([savedAnswerEvidence(cyclic, "D1"), savedAnswerEvidence(mismatched, "D1")]).toEqual([null, null]);
  });
  it("retains conflicting document and passage identities and disables navigation", () => {
    const saved = snapshotAnswer(numeric([{ ...fact(), document_id: 10, chunk_id: 101, evidence_span: { document_id: 20, chunk_ids: [202] } }], "Source [F1]"))!;
    expect([savedAnswerEvidence(saved, "F1"), answerText(saved).includes('"document identity":[10,20]'), answerText(saved).includes('"passage identities":[101,[202]]')]).toEqual([null, true, true]);
  });
  it("preserves compatible scalar and collection passage identities in copied and opened sources", () => {
    const saved = snapshotAnswer(numeric([{ ...fact(), document_id: 10, chunk_id: 101, chunk_ids: [101, 102], evidence_span: { document_id: 10, chunk_ids: [102, 101] } }], "Source [F1]"))!;
    expect([savedAnswerEvidence(saved, "F1")?.citations[0].chunk_ids, answerText(saved).includes("Document: 10"), answerText(saved).includes("Passages: 101, 102")]).toEqual([[101, 102], true, true]);
  });
  it("copies and reloads the complete structured report independently of its short introduction", () => {
    const item = message(); item.result!.answer = "Income statement introduction.";
    item.result!.report!.notes = ["Original report data note"];
    const saved = snapshotAnswer(item)!;
    const store = createResearchStore(); store.getState().addAnswer(saved);
    const restored = createResearchStore().getState().answers[0], copied = answerText(restored);
    const source = item.result!.report!.sources![0];
    expect([restored.report, copied.includes(`${source.value} ${source.unit}`), copied.includes(source.period_label!), copied.includes("Chart data"), copied.includes("Original report data note")]).toEqual([item.result!.report, true, true, true, true]);
  });
  it("preserves peer displays and printed zero, dash and missing extracted-table cells", () => {
    const item = message(); const report = item.result!.report!;
    report.peer_table = [{ metric: "revenue", label: "Peer revenue", values: [{ ticker: "MSFT", company: "Microsoft", period_label: "Q2 2026", value: 10, unit: "USD", display: "As reported: ten dollars", evidence_id: "F900" }] }];
    report.tables = [{ key: "Operating detail", scale: "USD millions", columns: ["2026", "2025", "2024", "2023"], rows: [{ label: "Printed values", cells: ["0", "—", null, ""] }] }];
    const saved = snapshotAnswer(item)!, copied = answerText(saved);
    expect([saved.report!.tables, copied.includes("As reported: ten dollars"), copied.includes("0 | — | Unavailable | Blank as printed"), copied.includes("USD millions")]).toEqual([report.tables, true, true, true]);
  });
  it.each(["error", "verification"])("excludes withheld report contents after %s failure", (failure) => {
    const item = message(); item.result!.report!.notes = ["This report must remain withheld"];
    if (failure === "error") item.result!.error_code = "service_error"; else item.result!.verification_failed = true;
    const saved = snapshotAnswer(item)!;
    expect([saved.report, answerText(saved).includes("This report must remain withheld")]).toEqual([null, false]);
  });
  it("saves a report under its resolved company while retaining the original request context", () => {
    const item = message({ ticker: "MSFT" }), saved = snapshotAnswer(item)!;
    expect([saved.ticker, saved.requestTicker, answerText(saved).includes("Original company context: MSFT")]).toEqual(["AAPL", "MSFT", true]);
  });
  it("rejects a foreign-company stored report while withholding an inconsistent newly returned report explicitly", () => {
    const saved = snapshotAnswer(message())!; saved.report!.ticker = "MSFT";
    const item = message(); item.result!.report!.ticker = "MSFT"; const snapshot = snapshotAnswer(item)!;
    expect([normalizeSavedAnswer(saved), snapshot.report, answerText(snapshot).includes("Report omitted: its company identity disagrees")]).toEqual([null, null, true]);
  });
  it("rejects malformed saved report cells without silently normalizing them into missing values", () => {
    const saved = snapshotAnswer(message())!; const malformed = structuredClone(saved) as unknown as { report: { headline: { latest: { value: unknown } }[] } };
    malformed.report.headline[0].latest.value = "100";
    expect(normalizeSavedAnswer(malformed)).toBeNull();
  });
  it.each(["extra-series-value", "short-series", "table-cells", "table-periods", "table-values"])("rejects %s with ambiguous dimensions instead of remapping or dropping values", (kind) => {
    const saved = snapshotAnswer(message())!;
    if (kind === "extra-series-value") Object.values(saved.report!.series)[0].lines[0].values.push(999);
    else if (kind === "short-series") Object.values(saved.report!.series)[0].lines[0].values.pop();
    else saved.report!.tables = [{ key: "test", scale: "USD", columns: ["2026"], column_periods: kind === "table-periods" ? ["2026", "2025"] : ["2026"], rows: [{ label: "Line", cells: kind === "table-cells" ? ["1", "2"] : ["1"], values: kind === "table-values" ? [1, 2] : [1] }] }];
    expect(normalizeSavedAnswer(saved)).toBeNull();
  });
  it("keeps answer HTML and unsafe URLs inert in memo output", () => {
    const saved = snapshotAnswer(numeric([{ ...fact(), url: "javascript:alert(1)" }], "<img src=x onerror=alert(1)> [F1]"))!;
    const exported = researchMemo("AAPL", "Personal note", [], [saved]);
    expect([exported.includes("&lt;img"), exported.includes("javascript:"), exported.includes("Personal note")]).toEqual([true, false, true]);
  });
});

describe("saved answer persistence", () => {
  it("keeps independent answers, pins and notes through unrelated writes in another tab", () => {
    const storage = memoryStorage(), first = createResearchStore(() => storage), second = createResearchStore(() => storage);
    const one = snapshotAnswer(message())!, two = snapshotAnswer(message({ id: "second-answer" }))!;
    first.getState().addAnswer(one); second.getState().setNote("MSFT", "Microsoft notes"); second.getState().addAnswer(two); first.getState().hydrate();
    expect([first.getState().answers.map((answer) => answer.answerId).sort(), first.getState().notes.MSFT]).toEqual([["answer-original", "second-answer"], "Microsoft notes"]);
  });
  it("preserves a pending snapshot through storage failure, hydration and explicit retry", () => {
    const storage = memoryStorage(), store = createResearchStore(() => storage), saved = snapshotAnswer(message())!;
    const write = vi.spyOn(storage, "setItem").mockImplementation(() => { throw new Error("Storage full"); });
    store.getState().addAnswer(saved); store.getState().hydrate();
    expect([store.getState().answers[0], store.getState().unsavedAnswers[saved.id]]).toEqual([saved, true]);
    write.mockRestore(); store.getState().retryPersistence();
    expect([createResearchStore(() => storage).getState().answers[0], store.getState().unsavedAnswers[saved.id]]).toEqual([saved, undefined]);
  });
  it("retains a known snapshot and malformed storage without an implicit repair write", () => {
    const storage = memoryStorage(), store = createResearchStore(() => storage), saved = snapshotAnswer(message())!;
    store.getState().addAnswer(saved); storage.setItem(ANSWER_PREFIX + saved.id, "{unreadable");
    const write = vi.spyOn(storage, "setItem"); store.getState().hydrate(); store.getState().retryPersistence();
    expect([store.getState().answers[0], store.getState().unconfirmedAnswers[saved.id], storage.getItem(ANSWER_PREFIX + saved.id), write.mock.calls.length]).toEqual([saved, true, "{unreadable", 0]);
  });
  it("does not resurrect an answer deleted in another tab during a pending retry", () => {
    const storage = memoryStorage(), first = createResearchStore(() => storage), second = createResearchStore(() => storage), saved = snapshotAnswer(message())!;
    const write = vi.spyOn(storage, "setItem").mockImplementation(() => { throw new Error("Storage full"); }); first.getState().addAnswer(saved); write.mockRestore();
    second.getState().removeAnswer(saved.id); first.getState().retryPersistence();
    expect([first.getState().answers[0], first.getState().unsavedAnswers[saved.id], JSON.parse(storage.getItem(ANSWER_PREFIX + saved.id)!).deleted]).toEqual([saved, true, true]);
  });
  it("deduplicates repeated saves of the same answer without merging different answer identities", () => {
    const store = createResearchStore(), first = snapshotAnswer(message())!, same = snapshotAnswer(message())!, other = snapshotAnswer(message({ id: "other" }))!;
    store.getState().addAnswer(first); store.getState().addAnswer(same); store.getState().addAnswer(other);
    expect(store.getState().answers.map((answer) => answer.answerId).sort()).toEqual(["answer-original", "other"]);
  });
});

describe("answer reuse controls", () => {
  it("does not offer copy or save for a partial streamed answer", () => {
    render(<AnswerActions message={message({ pending: true })} />);
    expect(screen.queryAllByRole("button")).toHaveLength(0);
  });
  it("copies the completed report and its sources only after an explicit click", async () => {
    render(<AnswerActions message={message()} />); expect(writeText).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Copy with citations" }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Answer copied"));
    expect(writeText.mock.calls[0][0]).toContain("Chart data");
  });
  it("reports clipboard rejection without claiming success", async () => {
    writeText.mockRejectedValueOnce(new Error("Clipboard denied")); render(<AnswerActions message={message()} />);
    fireEvent.click(screen.getByRole("button", { name: "Copy with citations" }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("could not be copied"));
  });
  it("reports an unsaved snapshot when storage fails instead of claiming it was saved", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("Storage full"); }); render(<AnswerActions message={message()} />);
    fireEvent.click(screen.getByRole("button", { name: "Save answer" }));
    expect(screen.getByRole("status")).toHaveTextContent("Browser saving did not finish");
  });
  it("reopens saved report source graphs after the conversation is cleared", () => {
    const saved = snapshotAnswer(message())!, source = saved.references.find((entry) => savedAnswerEvidence(saved, String(entry.citation.n)))!;
    render(<SavedAnswerCard answer={saved} unsaved={false} unconfirmed={false} remove={() => {}} />);
    fireEvent.click(screen.getByText("Read saved answer and sources"));
    fireEvent.click(screen.getAllByRole("button", { name: `Open saved source [${source.citation.n}]` })[0]);
    expect([useChatStore.getState().messages.length, useEvidenceStore.getState().bundle?.is_synthetic, useChatStore.getState().evidence]).toEqual([0, true, { answerId: saved.id, n: String(source.citation.n) }]);
  });
  it("shows saved report values and limits answers to the selected company", () => {
    const saved = snapshotAnswer(message())!; useResearchStore.getState().addAnswer(saved); render(<ResearchPane />);
    fireEvent.click(screen.getByText("Read saved answer and sources"));
    expect(within(screen.getByRole("region", { name: "Saved report" })).getAllByRole("table").length).toBeGreaterThan(0);
    act(() => useAppStore.setState({ ticker: "MSFT" }));
    expect(screen.queryByRole("region", { name: "Saved report" })).toBeNull();
  });
  it("shows compact saved-report values until exact values are requested while keeping copy and storage unchanged", () => {
    const item = message(); const report = item.result!.report!;
    report.headline = [{ key: "margin", label: "Margin precision", latest: { value: 0.160766999, unit: "ratio", period_label: "Q2 2026", evidence_id: null }, prior: null, change: { value: -0.3000000000000007, unit: "pp" } }];
    report.series = {}; report.sources = [];
    const saved = snapshotAnswer(item)!, original = JSON.stringify(saved), copied = answerText(saved);
    render(<SavedAnswerCard answer={saved} unsaved={false} unconfirmed={false} remove={() => {}} />);
    fireEvent.click(screen.getByText("Read saved answer and sources"));
    const region = screen.getByRole("region", { name: "Saved report" });
    expect([region.textContent?.includes("16.1%"), region.textContent?.includes("-0.3 pp"), region.textContent?.includes("0.160766999")]).toEqual([true, true, false]);
    fireEvent.click(within(region).getByRole("checkbox", { name: "Show exact values" }));
    expect(region).toHaveTextContent("16.1% (0.160766999 ratio)");
    expect(region).toHaveTextContent("-0.3 pp (-0.3000000000000007 pp)");
    fireEvent.click(within(region).getByRole("checkbox", { name: "Show exact values" }));
    expect([region.textContent?.includes("0.160766999"), answerText(saved), JSON.stringify(saved), copied.includes("0.160766999 ratio")]).toEqual([false, copied, original, true]);
  });
});
