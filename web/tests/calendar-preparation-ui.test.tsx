import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CalendarResearchAction } from "../src/features/research/CalendarResearchAction";
import { CalendarPreparationSection } from "../src/features/research/CalendarPreparationSection";
import { InvestigationsSection } from "../src/features/research/InvestigationsSection";
import { createInvestigationStore } from "../src/features/research/investigationStore";
import { createCalendarPreparation, associateCalendarPublication, recordCalendarScheduleObservation } from "../src/features/research/calendarPreparation";
import { snapshotCalendarEvent } from "../src/features/research/calendarSnapshot";
import { emptyInvestigationContent, type InvestigationContent } from "../src/features/research/investigationModels";
import { snapshotEconomicRelease } from "../src/features/research/economicSnapshot";
import { createResearchPin, useResearchStore } from "../src/features/research/store";
import { useInvestigationNavigation } from "../src/features/research/investigationNavigation";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";
import type { CalendarOut, EconomicEvent, EarningsEvent } from "../src/features/calendar/models";
import type { EconomicReleasesOut } from "../src/features/economic-releases/models";
import type { ReportedEarningsEvent, ReportedEarningsOut } from "../src/features/reported-earnings/models";
import sources from "./fixtures/economic-investigation-responses.json";

let store: ReturnType<typeof createInvestigationStore>;
const documentOpen = vi.hoisted(() => vi.fn());
vi.mock("../src/features/documents/state", () => ({ openDocument: documentOpen }));
vi.mock("../src/features/research/investigationStore", async (importOriginal) => {
  const original = await importOriginal<typeof import("../src/features/research/investigationStore")>();
  return { ...original, useInvestigationStore: Object.assign(() => store(), { getState: () => store.getState() }) };
});
const checked = "2026-09-07T12:00:00Z";
const ask = vi.fn().mockResolvedValue(undefined);
const originalAsk = useChatStore.getState().ask;
function economic(patch: Partial<EconomicEvent> = {}): EconomicEvent {
  return { id: "ppi-schedule", date: "2026-08-14", time: "08:30", title: "Producer Price Index", agency: "BLS", importance: "high", previous: null,
    description: "Retained scheduled release fixture", topic: "inflation", exposed_tickers: [], source_url: "https://www.bls.gov/schedule/", ...patch };
}
function earnings(patch: Partial<EarningsEvent> = {}): EarningsEvent {
  return { id: "earnings-schedule", ticker: "TSLA", company: "Tesla, Inc.", date: "2026-07-20", date_end: "2026-07-21", time: "Time unannounced", fiscal_period: "Period unannounced", status: "expected",
    context_period: null, revenue_b: null, revenue_yoy: null, eps: null, growth_streak: null, new_risks: null, expected_filings: null,
    source_url: "https://example.com/calendar", ...patch };
}
function schedule(event: EconomicEvent | EarningsEvent = economic()): CalendarOut {
  return { earnings: "ticker" in event ? [event] : [], economic: "ticker" in event ? [] : [event], source: "Isolated schedule fixture", availability: "healthy", is_synthetic: true,
    message: "Bounded example source coverage", as_of: "2026-07-03", timezone: "America/New_York" };
}
function plan(event: EconomicEvent | EarningsEvent = economic()) {
  return createCalendarPreparation(snapshotCalendarEvent("ticker" in event ? "earnings" : "economic", event, schedule(event))!, "Will the published evidence change my view?");
}
function response(family: "ppi" | "employment" | "michigan_sentiment" = "ppi") {
  return structuredClone(sources.responses[family]) as unknown as EconomicReleasesOut;
}
function reported(): ReportedEarningsEvent {
  return { id: "reported-tsla", ticker: "TSLA", company: "Tesla, Inc.", title: "Quarterly financial results", date: "2026-07-22", date_basis: "filing_date",
    release_date: null, filing_date: "2026-07-22", fiscal_period: "Q2 2026", release_time: null, chunk_id: 109970,
    source_excerpt: "Release date was not established in this retained passage.", date_note: "Filing date places this event. Release time is unverified.", can_read: true,
    source: { ticker: "TSLA", company: "Tesla, Inc.", cik: 1318605, accession: "0001628280-26-001234", form: "8-K", filing_date: "2026-07-22", report_date: null,
      document_id: 10997, filename: "exhibit991.htm", doc_type: "EX-99.1", source_url: "https://www.sec.gov/Archives/edgar/data/1318605/000162828026001234/exhibit991.htm" } };
}
function reportedResponse(event = reported()): ReportedEarningsOut {
  return { tickers: [event.ticker], events: [event], source: "Isolated indexed exhibit fixture", is_synthetic: true, availability: "healthy", checked_at: checked,
    coverage_note: "Only this exhibit is retained.", message: "One event", missing_tickers: [], more_available: false };
}
const openSchedule = () => fireEvent.click(screen.getByText("Prepare an investigation for this event"));
const openPublication = () => fireEvent.click(screen.getByText("Associate this publication with a preparation"));
function selectTarget(id: string, preparation = "new") {
  fireEvent.change(screen.getByRole("combobox", { name: "Preparation investigation" }), { target: { value: store.getState().drafts[id].investigationId } });
  fireEvent.change(screen.getByRole("combobox", { name: "Preparation working draft" }), { target: { value: `draft:${id}` } });
  fireEvent.change(screen.getByRole("combobox", { name: "Calendar preparation" }), { target: { value: preparation } });
}
function selectNew(title = "Rates and demand") {
  fireEvent.change(screen.getByRole("combobox", { name: "Preparation investigation" }), { target: { value: "new" } });
  fireEvent.change(screen.getByRole("textbox", { name: "New preparation investigation title" }), { target: { value: title } });
}
beforeEach(() => {
  localStorage.clear(); vi.useFakeTimers(); vi.setSystemTime("2026-09-08T12:00:00Z"); vi.clearAllMocks();
  store = createInvestigationStore(); useInvestigationNavigation.getState().select(null);
  useAppStore.setState({ ticker: "MSFT", watchlist: ["MSFT", "AAPL", "TSLA"] });
  useChatStore.getState().reset(); useChatStore.setState({ ask, filingScopeSupported: true, streaming: false });
  useResearchStore.setState({ pins: [], answers: [] });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.useRealTimers(); useChatStore.setState({ ask: originalAsk }); });

