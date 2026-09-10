import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { FilingQuestions, selectedPassageContext } from "../src/features/documents/FilingQuestions";
import { useChatStore } from "../src/state/chat";
import { useAppStore } from "../src/state/store";

const originalAsk = useChatStore.getState().ask;
const ask = vi.fn<typeof originalAsk>().mockResolvedValue(undefined);
const accession = "0000320193-26-000001";
beforeEach(() => { useChatStore.getState().reset(); useChatStore.setState({ filingScopeSupported: true, ask }); useAppStore.setState({ ticker: "MSFT", evidenceExpanded: true }); ask.mockClear(); });
afterEach(() => { cleanup(); useChatStore.setState({ ask: originalAsk }); });

it("sends the displayed accession and restores the workbench for a filing brief", () => {
  render(<FilingQuestions ticker="AAPL" accessions={[accession]} />);
  fireEvent.click(screen.getByText("Ask about this filing"));
  fireEvent.click(screen.getByRole("button", { name: "Brief this filing" }));
  expect(ask).toHaveBeenCalledWith(expect.stringContaining("Prepare a concise filing brief"), { ticker: "AAPL", filingScope: { ticker: "AAPL", accessions: [accession] } });
  expect(useAppStore.getState()).toMatchObject({ ticker: "AAPL", workTab: "ask", evidenceExpanded: false });
});
it("uses selected text as a question starting point while keeping the whole filing scope explicit", () => {
  render(<FilingQuestions ticker="AAPL" accessions={[accession]} passage="Export controls may affect our sales." />);
  fireEvent.click(screen.getByText("Ask about this filing"));
  fireEvent.change(screen.getByRole("textbox", { name: "Your filing question" }), { target: { value: "What does this mean?" } });
  fireEvent.click(screen.getByRole("button", { name: "Ask selected filing" }));
  expect(ask).toHaveBeenCalledWith(expect.stringContaining('"Export controls may affect our sales."'), expect.objectContaining({ filingScope: { ticker: "AAPL", accessions: [accession] } }));
  expect(screen.getByText(/does not restrict retrieval to the displayed section/)).toBeInTheDocument();
});
it("keeps heavily escaped passage context within the request allowance", () => {
  const context = selectedPassageContext("\u0000".repeat(1000));
  expect([context.length + 1200 < 2000, context.includes("beginning excerpt")]).toEqual([true, true]);
});
it("disables exact-filing actions for a server without the required capability", () => {
  useChatStore.setState({ filingScopeSupported: false });
  render(<FilingQuestions ticker="AAPL" accessions={[accession]} />);
  fireEvent.click(screen.getByText("Ask about this filing"));
  expect(screen.getByRole("button", { name: "Brief this filing" })).toBeDisabled();
});
