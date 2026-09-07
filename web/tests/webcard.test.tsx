// The web card renders the presentation's units, sources and follow-ups;
// a provisional card streams in without them and is parsed the same way.
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import answerRendering from "../../tests/fixtures/answer_rendering.json";
import { rateBackground, type AnswerResult, type Enrichment, type Presentation } from "../src/api/answers";
import { WebCard } from "../src/features/webcard/WebCard";
import { EMPTY_BUDGET_NOTE, parseUnits, splitUnits, webInlines, webSearchUrl } from "../src/features/webcard/units";
import { useChatStore, type AssistantMessage } from "../src/state/chat";

vi.mock("../src/api/answers", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/api/answers")>();
  return { ...actual, rateBackground: vi.fn(async () => ({ saved: true })) };
});

interface FixtureCase {
  name: string;
  result: AnswerResult;
  presentation: Presentation;
}

// The fixture the Python side exports; its literal JSON type is widened to the contract types.
const fixture = answerRendering as unknown as { cases: FixtureCase[] };
const webCase = fixture.cases.find((candidate) => candidate.name === "web background with a who-is line, dates and follow-ups") as FixtureCase;

function seed(id: string, result: AnswerResult): void {
  const message: AssistantMessage = {
    id,
    role: "assistant",
    pending: false,
    label: "Done",
    node: "finish",
    step: 4,
    draft: 1,
    words: 0,
    result,
    background: null,
    rating: 0,
    webRating: 0,
    ratingError: null,
    showNegativeFeedback: false,
    question: "q",
    ticker: "HOOD",
    charge: true,
    enrich: true,
  };
  useChatStore.setState({ messages: [message] });
}

const enrichment = (): Enrichment => webCase.result.enrichment as Enrichment;
const presentation = (): Presentation => webCase.presentation;
const withoutWeb = (): Presentation => ({ ...webCase.presentation, web: null });

beforeEach(() => {
  useChatStore.getState().reset();
  seed("a1", { ...webCase.result, presentation: webCase.presentation });
  vi.mocked(rateBackground).mockClear();
});

describe("web card units", () => {
  it("parses dates, labels, markers and the best tier of each bullet", () => {
    const units = parseUnits(enrichment());
    expect(units[0]).toMatchObject({ date: null, label: "Who is Virtu", markers: [1], tier: "press", who: true });
    expect(units[1]).toMatchObject({ date: "2025-01-13", label: "SEC settlement", body: "The broker-dealers paid $45 million. [W2]", tier: "official", who: false });
    const { who, units: rest } = splitUnits(enrichment());
    expect(who?.label).toBe("Who is Virtu");
    expect(rest.map((unit) => unit.label)).toEqual(["SEC settlement", "Community view"]);
  });

  it("chips only web markers and highlights figures", () => {
    expect(webInlines("The broker-dealers paid $45 million. [W2]")).toEqual([
      { kind: "text", text: "The broker-dealers paid " },
      { kind: "num", text: "$45" },
      { kind: "text", text: " million. " },
      { kind: "web", n: 2 },
    ]);
    expect(webSearchUrl("How did Virtu respond?")).toBe("https://www.google.com/search?q=How+did+Virtu+respond%3F");
  });
});