describe("calendar preparation and follow-through UI", () => {
  it("creates a named economic preparation only for the explicitly selected company without a research request", () => {
    const event = economic(); render(<CalendarResearchAction source={{ kind: "schedule", eventKind: "economic", event, data: schedule(event) }} />); openSchedule();
    fireEvent.change(screen.getByRole("combobox", { name: "Preparation company" }), { target: { value: "AAPL" } });
    selectNew(); fireEvent.change(screen.getByRole("textbox", { name: "First preparation question" }), { target: { value: "Will input prices pressure demand?" } });
    fireEvent.click(screen.getByRole("button", { name: "Create preparation and open draft" }));
    const draft = Object.values(store.getState().drafts)[0];
    expect([draft.ticker, draft.content.title, draft.content.question, draft.content.calendarPreparations?.[0].questions[0].text, draft.content.calendarPreparations?.[0].event.event,
      useInvestigationNavigation.getState().selection?.draftId, ask.mock.calls.length]).toEqual(["AAPL", "Rates and demand", "Will input prices pressure demand?", "Will input prices pressure demand?", event, draft.id, 0]);
  });

  it("fixes earnings to its issuer and requires an exact draft and new preparation selection", () => {
    store.getState().createInvestigation("MSFT", { title: "Other company" });
    const first = store.getState().createInvestigation("TSLA", { title: "Margins" })!;
    const second = store.getState().createInvestigation("TSLA", { title: "Deliveries" })!;
    const event = earnings(); render(<CalendarResearchAction source={{ kind: "schedule", eventKind: "earnings", event, data: schedule(event) }} />); openSchedule();
    expect(screen.queryByRole("combobox", { name: "Preparation company" })).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole("combobox", { name: "Preparation investigation" }), { target: { value: store.getState().drafts[second].investigationId } });
    expect(screen.getByRole("button", { name: "Record schedule observation and open draft" })).toBeDisabled();
    selectTarget(second); fireEvent.click(screen.getByRole("button", { name: "Create preparation and open draft" }));
    expect([store.getState().drafts[first].content.calendarPreparations, store.getState().drafts[second].content.calendarPreparations?.[0].event.event]).toEqual([undefined, event]);
  });

  it("retains the original estimate and adds a changed schedule only as an explained client observation", () => {
    const original = plan(earnings()), id = store.getState().createInvestigation("TSLA", { calendarPreparations: [original] })!;
    const event = earnings({ id: "later-source-id", date: "2026-07-24", date_end: null });
    render(<CalendarResearchAction source={{ kind: "schedule", eventKind: "earnings", event, data: schedule(event) }} />); openSchedule(); selectTarget(id, original.id);
    expect(screen.getByRole("button", { name: "Record schedule observation and open draft" })).toBeDisabled();
    fireEvent.change(screen.getByRole("textbox", { name: "My schedule observation explanation" }), { target: { value: "I selected a later schedule; this does not prove a publisher change." } });
    fireEvent.click(screen.getByRole("button", { name: "Record schedule observation and open draft" }));
    const next = store.getState().drafts[id].content.calendarPreparations![0];
    expect([next.event, next.scheduleObservations[0].snapshot.event]).toEqual([original.event, event]);
  });

  it("requires a publication explanation and existing preparation while leaving every question open", () => {
    const original = plan(), id = store.getState().createInvestigation("MSFT", { calendarPreparations: [original] })!;
    const data = response(); render(<CalendarResearchAction source={{ kind: "economic", release: data.releases[0], data }} />); openPublication();
    expect(screen.queryByRole("option", { name: "New named investigation" })).not.toBeInTheDocument();
    selectTarget(id, original.id); expect(screen.getByRole("button", { name: "Associate publication and open draft" })).toBeDisabled();
    fireEvent.change(screen.getByRole("textbox", { name: "My publication association explanation" }), { target: { value: "I will compare this printed release with my expectation." } });
    fireEvent.click(screen.getByRole("button", { name: "Associate publication and open draft" }));
    const next = store.getState().drafts[id].content.calendarPreparations![0];
    expect([next.publications[0].association, next.publications[0].snapshot.kind, next.questions[0].reviewStatus, next.questions[0].publicationIds, ask.mock.calls.length])
      .toEqual(["client_association", "economic", "open", [], 0]);
  });

  it("rejects a different release family before creating any resumed draft", () => {
    const original = plan(), id = store.getState().createInvestigation("MSFT", { calendarPreparations: [original] })!;
    store = createInvestigationStore(); const data = response("employment");
    render(<CalendarResearchAction source={{ kind: "economic", release: data.releases[0], data }} />); openPublication(); selectTarget(id, original.id);
    fireEvent.change(screen.getByRole("textbox", { name: "My publication association explanation" }), { target: { value: "This is a different family." } });
    fireEvent.click(screen.getByRole("button", { name: "Associate publication and open draft" }));
    expect([Object.keys(store.getState().drafts).length, store.getState().drafts[id].content.calendarPreparations![0].publications.length, screen.getByRole("status").textContent])
      .toEqual([1, 0, "This publication belongs to a different economic release family."]);
  });

  it("guards per-question assessment and reopens the saved original and reviewed update without fresh requests", () => {
    const original = plan(), id = store.getState().createInvestigation("MSFT", { title: "Input prices", calendarPreparations: [original] })!;
    const first = store.getState().saveUpdate(id).versionId!;
    const data = response(), publication = { kind: "economic" as const, economic: snapshotEconomicRelease(data.releases[0], data)! };
    store.getState().updateDraft(id, { calendarPreparations: [associateCalendarPublication(original, publication, "I selected this printed release.")!] });
    useInvestigationNavigation.getState().select({ investigationId: store.getState().drafts[id].investigationId, draftId: id });
    const view = render(<InvestigationsSection ticker="MSFT" />);
    const question = within(screen.getByRole("article", { name: "Preparation question 1" }));
    expect(question.getByRole("option", { name: /^Addressed$/ })).toBeDisabled();
    fireEvent.change(question.getByRole("textbox", { name: "My review after the event" }), { target: { value: "The source distinguishes monthly and annual measures." } });
    fireEvent.click(question.getByRole("checkbox", { name: /^Publication 1:/ }));
    expect(question.getByRole("option", { name: "Partly addressed" })).toBeDisabled();
    fireEvent.change(question.getByRole("textbox", { name: "What remains to investigate" }), { target: { value: "Company pricing exposure still needs evidence." } });
    fireEvent.change(question.getByRole("combobox", { name: "My review status" }), { target: { value: "partly_addressed" } });
    fireEvent.click(question.getByRole("checkbox", { name: /^Publication 1:/ }));
    expect(question.getByRole("checkbox", { name: /^Publication 1:/ })).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Save update" }));
    const second = useInvestigationNavigation.getState().selection!.versionId!;
    view.unmount(); store = createInvestigationStore(); render(<InvestigationsSection ticker="MSFT" />);
    expect([store.getState().versions[first].content.calendarPreparations![0].publications.length,
      store.getState().versions[second].content.calendarPreparations![0].questions[0].reviewStatus,
      screen.getByText("My review status: Partly addressed").textContent, ask.mock.calls.length]).toEqual([0, "partly_addressed", "My review status: Partly addressed", 0]);
    expect(screen.queryByRole("combobox", { name: "My review status" })).not.toBeInTheDocument();
  });

  it("keeps a referenced attachment until its question is deliberately removed while preserving the saved version", () => {
    const pin = createResearchPin({ n: "F1", ticker: "MSFT", header: "Revenue", value: 10, unit: "USD", evidence_span: { kind: "structured_fact", value: 10, unit: "USD" } }, () => null, false)!;
    const original = plan(); original.questions[0].priorAttachmentIds = ["prior-source"];
    const id = store.getState().createInvestigation("MSFT", { attachments: [{ id: "prior-source", stance: "context", note: "", snapshot: { kind: "pin", pin } }], calendarPreparations: [original] })!;
    const saved = store.getState().saveUpdate(id).versionId!;
    useInvestigationNavigation.getState().select({ investigationId: store.getState().drafts[id].investigationId, draftId: id }); render(<InvestigationsSection ticker="MSFT" />);
    expect(screen.queryByRole("button", { name: "Remove attachment from draft" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Remove question from draft" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove attachment from draft" }));
    expect([store.getState().drafts[id].content.attachments.length, store.getState().versions[saved].content.attachments.length,
      store.getState().versions[saved].content.calendarPreparations![0].questions[0].priorAttachmentIds]).toEqual([0, 1, ["prior-source"]]);
  });

  it("shows a destination changed by another editor and requires another explicit action", () => {
    const external = store, id = store.getState().createInvestigation("MSFT", { question: "Original question" })!;
    store = createInvestigationStore(); const event = economic();
    render(<CalendarResearchAction source={{ kind: "schedule", eventKind: "economic", event, data: schedule(event) }} />); openSchedule(); selectTarget(id);
    external.getState().updateDraft(id, { question: "Changed destination question" });
    fireEvent.click(screen.getByRole("button", { name: "Create preparation and open draft" }));
    expect([Object.keys(store.getState().drafts).length, store.getState().drafts[id].content.calendarPreparations, screen.getByText(/Selected question:/).parentElement?.textContent])
      .toEqual([1, undefined, "Selected question: Changed destination question"]);
    expect(screen.getByRole("status")).toHaveTextContent("changed since it was displayed");
    fireEvent.click(screen.getByRole("button", { name: "Create preparation and open draft" }));
    const selected = store.getState().drafts[useInvestigationNavigation.getState().selection!.draftId!];
    expect([selected.content.question, selected.content.calendarPreparations?.length]).toEqual(["Changed destination question", 1]);
  });

  it("discloses an edited retained clone before adding a preparation to it", () => {
    const id = store.getState().createInvestigation("MSFT", { question: "Historical question" })!;
    store = createInvestigationStore(); const clone = store.getState().resumeDraft(id)!; store.getState().updateDraft(clone, { question: "Later edited question" });
    const event = economic(); render(<CalendarResearchAction source={{ kind: "schedule", eventKind: "economic", event, data: schedule(event) }} />); openSchedule(); selectTarget(id);
    fireEvent.click(screen.getByRole("button", { name: "Create preparation and open draft" }));
    expect(screen.getByRole("status")).toHaveTextContent("later edits");
    expect([store.getState().drafts[id].content.calendarPreparations, store.getState().drafts[clone].content.calendarPreparations]).toEqual([undefined, undefined]);
    fireEvent.click(screen.getByRole("button", { name: "Create preparation and open draft" }));
    expect([store.getState().drafts[clone].content.question, store.getState().drafts[clone].content.calendarPreparations?.length]).toEqual(["Later edited question", 1]);
  });

  it("requires a new action when only the selected draft ancestry changed", () => {
    const external = store, id = store.getState().createInvestigation("MSFT", { question: "Same question" })!;
    store = createInvestigationStore(); const event = economic();
    render(<CalendarResearchAction source={{ kind: "schedule", eventKind: "economic", event, data: schedule(event) }} />); openSchedule(); selectTarget(id);
    external.getState().saveUpdate(id);
    fireEvent.click(screen.getByRole("button", { name: "Create preparation and open draft" }));
    expect([Object.keys(store.getState().drafts).length, store.getState().drafts[id].content.calendarPreparations, screen.getByRole("status").textContent])
      .toEqual([1, undefined, expect.stringContaining("changed since it was displayed")]);
  });

  it("edits only personal association explanations while retaining original selected sources and timestamps", () => {
    const data = response(), original = plan(), event = economic({ date: "2026-08-15", time: null });
    const withPublication = associateCalendarPublication(original, { kind: "economic", economic: snapshotEconomicRelease(data.releases[0], data)! }, "Original association")!;
    const prepared = recordCalendarScheduleObservation(withPublication, snapshotCalendarEvent("economic", event, schedule(event))!, "Original observation")!;
    const id = store.getState().createInvestigation("MSFT", { calendarPreparations: [prepared] })!, version = store.getState().saveUpdate(id).versionId!;
    useInvestigationNavigation.getState().select({ investigationId: store.getState().drafts[id].investigationId, draftId: id }); render(<InvestigationsSection ticker="MSFT" />);
    fireEvent.click(screen.getByText(/^Publication 1 ·/)); fireEvent.click(screen.getByText(/^Schedule observation 1 ·/));
    fireEvent.change(screen.getByRole("textbox", { name: "My association explanation" }), { target: { value: "Reconsidered association" } });
    fireEvent.change(screen.getByRole("textbox", { name: "My schedule observation explanation" }), { target: { value: "Reconsidered observation" } });
    const changed = store.getState().drafts[id].content.calendarPreparations![0];
    expect([changed.publications[0], changed.scheduleObservations[0], store.getState().versions[version].content.calendarPreparations![0]])
      .toEqual([{ ...prepared.publications[0], note: "Reconsidered association" }, { ...prepared.scheduleObservations[0], note: "Reconsidered observation" }, prepared]);
  });

  it.each(["new", "restored"])("rejects an oversized %s preparation before leaving an orphan draft", (mode) => {
    const id = mode === "restored" ? store.getState().createInvestigation("MSFT", { title: "Existing question" })! : null;
    if (id) store = createInvestigationStore();
    const event = economic({ description: "S".repeat(3_975_000) }), data = schedule(event);
    expect(snapshotCalendarEvent("economic", event, data)).not.toBeNull();
    render(<CalendarResearchAction source={{ kind: "schedule", eventKind: "economic", event, data }} />); openSchedule();
    if (id) selectTarget(id); else selectNew("Keep this name");
    fireEvent.change(screen.getByRole("textbox", { name: "First preparation question" }), { target: { value: "Q".repeat(50_000) } });
    fireEvent.click(screen.getByRole("button", { name: "Create preparation and open draft" })); fireEvent.click(screen.getByRole("button", { name: "Create preparation and open draft" }));
    expect([Object.keys(store.getState().drafts).length, Object.keys(createInvestigationStore().getState().drafts).length, screen.getByRole("textbox", { name: "First preparation question" }).getAttribute("maxlength")])
      .toEqual([id ? 1 : 0, id ? 1 : 0, "50000"]);
    expect(screen.getByRole("status")).toHaveTextContent("No draft was created or changed");
  });

  it("refuses a selected event that is not the exact response member", () => {
    const event = economic(); render(<CalendarResearchAction source={{ kind: "schedule", eventKind: "economic", event, data: schedule(economic({ date: "2026-08-15" })) }} />); openSchedule(); selectNew();
    fireEvent.click(screen.getByRole("button", { name: "Create preparation and open draft" }));
    expect([Object.keys(store.getState().drafts).length, screen.getByRole("status").textContent]).toEqual([0, expect.stringContaining("could not be captured")]);
  });

  it("retains the indexed exhibit identity and exposes explicit scoped source actions without asking on inspection", () => {
    const original = plan(earnings()), event = reported();
    const id = store.getState().createInvestigation("TSLA", { calendarPreparations: [original] })!;
    render(<CalendarResearchAction source={{ kind: "earnings", event, data: reportedResponse(event) }} />); openPublication(); selectTarget(id, original.id);
    fireEvent.change(screen.getByRole("textbox", { name: "My publication association explanation" }), { target: { value: "I selected this filed exhibit for review." } });
    fireEvent.click(screen.getByRole("button", { name: "Associate publication and open draft" })); cleanup();
    render(<CalendarPreparationSection content={store.getState().drafts[id].content} />);
    fireEvent.click(screen.getByText("Publication 1 · Quarterly financial results"));
    expect([screen.getByText("Release date not stated").textContent, screen.getByText("Release time not stated").textContent, ask.mock.calls.length]).toEqual(["Release date not stated", "Release time not stated", 0]);
    fireEvent.click(screen.getByRole("button", { name: "Read exact retained exhibit" }));
    expect(documentOpen).toHaveBeenCalledWith({ ticker: "TSLA", accession: event.source.accession, documentId: event.source.document_id, chunkId: event.chunk_id, form: "8-K" });
    act(() => { useChatStore.setState({ filingScopeSupported: false }); }); expect(screen.getByRole("button", { name: "Ask about this filing" })).toBeDisabled();
    act(() => { useChatStore.setState({ filingScopeSupported: true }); }); fireEvent.click(screen.getByRole("button", { name: "Ask about this filing" }));
    expect(ask).toHaveBeenCalledWith(expect.any(String), { ticker: "TSLA", filingScope: { ticker: "TSLA", accessions: [event.source.accession] } });
  });

  it("retains unstated schedule and publication clocks without making a mutable economic page current", () => {
    const event = economic({ id: "michigan", title: "Consumer sentiment", agency: "University of Michigan", topic: "consumer", time: null }), original = plan(event), data = response("michigan_sentiment");
    const economicSnapshot = snapshotEconomicRelease(data.releases[0], data)!;
    const next = associateCalendarPublication(original, { kind: "economic", economic: economicSnapshot }, "Selected homepage capture as context, not a verified event match.")!;
    const content: InvestigationContent = { ...emptyInvestigationContent(), calendarPreparations: [next] };
    const view = render(<CalendarPreparationSection content={content} />);
    fireEvent.click(screen.getByText(/Original schedule ·/)); fireEvent.click(screen.getByText(/^Publication 1 ·/));
    expect(screen.getByText(/Time not stated · America/)).toBeVisible();
    expect(screen.getByText(/does not establish which release is latest now/)).toBeVisible();
    data.releases[0].readings[0].value = 999;
    view.rerender(<CalendarPreparationSection content={content} />);
    expect([content.calendarPreparations![0].publications[0].snapshot, ask.mock.calls.length]).toEqual([{ kind: "economic", economic: economicSnapshot }, 0]);
    expect(screen.getByText(/The publisher updates this homepage/)).toBeVisible();
  });

  it("omits empty read-only preparation sections and labels text limits in an editable question", () => {
    const empty = render(<CalendarPreparationSection content={emptyInvestigationContent()} />); expect(empty.container).toBeEmptyDOMElement(); empty.unmount();
    render(<CalendarPreparationSection content={{ ...emptyInvestigationContent(), calendarPreparations: [plan()] }} onChange={vi.fn()} />);
    expect([screen.getByRole("textbox", { name: "Question to investigate" }).getAttribute("maxlength"), screen.getAllByText(/of 50,000 characters/).length]).toEqual(["50000", 4]);
  });
});
