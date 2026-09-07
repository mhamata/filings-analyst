import { selectedPassageContext } from "../documents/FilingQuestions";
import { changeLabels, type ChangeRow } from "./models";

export interface ComparisonFilings { prior: string; latest: string }

/** Both source filings remain in scope even when only one side has an
 * extracted heading. A missing match is not evidence of an absent risk. */
export function changeQuestion(ticker: string, row: ChangeRow, filings: ComparisonFilings | null, latestLabel: "Latest" | "Selected"): string | null {
  if (!filings?.prior || !filings.latest || filings.prior === filings.latest || (!row.prior && !row.latest)) return null;
  if (row.prior && row.prior.accession !== filings.prior || row.latest && row.latest.accession !== filings.latest) return null;
  const side = (label: string, accession: string, text?: string) => text
    ? `${label} filing (${accession}):${selectedPassageContext(text)}`
    : `${label} filing (${accession}): No matched heading was extracted for this row. This does not establish that the subject is absent from the filing.`;
  return [`Explain this ${ticker} filing-heading comparison using only the two selected filings. Discuss the quoted wording and cite the relevant passages. A heading-text match is not proof that a business risk began or ended. State when evidence cannot support a comparison.`,
    `Displayed classification: ${changeLabels[row.status]}.`,
    side("Prior", filings.prior, row.prior?.text), side(latestLabel, filings.latest, row.latest?.text)].join("\n");
}
