// Helpful and Not helpful, the reason list, the comment cap, disabled states
// and the save-failure message, with the rating endpoint mocked.
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/api/answers", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/api/answers")>();
  return { ...actual, rateAnswer: vi.fn() };
});

import { rateAnswer } from "../src/api/answers";
import { Feedback } from "../src/features/chat/Feedback";
import { FALLBACK_RATING } from "../src/features/chat/fallbacks";
import { useChatStore, type AssistantMessage } from "../src/state/chat";

const rateMock = vi.mocked(rateAnswer);
const QUERY_ID = 91;

function seed(): void {
  const message: AssistantMessage = {
    id: "m1",
    role: "assistant",
    pending: false,
    label: "Done",
    node: "finish",
    step: 4,
    draft: 1,
    words: 0,
    result: null,
    background: null,
    rating: 0,
    webRating: 0,
    ratingError: null,
    showNegativeFeedback: false,
    question: "q",
    ticker: "HOOD",
    charge: true,
    enrich: false,
  };
  useChatStore.setState({ messages: [message] });
}

/** Reads the message from the store so a rating re-renders the row. */
function Harness() {
  const message = useChatStore((state) => state.messages[0]);
  if (!message || message.role !== "assistant") return null;
  return <Feedback message={message} queryId={QUERY_ID} rating={FALLBACK_RATING} />;
}

beforeEach(() => {
  useChatStore.getState().reset();
  seed();
  rateMock.mockReset();
});

describe("Feedback", () => {
  it("records a helpful rating and disables the button", async () => {
    rateMock.mockResolvedValue({ saved: true });
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "Helpful" }));
    expect(await screen.findByText("Thanks for the feedback.")).toBeInTheDocument();
    expect(rateMock).toHaveBeenCalledWith(QUERY_ID, { value: 1 });
    expect(screen.getByRole("button", { name: "Helpful" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Not helpful" })).toBeEnabled();
  });

  it("asks for a reason before sending negative feedback", async () => {
    rateMock.mockResolvedValue({ saved: true });
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "Not helpful" }));
    const select = await screen.findByLabelText("What went wrong?");
    expect(screen.getByLabelText("Anything else? (optional)")).toHaveAttribute("maxlength", "1000");

    fireEvent.click(screen.getByRole("button", { name: "Send feedback" }));
    expect(await screen.findByText("Choose a reason before sending feedback.")).toBeInTheDocument();
    expect(rateMock).not.toHaveBeenCalled();

    fireEvent.change(select, { target: { value: "missing_or_wrong_source" } });
    // Choosing a reason answers the warning; it does not wait for the next send.
    expect(screen.queryByText("Choose a reason before sending feedback.")).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Anything else? (optional)"), { target: { value: "  The citation opens the wrong filing.  " } });
    fireEvent.click(screen.getByRole("button", { name: "Send feedback" }));
    expect(await screen.findByText("Thanks for the feedback.")).toBeInTheDocument();
    expect(rateMock).toHaveBeenCalledWith(QUERY_ID, { value: -1, reason: "missing_or_wrong_source", comment: "The citation opens the wrong filing." });
    expect(screen.getByRole("button", { name: "Not helpful" })).toBeDisabled();
    expect(screen.queryByLabelText("What went wrong?")).not.toBeInTheDocument();
  });

  it("lists the bounded reasons in order", async () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "Not helpful" }));
    const select = await screen.findByLabelText("What went wrong?");
    const options = [...select.querySelectorAll("option")].map((option) => option.textContent);
    expect(options).toEqual(["Choose a reason", "Incorrect answer", "Missing or wrong source", "Incomplete answer", "Hard to understand", "Outdated information", "Something else"]);
  });

  it("shows the save-failure message when the API rejects or does not save", async () => {
    rateMock.mockRejectedValueOnce(new Error("down"));
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "Helpful" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Feedback could not be saved. Please retry.");
    expect(screen.getByRole("button", { name: "Helpful" })).toBeEnabled();
    expect(useChatStore.getState().messages[0]).toMatchObject({ rating: 0 });

    rateMock.mockResolvedValueOnce({ saved: false });
    fireEvent.click(screen.getByRole("button", { name: "Helpful" }));
    await waitFor(() => expect(rateMock).toHaveBeenCalledTimes(2));
    expect(screen.getByRole("alert")).toHaveTextContent("Feedback could not be saved. Please retry.");
    expect(screen.queryByText("Thanks for the feedback.")).not.toBeInTheDocument();
  });
});