describe("web card", () => {
  it("renders dated, labelled units with a tier badge each and the legend", () => {
    render(<WebCard enrichment={enrichment()} presentation={presentation()} answerId="a1" queryId={93} streaming={false} />);
    const card = screen.getByLabelText("Background from the web · not from filings");
    const legend = within(card).getByText("Background from the web · not from filings").parentElement as HTMLElement;
    expect(within(legend).getAllByText(/Official|Press|Community/).map((badge) => badge.textContent)).toEqual(["Official", "Press", "Community"]);
    const items = within(card).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(within(items[0]).getByText("2025-01-13")).toHaveClass("date");
    expect(within(items[0]).getByText("SEC settlement:").tagName).toBe("B");
    expect(within(items[0]).getByText("$45")).toHaveClass("num");
    expect(within(items[0]).getByText("Official")).toHaveClass("tier", "official");
    expect(within(items[1]).getByText("Community")).toHaveClass("tier", "community");
  });

  it("lifts the who-is line above the list with its own chip and badge", () => {
    render(<WebCard enrichment={enrichment()} presentation={presentation()} answerId="a1" queryId={93} streaming={false} />);
    const who = document.querySelector(".webcard .who") as HTMLElement;
    expect(within(who).getByText("Who is Virtu:").tagName).toBe("B");
    expect(who.textContent).toContain("Virtu Financial is a wholesale market maker.");
    expect(within(who).getByRole("button", { name: "Go to source W1" })).toHaveClass("cref", "w");
    expect(within(who).getByText("Press")).toHaveClass("tier", "press");
  });

  it("lists the sources with anchors, badges and links only for vouched URLs", () => {
    const stale = presentation();
    const web = stale.web as NonNullable<Presentation["web"]>;
    const sources = web.sources.map((source, index) => (index === 2 ? { ...source, url: null } : source));
    render(<WebCard enrichment={enrichment()} presentation={{ ...stale, web: { ...web, sources } }} answerId="a1" queryId={93} streaming={false} />);
    const second = document.getElementById("web-a1-w2") as HTMLElement;
    const link = within(second).getByRole("link", { name: "Open web source W2 in a new tab" });
    expect(link).toHaveAttribute("href", "https://www.sec.gov/newsroom/press-releases/2025-5");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    const third = document.getElementById("web-a1-w3") as HTMLElement;
    expect(within(third).queryByRole("link")).toBeNull();
    expect(third.textContent).toContain("[W3] reddit.com");
  });

  it("splits follow-ups into filings chips that ask and web links that search", () => {
    const ask = vi.fn(async () => {});
    useChatStore.setState({ ask });
    render(<WebCard enrichment={enrichment()} presentation={presentation()} answerId="a1" queryId={93} streaming={false} />);
    expect(screen.getByText("People also ask")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "What does the 10-K say about liquidity providers?" }));
    expect(ask).toHaveBeenCalledWith("What does the 10-K say about liquidity providers?");
    const beyond = screen.getByRole("link", { name: "Search the web for: How did Virtu respond to the outage?" });
    expect(beyond).toHaveAttribute("href", "https://www.google.com/search?q=How+did+Virtu+respond+to+the+outage%3F");
    expect(beyond).toHaveAttribute("target", "_blank");
    expect(beyond).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByText(/Beyond the filings/)).toBeInTheDocument();
  });

  it("holds the People also ask chips while another question streams", () => {
    useChatStore.setState({ streaming: true });
    render(<WebCard enrichment={enrichment()} presentation={presentation()} answerId="a1" queryId={93} streaming={false} />);
    const chip = () => screen.getByRole("button", { name: "What does the 10-K say about liquidity providers?" });
    expect(chip()).toBeDisabled();
    act(() => useChatStore.setState({ streaming: false }));
    expect(chip()).toBeEnabled();
  });

  it("parses a provisional card while streaming and shows neither follow-ups nor thumbs", () => {
    render(<WebCard enrichment={{ ...enrichment(), streaming: true }} presentation={withoutWeb()} answerId="a1" queryId={93} streaming />);
    expect(screen.getByLabelText("Background from the web · not from filings · still searching")).toHaveClass("streaming");
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.queryByText("People also ask")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "This background was useful" })).not.toBeInTheDocument();
  });

  it("appends the searching suffix itself when the presentation is stale", () => {
    render(<WebCard enrichment={enrichment()} presentation={presentation()} answerId="a1" queryId={93} streaming />);
    expect(screen.getByLabelText("Background from the web · not from filings · still searching")).toBeInTheDocument();
    expect(screen.queryByText("People also ask")).not.toBeInTheDocument();
  });

  it("records a thumb against the query id and thanks the reader", async () => {
    render(<WebCard enrichment={enrichment()} presentation={presentation()} answerId="a1" queryId={93} streaming={false} />);
    expect(screen.getByText("Was this background useful?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "This background was useful" }));
    expect(rateBackground).toHaveBeenCalledWith(93, 1);
    expect(await screen.findByText("Thanks for the feedback.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "This background was useful" })).toBeDisabled();
  });

  it("offers no thumbs without a query id", () => {
    render(<WebCard enrichment={enrichment()} presentation={presentation()} answerId="a1" queryId={null} streaming={false} />);
    expect(screen.queryByText("Was this background useful?")).not.toBeInTheDocument();
  });

  it("shows the empty note instead of a card", () => {
    const stale = presentation();
    const web = { ...(stale.web as NonNullable<Presentation["web"]>), units: [], who_is: null, empty_note: "Web background: no credible web sources were found for this answer." };
    const { unmount } = render(<WebCard enrichment={{ text: "", sources: [], empty: true }} presentation={{ ...stale, web }} answerId="a1" queryId={93} streaming={false} />);
    expect(screen.getByRole("note")).toHaveTextContent("Web background: no credible web sources were found for this answer.");
    unmount();
    render(<WebCard enrichment={{ text: "", sources: [], empty: true, reason: "operator_budget" }} presentation={withoutWeb()} answerId="a1" queryId={93} streaming={false} />);
    expect(screen.getByRole("note")).toHaveTextContent(EMPTY_BUDGET_NOTE);
  });

  it("renders nothing without a card to show", () => {
    const { container } = render(<WebCard enrichment={null} presentation={withoutWeb()} answerId="a1" queryId={93} streaming={false} />);
    expect(container).toBeEmptyDOMElement();
  });
});
