// The answer body is structure, never HTML strings: figures in .num, markers
// as chips with the right variant, hyphen bullets as a list, blank lines as
// paragraph breaks, and "Headline:" lines as section headings.
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AnswerBody } from "../src/features/chat/AnswerBody";
import { isHeadingLine, resolveMarker, tokenizeAnswer, tokenizeInline, type Inline } from "../src/features/chat/tokenize";

const texts = (inlines: Inline[], kind: Inline["kind"]) =>
  inlines.filter((segment) => segment.kind === kind).map((segment) => (segment.kind === "cite" ? segment.target : segment.text));

describe("tokenizer", () => {
  it("wraps money and percent figures and leaves bare numbers alone", () => {
    const inlines = tokenizeInline("Revenue was $96.5B in Q2 2026, +6.5% on 12 products, $1,200 per unit.");
    expect(texts(inlines, "num")).toEqual(["$96.5B", "+6.5%", "$1,200"]);
    expect(inlines.map((segment) => segment.kind)).not.toContain("cite");
  });

  it("turns [1], [F1], [D2] and [W3] into citation segments and skips lowercase markers", () => {
    const inlines = tokenizeInline("A [1] B [F1] C [D2] D [W3] E [w4] F [F 1]");
    expect(texts(inlines, "cite")).toEqual(["1", "F1", "D2", "W3"]);
  });

  it("resolves a bare [F] to the first fact marker of the answer", () => {
    expect(resolveMarker("F", ["1", "F2", "F3"])).toBe("F2");
    expect(resolveMarker("F", ["1"])).toBe("F");
    expect(resolveMarker("F1", ["F2"])).toBe("F1");
  });

  it("keeps a bullet run as one list across blank lines", () => {
    const blocks = tokenizeAnswer("- First risk [1]\n\n- Second risk [1]\n\n- Third risk [2]");
    expect(blocks).toHaveLength(1);
    expect(blocks[0].kind).toBe("list");
    if (blocks[0].kind === "list") expect(blocks[0].items).toHaveLength(3);
  });

  it("splits prose on blank lines and marks short colon lines as headings", () => {
    const blocks = tokenizeAnswer("Headline:\nRevenue grew 6.5% [F1].\n\nData notes:\nSynthetic fixture.");
    expect(blocks.map((block) => block.kind)).toEqual(["paragraph", "paragraph"]);
    if (blocks[0].kind === "paragraph") expect(blocks[0].lines.map((line) => line.kind)).toEqual(["heading", "text"]);
    expect(isHeadingLine("Revenue was $1 [F1]:")).toBe(false);
    expect(isHeadingLine("Is growth turning into profit?:")).toBe(true);
  });
});

describe("AnswerBody", () => {
  it("renders figures in .num and markers as chips with their variants", () => {
    const text = "Revenue was $96.5B [1], up +6.5% [F1]; margin [D2]; press [W3]; bare [F].";
    const { container } = render(<AnswerBody text={text} answerId="a1" markers={["1", "F1", "D2"]} />);
    expect([...container.querySelectorAll(".num")].map((node) => node.textContent)).toEqual(["$96.5B", "+6.5%"]);
    const chips = [...container.querySelectorAll("button.cref")];
    expect(chips.map((chip) => chip.getAttribute("data-cite"))).toEqual(["1", "F1", "D2", "W3", "F1"]);
    expect(chips[0].className).toBe("cref");
    expect(chips[2].classList.contains("d")).toBe(true);
    expect(chips[3].classList.contains("w")).toBe(true);
    expect(chips[4].textContent).toBe("[F]");
    expect(chips[4].getAttribute("aria-label")).toBe("Go to source F");
    expect(chips.every((chip) => chip.getAttribute("data-answer") === "a1")).toBe(true);
  });

  it("renders hyphen bullets as a list, blank lines as paragraphs and colon lines as headings", () => {
    const text = "Two risks stand out:\n- Competition across markets [1]\n- Regulatory exposure [2]\nBoth are material.\n\nA second paragraph.";
    const { container } = render(<AnswerBody text={text} answerId="a2" markers={["1", "2"]} />);
    expect(container.querySelectorAll("ul")).toHaveLength(1);
    expect([...container.querySelectorAll("li")].map((item) => item.textContent)).toEqual(["Competition across markets [1]", "Regulatory exposure [2]"]);
    expect(container.querySelectorAll("p")).toHaveLength(3);
    expect(container.querySelector(".section-h")?.textContent).toBe("Two risks stand out:");
    expect(container.innerHTML).not.toContain("&lt;");
  });

  it("keeps a line break between prose lines of one paragraph", () => {
    const { container } = render(<AnswerBody text={"First line.\nSecond line."} answerId="a3" markers={[]} />);
    expect(container.querySelectorAll("p")).toHaveLength(1);
    expect(container.querySelectorAll("br")).toHaveLength(1);
  });
});
