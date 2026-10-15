// The reader marks the server's focus text across every block the cited
// chunk covers, so a multi-block passage is highlighted, not just focused.
import { describe, expect, it } from "vitest";

import { focusTerms } from "../src/features/documents/focusSpan";
import type { DocumentBlock } from "../src/features/documents/models";

const block = (id: string, text: string, kind: DocumentBlock["kind"] = "paragraph"): DocumentBlock =>
  ({ id, kind, text, table_rows: [], chunk_ids: [] }) as DocumentBlock;

const blocks = [
  block("h", "RISK FACTORS", "heading"),
  block("p1", "Concentration of manufacturing in Asia."),
  block("p2", "Reliance on App Store economics.  Exposure to tariffs."),
  block("p3", "Unrelated later paragraph."),
];

describe("focusTerms", () => {
  it("gives the anchor block the whole focus text when it fits there", () => {
    expect(focusTerms(blocks, "p2", "App Store economics")).toEqual(new Map([["p2", "App Store economics"]]));
  });

  it("spreads a passage that spans a heading and paragraphs over each covered block", () => {
    const terms = focusTerms(blocks, "h", "RISK FACTORS\n\nConcentration of manufacturing in Asia.\n\nReliance on App Store economics. Exposure to tariffs.");
    expect([...terms.keys()]).toEqual(["h", "p1", "p2"]);
    expect(terms.get("p2")).toBe("Reliance on App Store economics.  Exposure to tariffs.");
  });

  it("marks only the covered start of the last block", () => {
    const terms = focusTerms(blocks, "h", "RISK FACTORS Concentration of manufacturing in Asia. Reliance on App Store");
    expect(terms.get("p2")).toBe("Reliance on App Store");
    expect(terms.has("p3")).toBe(false);
  });

  it("stops at a block that does not continue the passage and at tables", () => {
    expect([...focusTerms(blocks, "h", "RISK FACTORS Something else entirely").keys()]).toEqual(["h"]);
    const withTable = [blocks[0], block("t", "a b", "table"), blocks[1]];
    expect([...focusTerms(withTable, "h", "RISK FACTORS a b Concentration").keys()]).toEqual(["h"]);
  });

  it("returns nothing without an anchor or focus text", () => {
    expect(focusTerms(blocks, null, "RISK").size).toBe(0);
    expect(focusTerms(blocks, "h", "  ").size).toBe(0);
    expect(focusTerms(blocks, "missing", "RISK").size).toBe(0);
  });
});
