// Source cards render the words the presentation layer composed, pinned by
// the fixture the Python side exports: heading, meta, compact "Same filing as
// [1]" cards, the full-passage disclosure and the link label by deep link.
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import fixture from "../../tests/fixtures/answer_rendering.json";
import type { AnswerResult, Presentation } from "../src/api/answers";
import { SourceCard } from "../src/features/chat/SourceCard";

interface Case { name: string; result: unknown; presentation: unknown }

function caseNamed(name: string): { result: AnswerResult; presentation: Presentation } {
  const found = (fixture as unknown as { cases: Case[] }).cases.find((candidate) => candidate.name === name);
  if (!found) throw new Error(`fixture case missing: ${name}`);
  return { result: found.result as AnswerResult, presentation: found.presentation as Presentation };
}

function renderCard(name: string, index: number, onOpen = vi.fn()) {
  const { result, presentation } = caseNamed(name);
  const card = presentation.citations[index];
  const citation = result.citations.find((candidate) => String(candidate.n) === card.n);
  return { ...render(<SourceCard card={card} citation={citation} answerId="a1" onOpen={onOpen} />), card, onOpen };
}

describe("SourceCard", () => {
  it("shows the filing identity, the meta line and the filing details", () => {
    const { container } = renderCard("same filing pair", 0);
    expect(container.querySelector(".hd")?.textContent).toBe("Robinhood Markets, Inc. (HOOD) · 10-Q");
    expect(container.querySelector(".meta")?.textContent).toBe("10-Q · period ended 2026-06-30 · 1A: Risk Factors");
    expect(screen.getByText("Filing details")).toBeInTheDocument();
    expect(screen.getByText("Filed 2026-08-05 · Accession 0001783879-26-000041")).toBeInTheDocument();
    expect(container.querySelector(".sn")?.textContent).toBe("“Overnight trades are routed through one provider.”");
  });

  it("renders a repeat of the same filing as a compact card", () => {
    const { container } = renderCard("same filing pair", 1);
    expect(container.querySelector("article")?.classList.contains("compact")).toBe(true);
    expect(container.querySelector(".hd")?.textContent).toBe("Same filing as [1]");
    expect(container.querySelector(".meta")?.textContent).toBe("period ended 2026-06-30 · Section 7: MD&A");
    expect(screen.queryByText("Filing details")).not.toBeInTheDocument();
  });

  it("says Open cited passage only for a deep link and Open filing otherwise", () => {
    const deep = renderCard("same filing pair", 0);
    const link = screen.getByRole("link", { name: "Open cited passage in a new tab" });
    expect(link).toHaveAttribute("href", deep.card.url);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    deep.unmount();

    renderCard("tier 2 press release fact", 0);
    expect(screen.getByRole("link", { name: "Open filing in a new tab" })).toBeInTheDocument();
    expect(screen.queryByText("Open cited passage")).not.toBeInTheDocument();
  });

  it("offers the full passage only when it says more than the snippet", () => {
    const long = renderCard("partial narrative answer before the web background", 0);
    expect(screen.getByText("Show the full passage")).toBeInTheDocument();
    expect(long.container.querySelector(".ptext")?.textContent).toContain("Sentence 11 explains");
    long.unmount();

    renderCard("same filing pair", 0);
    expect(screen.queryByText("Show the full passage")).not.toBeInTheDocument();
  });

  it("labels a demo fixture as illustrative and never as evidence", () => {
    const { container } = renderCard("demo numeric answer", 0);
    expect(container.querySelector(".hd")?.textContent).toBe("Apple Inc. (AAPL) · SYNTHETIC FIXTURE");
    expect(container.querySelector(".meta")?.textContent).toBe("Illustrative fixture · not SEC-sourced");
    expect(screen.getByText(/Illustrative fixture only\./)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Browse real SEC filings/ })).toBeInTheDocument();
  });

  it("opens the evidence pane at its citation through a button named for the source", () => {
    const { onOpen } = renderCard("same filing pair", 1);
    const button = screen.getByRole("button", { name: "Open evidence for source 2" });
    expect(button).toHaveTextContent("Open evidence");
    fireEvent.click(button);
    expect(onOpen).toHaveBeenCalledWith("2");
  });
});
