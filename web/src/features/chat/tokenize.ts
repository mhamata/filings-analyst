// The answer-body tokenizer. It mirrors ui/components._decorate: figures are
// highlighted with the same money/percent pattern, citation markers become
// chips, hyphen bullets become a list, blank lines split paragraphs and other
// newlines keep their line break. Nothing here produces HTML strings; React
// escapes the text it renders.

export const NUMBER_PATTERN = "\\$[\\d,]+(?:\\.\\d+)?[BMK]?|[+\\-]?\\d+(?:\\.\\d+)?%";
export const MARKER_PATTERN = "\\[(W?\\d+|F\\d*|D\\d+)\\]";

export const NUMBER_RE = new RegExp(`(${NUMBER_PATTERN})`);
export const MARKER_RE = new RegExp(MARKER_PATTERN);
const INLINE_RE = new RegExp(`${MARKER_PATTERN}|(${NUMBER_PATTERN})`, "g");

/** A short line that ends with a colon and cites nothing is a section heading
 *  ("Headline:", "Data notes:"). */
const HEADING_MAX_CHARS = 80;

export type Inline =
  | { kind: "text"; text: string }
  | { kind: "num"; text: string }
  | { kind: "cite"; marker: string; target: string };

export interface Line {
  kind: "text" | "heading";
  inlines: Inline[];
}

export type Block = { kind: "paragraph"; lines: Line[] } | { kind: "list"; items: Inline[][] };

/** A bare [F] targets the first fact citation of the answer. */
export function resolveMarker(marker: string, markers: readonly string[]): string {
  if (marker.toUpperCase() !== "F") return marker;
  return markers.find((candidate) => candidate.toUpperCase().startsWith("F")) ?? marker;
}

export function tokenizeInline(text: string, markers: readonly string[] = []): Inline[] {
  const out: Inline[] = [];
  let last = 0;
  for (const match of text.matchAll(INLINE_RE)) {
    const index = match.index ?? 0;
    if (index > last) out.push({ kind: "text", text: text.slice(last, index) });
    if (match[1] !== undefined) out.push({ kind: "cite", marker: match[1], target: resolveMarker(match[1], markers) });
    else out.push({ kind: "num", text: match[0] });
    last = index + match[0].length;
  }
  if (last < text.length) out.push({ kind: "text", text: text.slice(last) });
  return out;
}

export function isHeadingLine(line: string): boolean {
  return line.length <= HEADING_MAX_CHARS && line.endsWith(":") && !MARKER_RE.test(line);
}

export function tokenizeAnswer(text: string, markers: readonly string[] = []): Block[] {
  const blocks: Block[] = [];
  let paragraph: Line[] = [];
  let bullets: Inline[][] = [];
  const flushParagraph = () => {
    if (paragraph.length) blocks.push({ kind: "paragraph", lines: paragraph });
    paragraph = [];
  };
  const flushBullets = () => {
    if (bullets.length) blocks.push({ kind: "list", items: bullets });
    bullets = [];
  };
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (line.startsWith("- ")) {
      flushParagraph();
      bullets.push(tokenizeInline(line.slice(2).trim(), markers));
      continue;
    }
    if (line === "") {
      // A blank line closes a paragraph but keeps a bullet run together.
      flushParagraph();
      continue;
    }
    flushBullets();
    paragraph.push({ kind: isHeadingLine(line) ? "heading" : "text", inlines: tokenizeInline(line, markers) });
  }
  flushParagraph();
  flushBullets();
  return blocks;
}
