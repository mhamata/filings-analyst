// Shared steps and words for the demo-mode suite. Locators are role- or
// text-based so a class rename in web/src does not break a spec; the answer
// card and its route badge carry no ARIA role, so those two use the card's
// data attribute and the trust strip's class.
import { expect, type Locator, type Page } from "@playwright/test";

/** fa/present/answer_notes.trust_line for a synthetic result. */
export const TRUST_LINE = "Demo answer on synthetic data · not company-reported";
/** fa/present/citations.SOURCES_TITLE_SYNTHETIC. */
export const SOURCES_TITLE = "Illustrative demo fixtures";
/** features/chat/stages.DONE_LABEL, announced once the stream ends. */
export const DONE_LABEL = "Done";

// Questions fa/demo_data.answer routes deterministically.
export const REVENUE_QUESTION = "What was Microsoft's revenue in the most recent quarter?";
export const RISK_QUESTION = "What are the main risk factors Microsoft lists in its latest 10-K?";
export const ANALYSIS_QUESTION = "Analyze Microsoft's income statement";
export const ADVICE_QUESTION = "Should I buy MSFT before earnings?";

export function composer(page: Page): Locator {
  return page.getByRole("textbox", { name: "Ask a question" });
}

/** The session counter in the status bar: "Questions N / 40". */
export function counter(page: Page): Locator {
  return page.getByRole("contentinfo").getByText(/Questions \d+ \/ \d+/);
}

/** Every answer card in the conversation, in order. */
export function answerCards(page: Page): Locator {
  return page.locator("article[data-answer]");
}

/** The trust strip: the trust line, the route badge and the ticker chips. */
export function trustStrip(card: Locator): Locator {
  return card.locator(".trust");
}

export function badge(card: Locator): Locator {
  return trustStrip(card).locator(".badge");
}

/** The sources disclosure under a card, found by its title so it matches
 *  with or without an ARIA role on the details element. */
export function sourcesDisclosure(page: Page, card: Locator): Locator {
  return card.locator("details").filter({ has: page.getByText(SOURCES_TITLE, { exact: true }) });
}

/** The Evidence tab of the evidence pane, with its citation badge. */
export function evidenceTab(page: Page): Locator {
  return page.getByRole("tablist", { name: "Evidence pane" }).getByRole("tab", { name: /^Evidence/ });
}

/** The evidence pane's body (the cited passage, cell or formula). */
export function evidencePane(page: Page): Locator {
  return page.getByRole("region", { name: "Evidence", exact: true });
}

/** Types the question, sends it with Enter and waits for the user bubble, the
 *  answer card and the stream's "Done" announcement. Returns the new card. */
export async function ask(page: Page, question: string): Promise<Locator> {
  const before = await answerCards(page).count();
  const box = composer(page);
  await box.fill(question);
  await box.press("Enter");
  await expect(page.getByText(question, { exact: true })).toBeVisible();
  const card = answerCards(page).nth(before);
  await expect(card).toBeVisible();
  // One live region per assistant message reads "Done" once its stream ends.
  await expect(page.getByRole("status").filter({ hasText: new RegExp(`^${DONE_LABEL}$`) })).toHaveCount(before + 1);
  return card;
}

/** The JSON of the last frame with this event name in a server-sent stream. */
export function lastFrame(stream: string, event: string): Record<string, unknown> | null {
  let found: Record<string, unknown> | null = null;
  for (const block of stream.split(/\n\n+/)) {
    const lines = block.split("\n");
    if (lines[0]?.trim() !== `event: ${event}`) continue;
    const data = lines.filter((line) => line.startsWith("data:")).map((line) => line.slice(5).trim()).join("");
    found = JSON.parse(data) as Record<string, unknown>;
  }
  return found;
}
