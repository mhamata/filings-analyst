// Status-line vocabulary. The labels are the pipeline's own event labels plus
// the three the Streamlit shell adds (ui/chat_state.py); the client applies
// the same stage_label and writing_pulse rules to the status events.

export const INITIAL_LABEL = "Reading the filings";
export const DRAFT_EVENT = "Drafting with citations";
export const REDRAFT_LABEL = "Verifier flagged an issue · redrafting";
export const ANSWER_READY_LABEL = "Answer ready · searching the web for background";
export const DONE_LABEL = "Done";
export const SERVICE_UNAVAILABLE_LABEL = "Service unavailable";

/** Four step bars; k < step is lit. */
export const STEP_COUNT = 4;

/** A second "Drafting with citations" always means the verifier sent the
 *  draft back, so the reader is told that instead of seeing the same label. */
export function stageLabel(eventLabel: string, draftsSeen: number): string {
  return eventLabel === DRAFT_EVENT && draftsSeen > 1 ? REDRAFT_LABEL : eventLabel;
}

export function writingPulse(words: number): string {
  return `${DRAFT_EVENT} · about ${words} words`;
}

const STEP_BY_NODE: Record<string, number> = {
  start: 0,
  rewrite: 1,
  analyze: 1,
  retrieve: 2,
  facts: 2,
  statement_analysis: 2,
  numeric_fallback: 2,
  generate: 3,
  verify: 3,
  refuse: 3,
  finish: 4,
  enrich: 4,
};

/** Which step bar a graph node lights; unknown nodes leave the bars alone. */
export function stepForNode(node: string): number {
  return STEP_BY_NODE[node] ?? 0;
}
