// An advice question is declined and the question is given back: "refusal"
// (the demo twin of a live out_of_scope advice refusal) is in
// fa.present.chat.REFUNDABLE_ROUTES (docs/CONTRACT-answers-v1.md, section 3),
// and the done frame's questions_asked is authoritative.
import { expect, test } from "@playwright/test";

import { ADVICE_QUESTION, ask, badge, counter } from "./helpers";

test("an advice question is declined and the counter follows the contract", async ({ page }) => {
  await page.goto("/");
  await expect(counter(page)).toHaveText("Questions 0 / 40");

  const card = await ask(page, ADVICE_QUESTION);
  await expect(badge(card)).toHaveText("DECLINED · NOT ADVICE");
  await expect(card).toContainText("does not give investment advice");

  await expect(counter(page)).toHaveText("Questions 0 / 40");
});
