// Where the reader marks the server's focus text. A cited chunk often spans
// several reader blocks (a heading and the paragraphs under it), while each
// block only highlights text it contains itself. Without this split a
// multi-block passage was focused but never marked (found in S3.5, A9).
import type { DocumentBlock } from "./models";

const squash = (text: string): string => text.replace(/\s+/g, " ").trim();

/** The shortest leading slice of `raw` (after leading whitespace) whose
 *  whitespace-collapsed form equals `prefix`. */
function rawPrefix(raw: string, prefix: string): string {
  const text = raw.trimStart();
  let built = "";
  let index = 0;
  let space = false;
  for (; index < text.length && built.length < prefix.length; index += 1) {
    if (/\s/.test(text[index])) {
      if (!space) built += " ";
      space = true;
    } else {
      built += text[index];
      space = false;
    }
  }
  return text.slice(0, index);
}

/**
 * The highlight term for each block, keyed by block id. When the focus text
 * fits in the anchor block, the anchor gets it whole (the long-standing
 * behaviour). Otherwise every block from the anchor on that the passage
 * covers gets its covered part, so the marks together read as the passage.
 * Whitespace differences between the chunk and the blocks are tolerated;
 * the walk stops at the first block that does not continue the passage, and
 * at tables (their cells are marked one by one).
 */
export function focusTerms(blocks: readonly DocumentBlock[], anchor: string | null | undefined, focusText: string | null | undefined): Map<string, string> {
  const terms = new Map<string, string>();
  if (!anchor || !focusText?.trim()) return terms;
  const start = blocks.findIndex((block) => block.id === anchor);
  if (start < 0) return terms;
  if (blocks[start].text.toLocaleLowerCase().includes(focusText.trim().toLocaleLowerCase())) {
    terms.set(anchor, focusText);
    return terms;
  }
  let rest = squash(focusText).toLocaleLowerCase();
  for (let index = start; index < blocks.length && rest; index += 1) {
    const block = blocks[index];
    if (block.kind === "table") break;
    const covered = squash(block.text).toLocaleLowerCase();
    if (!covered) continue;
    if (rest.startsWith(covered)) {
      terms.set(block.id, block.text.trim());
      rest = rest.slice(covered.length).trimStart();
    } else if (covered.startsWith(rest)) {
      terms.set(block.id, rawPrefix(block.text, rest));
      rest = "";
    } else {
      break;
    }
  }
  return terms;
}
