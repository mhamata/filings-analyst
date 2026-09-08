import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EconomicAttachAction } from "../src/features/research/EconomicAttachAction";
import { EconomicReleaseHistory } from "../src/features/economic-releases/EconomicReleaseHistory";
import { EconomicAttachment } from "../src/features/research/EconomicAttachment";
import { InvestigationsSection } from "../src/features/research/InvestigationsSection";
import { createInvestigationStore } from "../src/features/research/investigationStore";
import { createResearchPin, useResearchStore } from "../src/features/research/store";
import { snapshotEconomicRelease } from "../src/features/research/economicSnapshot";
import { useInvestigationNavigation } from "../src/features/research/investigationNavigation";
import { useEconomicReleaseState } from "../src/features/economic-releases/state";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";
import type { EconomicRelease, EconomicReleasesOut } from "../src/features/economic-releases/models";

let store: ReturnType<typeof createInvestigationStore>;
const query = vi.hoisted(() => vi.fn());
vi.mock("../src/features/economic-releases/useEconomicReleases", () => ({ useEconomicReleases: query }));
vi.mock("../src/features/research/investigationStore", async (importOriginal) => {
  const original = await importOriginal<typeof import("../src/features/research/investigationStore")>();
  return { ...original, useInvestigationStore: Object.assign(() => store(), { getState: () => store.getState() }) };
});

const release: EconomicRelease = {
  id: "gdp-second", family: "gdp", title: "GDP second estimate", published_at: "2026-08-26T12:30:00Z", reference_period_label: "Q2 2026",
  reference_period_start: "2026-04-01", reference_period_end: "2026-06-30", estimate_stage: "second", vintage: "release_snapshot",
  vintage_note: "As printed in the dated release; later revisions differ.", is_latest_release: true,
  readings: [{ id: "real_gdp", label: "Real GDP", value: 1.5, unit: "percent", change_basis: "annualized_qoq", seasonal_adjustment: "seasonally_adjusted",
    prior_period: { value: 2.1, period_label: "Q1 2026", estimate_stage: null, note: "Prior quarter includes revisions." },
    prior_estimate: { value: 1.4, period_label: "Q2 2026", estimate_stage: "advance", note: "An earlier estimate of this quarter." },
    prior_period_unrevised: { value: 2, period_label: "Q1 2026", estimate_stage: null, note: "Prior quarter before revision." },
    source_excerpt: "Real GDP increased at an annual rate of 1.5 percent.", reason: null }],
  source_url: "https://www.bea.gov/news/2026/gdp-second-estimate", source_sha256: "a".repeat(64), retrieved_at: "2026-09-07T12:00:00Z", source_updated_at: null, notes: ["Dated snapshot"],
};
const response = (selected = release, synthetic = false): EconomicReleasesOut => ({ family: selected.family, releases: [selected], source: "BEA · dated releases", source_url: "https://www.bea.gov/news/current-releases",
  is_synthetic: synthetic, availability: "degraded", checked_at: "2026-09-07T12:00:00Z", message: "One listed release retained.", coverage_note: "This is a bounded release history.", more_available: true, notes: ["An earlier page was unavailable at capture."] });
const attachButton = () => screen.getByRole("button", { name: "Attach economic snapshot and open draft" });
function openPicker() { fireEvent.click(screen.getByText("Attach this release to an investigation")); }
function selectTarget(draftId: string) {
  fireEvent.change(screen.getByRole("combobox", { name: "Target investigation" }), { target: { value: store.getState().drafts[draftId].investigationId } });
  fireEvent.change(screen.getByRole("combobox", { name: "Target working draft" }), { target: { value: `draft:${draftId}` } });
}

beforeEach(() => {
  localStorage.clear(); vi.useFakeTimers(); vi.setSystemTime("2026-09-08T12:00:00Z"); vi.clearAllMocks();
  store = createInvestigationStore(); useInvestigationNavigation.getState().select(null);
  useAppStore.setState({ ticker: "MSFT", watchlist: ["MSFT", "AAPL"] });
  useChatStore.getState().reset(); useEconomicReleaseState.setState({ family: "gdp", selected: {} });
  useResearchStore.setState({ pins: [], answers: [] });
  query.mockReturnValue({ data: response(), isLoading: false, isError: false, refetch: vi.fn() });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.useRealTimers(); });

