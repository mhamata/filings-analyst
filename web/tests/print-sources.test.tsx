import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { PrintSources } from "../src/features/chat/PrintSources";

it("prints full passage text, exact zeroes, formulas and source identities", () => {
  render(<PrintSources synthetic={false} citations={[
    { n: "F1", ticker: "ACME", form: "10-Q", accession: "0000012345-26-000001", evidence_span: { kind: "structured_fact", value: 0, unit: "USD", period_end: "2026-06-30" }, url: "https://www.sec.gov/Archives/test.htm" },
    { n: "D1", evidence_span: { kind: "derived_fact", value: 0, unit: "USD", formula: "F1 + F1", inputs: ["F1"] } },
    { n: 1, snippet: "Short preview", evidence_span: { text: "Full filed passage with every retained source word." }, url: "javascript:alert(1)" },
  ]} />);
  const references = screen.getByRole("region", { name: "Printed source references" });
  expect(references).toHaveTextContent("Exact value: 0 USD");
  expect(references).toHaveTextContent("Formula: F1 + F1 · Inputs: F1");
  expect(references).toHaveTextContent("Full filed passage with every retained source word.");
  expect(references).toHaveTextContent("0000012345-26-000001");
  expect(screen.getAllByRole("link")).toHaveLength(1);
});