describe("economic release investigation workflow", () => {
  it("requires an exact draft and attaches only to its company question with no model request", () => {
    const first = store.getState().createInvestigation("MSFT", { title: "Cloud", question: "Cloud capacity?" })!;
    const second = store.getState().createInvestigation("MSFT", { title: "Demand", question: "How does growth affect demand?" })!;
    render(<EconomicAttachAction release={release} data={response()} />); openPicker();
    expect(attachButton()).toBeDisabled();
    fireEvent.change(screen.getByRole("combobox", { name: "Target investigation" }), { target: { value: store.getState().drafts[second].investigationId } });
    expect(attachButton()).toBeDisabled();
    fireEvent.change(screen.getByRole("combobox", { name: "Target working draft" }), { target: { value: `draft:${second}` } });
    expect(screen.getByText(/Selected question:/).parentElement).toHaveTextContent("How does growth affect demand?");
    fireEvent.click(attachButton());
    const attachment = store.getState().drafts[second].content.attachments[0];
    expect([store.getState().drafts[first].content.attachments.length, attachment.stance, attachment.snapshot.kind, useInvestigationNavigation.getState().selection?.draftId,
      useAppStore.getState().ticker, useChatStore.getState().questionsAsked]).toEqual([0, "context", "economic", second, "MSFT", 0]);
  });

  it("requires a named new investigation and preserves an explicitly chosen different company", () => {
    render(<EconomicAttachAction release={release} data={response()} />); openPicker();
    fireEvent.change(screen.getByRole("combobox", { name: "Investigation company" }), { target: { value: "AAPL" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Target investigation" }), { target: { value: "new" } });
    expect(attachButton()).toBeDisabled();
    fireEvent.change(screen.getByRole("textbox", { name: "New investigation title" }), { target: { value: "Consumer demand" } });
    fireEvent.change(screen.getByRole("textbox", { name: "New research question" }), { target: { value: "What changes the demand outlook?" } });
    fireEvent.click(attachButton());
    const draft = Object.values(store.getState().drafts)[0], snapshot = draft.content.attachments[0].snapshot;
    expect([draft.ticker, draft.content.title, draft.content.question, snapshot.kind === "economic" && snapshot.economic.provenance.source, useAppStore.getState().ticker])
      .toEqual(["AAPL", "Consumer demand", "What changes the demand outlook?", "BEA · dated releases", "AAPL"]);
  });

  it("does not silently attach to an edited clone when the chosen original draft has different content", () => {
    const original = store.getState().createInvestigation("MSFT", { question: "Original question" })!;
    store = createInvestigationStore(); const clone = store.getState().resumeDraft(original)!;
    store.getState().updateDraft(clone, { question: "Later question" });
    render(<EconomicAttachAction release={release} data={response()} />); openPicker(); selectTarget(original); fireEvent.click(attachButton());
    expect([store.getState().drafts[original].content.attachments.length, store.getState().drafts[clone].content.attachments.length,
      screen.getByRole("combobox", { name: "Target working draft" })]).toEqual([0, 0, expect.objectContaining({ value: `draft:${clone}` })]);
    expect(screen.getByRole("status")).toHaveTextContent("No release was attached yet");
    fireEvent.click(attachButton());
    expect([store.getState().drafts[clone].content.attachments.length, store.getState().drafts[clone].content.question]).toEqual([1, "Later question"]);
  });

  it("retains the selected vintage and all revisions after newer data arrives and the investigation reloads", () => {
    const id = store.getState().createInvestigation("MSFT", { title: "Growth view", question: "What changed?" })!;
    const live = render(<EconomicReleaseHistory />); openPicker(); selectTarget(id); fireEvent.click(attachButton());
    const snapshot = store.getState().drafts[id].content.attachments[0].snapshot;
    let update = "";
    act(() => { update = store.getState().saveUpdate(id).versionId!; });
    query.mockReturnValue({ data: response({ ...release, readings: [{ ...release.readings[0], value: 9.9 }], retrieved_at: "2026-09-08T12:00:00Z" }), isLoading: false, isError: false });
    live.rerender(<EconomicReleaseHistory />); expect(screen.getByText("9.9%")).toBeVisible(); live.unmount();
    store = createInvestigationStore();
    useInvestigationNavigation.getState().select({ investigationId: store.getState().versions[update].investigationId, versionId: update });
    const callsBefore = query.mock.calls.length;
    render(<InvestigationsSection ticker="MSFT" />);
    const attached = within(screen.getByRole("article", { name: "Attached economic release: GDP second estimate" }));
    fireEvent.click(attached.getByText("Read complete attached snapshot"));
    expect([attached.getByText("1.5%").textContent, attached.queryByText("9.9%"), query.mock.calls.length - callsBefore,
      store.getState().versions[update].content.attachments[0].snapshot, useChatStore.getState().questionsAsked]).toEqual(["1.5%", null, 0, snapshot, 0]);
    expect(attached.getByText(/Prior period before revision/).parentElement).toHaveTextContent("2.0%");
    expect(attached.getByText(/Earlier estimate/).parentElement).toHaveTextContent("1.4%");
    expect(attached.getByText(/At capture:/)).toHaveTextContent("does not establish which release is latest now");
  });

  it("keeps an unstated Michigan publication clock and mutable homepage warning in the embedded snapshot", () => {
    const page: EconomicRelease = { ...release, id: "michigan-page", family: "michigan_sentiment", title: "Michigan sentiment preliminary results",
      published_at: null, published_date: null, publication_basis: "official_page_snapshot", publication_precision: "unknown", reference_period_label: "August 2026",
      reference_period_start: null, reference_period_end: null, reference_period_basis: "reference_month", estimate_stage: "preliminary", vintage: "page_snapshot",
      source_url: "https://www.sca.isr.umich.edu/", readings: [{ ...release.readings[0], id: "sentiment", label: "Consumer sentiment", value: 58.2, unit: "index_points", change_basis: "index_level", seasonal_adjustment: "unspecified", prior_period: null, prior_estimate: null, prior_period_unrevised: null }] };
    const economic = snapshotEconomicRelease(page, response(page))!;
    render(<EconomicAttachment economic={economic} />);
    expect(screen.getByText("Published").nextElementSibling).toHaveTextContent("Publication date/time not stated");
    expect(screen.getByText(/The publisher updates this homepage/)).toBeVisible();
    expect(screen.getByRole("link", { name: "Publisher's current homepage ↗" })).toHaveAttribute("href", page.source_url);
    expect(screen.queryByText(/1970|08:30/)).not.toBeInTheDocument();
  });

  it("separates filing and economic sources without incorrectly labeling the real mixture as synthetic", () => {
    const economic = snapshotEconomicRelease(release, response())!;
    const source = createResearchPin({ n: "F1", ticker: "MSFT", header: "Revenue", value: 10, unit: "USD", evidence_span: { kind: "structured_fact", value: 10, unit: "USD" } }, () => null, false)!;
    const id = store.getState().createInvestigation("MSFT", { title: "Mixed context", attachments: [
      { id: "econ", stance: "context", note: "Macro context", snapshot: { kind: "economic", economic } },
      { id: "filing", stance: "supports", note: "Company result", snapshot: { kind: "pin", pin: source } },
    ] })!;
    useInvestigationNavigation.getState().select({ investigationId: store.getState().drafts[id].investigationId, draftId: id });
    render(<InvestigationsSection ticker="MSFT" />);
    expect(screen.getByRole("button", { name: /Mixed context.*working draft/ })).toHaveTextContent(/Filing.*economic|Economic.*filing/i);
    expect(screen.queryByText(/Synthetic demo snapshot/)).not.toBeInTheDocument();
  });

  it("labels a synthetic economic snapshot visibly and preserves its capture coverage limitation", () => {
    const economic = snapshotEconomicRelease(release, response(release, true))!;
    render(<EconomicAttachment economic={economic} />);
    expect(screen.getByText(/Synthetic economic snapshot/)).toBeVisible();
    fireEvent.click(screen.getByText("Coverage when this snapshot was captured"));
    expect(screen.getByText(/Source status at capture: degraded/)).toBeVisible();
    expect(screen.getByText("An earlier page was unavailable at capture.")).toBeVisible();
  });

  it("keeps the complete attachment available when storage is full without claiming it was saved", () => {
    const id = store.getState().createInvestigation("MSFT", { question: "Retained question" })!;
    render(<EconomicAttachAction release={release} data={response()} />); openPicker(); selectTarget(id);
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("Quota"); });
    fireEvent.click(attachButton());
    expect([store.getState().drafts[id].content.attachments.length, store.getState().persistence[id]]).toEqual([1, "unsaved"]);
    expect(screen.getByRole("status")).toHaveTextContent("save is not confirmed");
  });

  it("refuses a mismatched release response without attaching it elsewhere", () => {
    const id = store.getState().createInvestigation("MSFT")!;
    render(<EconomicAttachAction release={release} data={response({ ...release, title: "Different response member" })} />); openPicker(); selectTarget(id); fireEvent.click(attachButton());
    expect([store.getState().drafts[id].content.attachments.length, Object.keys(store.getState().drafts).length, useChatStore.getState().questionsAsked]).toEqual([0, 1, 0]);
    expect(screen.getByRole("status")).toHaveTextContent("could not be preserved");
  });

  it("requires a new exact selection when the chosen draft disappears", () => {
    const first = store.getState().createInvestigation("MSFT", { title: "Removed target" })!;
    const other = store.getState().createInvestigation("MSFT", { title: "Other target" })!;
    render(<EconomicAttachAction release={release} data={response()} />); openPicker(); selectTarget(first);
    act(() => { store.getState().discardDraft(first); });
    expect(attachButton()).toBeDisabled();
    expect(store.getState().drafts[other].content.attachments).toHaveLength(0);
  });

  it("creates a draft from the explicitly selected saved update while preserving its older snapshot", () => {
    const id = store.getState().createInvestigation("MSFT", { title: "Original view", question: "Earlier question" })!;
    const version = store.getState().saveUpdate(id).versionId!;
    store.getState().updateDraft(id, { question: "Newer working question" });
    render(<EconomicAttachAction release={release} data={response()} />); openPicker();
    fireEvent.change(screen.getByRole("combobox", { name: "Target investigation" }), { target: { value: store.getState().drafts[id].investigationId } });
    fireEvent.change(screen.getByRole("combobox", { name: "Target working draft" }), { target: { value: `version:${version}` } });
    fireEvent.click(attachButton());
    const selected = store.getState().drafts[useInvestigationNavigation.getState().selection!.draftId!];
    expect([selected.content.question, selected.baseVersionIds, selected.content.attachments.length, store.getState().versions[version].content.attachments.length,
      store.getState().drafts[id].content.question]).toEqual(["Earlier question", [version], 1, 0, "Newer working question"]);
  });

  it("does not create orphan investigations when the complete initial attachment exceeds the record limit", () => {
    const largeRelease = { ...release, readings: [{ ...release.readings[0], source_excerpt: "L".repeat(3_980_000) }] };
    const largeResponse = response(largeRelease);
    expect(snapshotEconomicRelease(largeRelease, largeResponse)).not.toBeNull();
    render(<EconomicAttachAction release={largeRelease} data={largeResponse} />); openPicker();
    fireEvent.change(screen.getByRole("combobox", { name: "Target investigation" }), { target: { value: "new" } });
    fireEvent.change(screen.getByRole("textbox", { name: "New investigation title" }), { target: { value: "Keep this title" } });
    const question = "Q".repeat(50_000);
    fireEvent.change(screen.getByRole("textbox", { name: "New research question" }), { target: { value: question } });
    fireEvent.click(attachButton()); fireEvent.click(attachButton());
    expect([Object.keys(store.getState().drafts).length, Object.keys(createInvestigationStore().getState().drafts).length,
      screen.getByRole("textbox", { name: "New investigation title" }), screen.getByRole("textbox", { name: "New research question" })])
      .toEqual([0, 0, expect.objectContaining({ value: "Keep this title" }), expect.objectContaining({ value: question })]);
  });

  it("shows a changed destination question and requires another explicit attach action after hydration", () => {
    const external = store, id = external.getState().createInvestigation("MSFT", { title: "Shared local research", question: "Question shown to the author" })!;
    store = createInvestigationStore();
    render(<EconomicAttachAction release={release} data={response()} />); openPicker(); selectTarget(id);
    external.getState().updateDraft(id, { question: "Question changed by another editor", workingView: "A different conclusion" });
    fireEvent.click(attachButton());
    expect([Object.keys(store.getState().drafts).length, store.getState().drafts[id].content.attachments.length,
      screen.getByText(/Selected question:/).parentElement, useInvestigationNavigation.getState().selection])
      .toEqual([1, 0, expect.objectContaining({ textContent: "Selected question: Question changed by another editor" }), null]);
    expect(screen.getByRole("status")).toHaveTextContent("changed since it was displayed");
    fireEvent.click(attachButton());
    const attached = store.getState().drafts[useInvestigationNavigation.getState().selection!.draftId!];
    expect([attached.content.question, attached.content.workingView, attached.content.attachments.length])
      .toEqual(["Question changed by another editor", "A different conclusion", 1]);
  });
});
