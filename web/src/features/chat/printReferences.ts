import type { Citation, Report } from "../../api/answers";
import { isDerivedId, reportCellCitation } from "../../lib/report";
import { normalizeCitation } from "../research/citations";

export interface PrintReference {
  citation: Citation;
  note?: string;
}

const marker = (value: string | number) => String(value).toUpperCase();
const present = (value: unknown) => value !== undefined && value !== null && value !== "";

/** Compare every supplied representation before filling any missing field. */
function facts(citation: Citation): Record<string, unknown[]> {
  const span = citation.evidence_span ?? {};
  const datePeriod = typeof citation.period === "string" && /^\d{4}-\d{2}-\d{2}$/.test(citation.period);
  return {
    ticker: [citation.ticker], company: [citation.company], cik: [citation.cik],
    // The shared demo fixture names the same synthetic tag two ways. Compare
    // that documented alias only; retain the original printed form string.
    accession: [citation.accession], form: [citation.form === "SYNTHETIC FIXTURE" ? "SYNTHETIC" : citation.form], filed: [citation.filed_date],
    source: [citation.source_url, citation.url], value: [citation.value, span.value],
    unit: [citation.unit, span.unit], concept: [citation.concept, span.concept],
    formula: [citation.formula, span.formula], inputs: [citation.inputs, span.inputs],
    "period end": [citation.period_end, span.period_end, datePeriod ? citation.period : null],
    "period start": [citation.start_date, span.start_date],
    "period label": [citation.period_label, !datePeriod ? citation.period : null],
    "document identity": [citation.document_id, span.document_id],
    "passage identities": [citation.chunk_id, citation.chunk_ids, span.chunk_id, span.chunk_ids],
  };
}

function passageConflict(values: unknown[]): boolean {
  const supplied = values.filter(present);
  const singles = supplied.filter((value) => !Array.isArray(value));
  const collections = supplied.filter(Array.isArray);
  if (new Set(singles.map((value) => JSON.stringify(value))).size > 1) return true;
  if (collections.some((ids) => singles.some((id) => !ids.includes(id)))) return true;
  return new Set(collections.map((ids) => JSON.stringify([...new Set(ids)].sort()))).size > 1;
}

function conflicts(...citations: Citation[]): string[] {
  const records = citations.map(facts);
  return Object.keys(records[0]).filter((key) => key === "passage identities" ? passageConflict(records.flatMap((record) => record[key]))
    : new Set(records.flatMap((record) => record[key]).filter(present).map((value) => JSON.stringify(value))).size > 1);
}

function supplement(original: Citation, extra: Citation): Citation {
  const copy = structuredClone(original);
  for (const [key, value] of Object.entries(extra)) {
    if (key !== "n" && key !== "evidence_span" && !present(copy[key]) && present(value)) copy[key] = structuredClone(value);
  }
  const span = { ...copy.evidence_span };
  for (const [key, value] of Object.entries(extra.evidence_span ?? {})) {
    if (!present(span[key]) && present(value)) span[key] = structuredClone(value);
  }
  if (Object.keys(span).length) copy.evidence_span = span;
  return copy;
}

function reportCells(report: Report): Citation[] {
  const cells: Citation[] = [];
  const add = (selected: Report, id: string | null | undefined) => {
    if (!id) return;
    const cell = reportCellCitation(selected, id);
    if (cell) cells.push(cell);
  };
  for (const source of report.sources ?? []) {
    const cell = reportCellCitation({ ...report, sources: [source], headline: [], peer_table: [] }, source.evidence_id);
    if (!cell) continue;
    if (source.derived || isDerivedId(source.evidence_id)) {
      cell.derived = true;
      cell.evidence_span = { ...cell.evidence_span, kind: "derived_fact" };
    }
    if (source.concept) cell.evidence_span = { ...cell.evidence_span, concept: source.concept };
    cells.push(cell);
  }
  for (const line of report.headline ?? []) {
    for (const cell of [line.latest, line.prior]) {
      if (cell) add({ ...report, sources: [], peer_table: [], headline: [{ ...line, latest: cell, prior: null }] }, cell.evidence_id);
    }
  }
  for (const row of report.peer_table ?? []) {
    for (const cell of row.values) add({ ...report, sources: [], headline: [], peer_table: [{ ...row, values: [cell] }] }, cell.evidence_id);
  }
  return cells;
}

export function citationInputs(citation: Citation): string[] {
  return [...new Set([...(Array.isArray(citation.inputs) ? citation.inputs : []),
    ...(Array.isArray(citation.evidence_span?.inputs) ? citation.evidence_span.inputs : [])]
    .filter((id): id is string => typeof id === "string" && Boolean(id)))];
}

/** Keep every raw record and supplement only source-compatible report cells. */
export function printReferences(citations: Citation[], report?: Report | null): PrintReference[] {
  const output: PrintReference[] = citations.map((citation) => ({ citation: structuredClone(citation) }));
  const groups = new Map<string, Citation[]>();
  for (const cell of report ? reportCells(report) : []) {
    const key = marker(cell.n), group = groups.get(key) ?? [];
    const existing = group.findIndex((candidate) => conflicts(candidate, cell).length === 0);
    if (existing >= 0) group[existing] = supplement(group[existing], cell);
    else group.push(cell);
    groups.set(key, group);
  }
  for (const [id, cells] of groups) {
    const originals = output.filter((entry) => marker(entry.citation.n) === id);
    const differing = conflicts(...originals.map((entry) => entry.citation), ...cells);
    const valid = originals.every((entry) => normalizeCitation(entry.citation) !== null);
    if (originals.length && !differing.length && valid) {
      originals.forEach((entry) => { entry.citation = supplement(entry.citation, cells[0]); });
    } else {
      const note = originals.length || cells.length > 1
        ? `Conflicting or unreadable source records for [${cells[0].n}]${differing.length ? ` (${differing.join(", ")})` : ""}. Report values are kept separate; source records were not replaced.`
        : "Report cell; included even when the narrative did not cite it.";
      originals.forEach((entry) => { entry.note = note; });
      output.push(...cells.map((citation) => ({ citation, note })));
    }
  }
  // Raw citations already contain available dependencies. Report-only inputs
  // are included above; unresolved IDs remain explicit, without invented facts.
  const identifiers = new Set(output.map((entry) => marker(entry.citation.n)));
  for (const entry of [...output]) {
    for (const id of citationInputs(entry.citation)) {
      if (identifiers.has(marker(id))) continue;
      identifiers.add(marker(id));
      output.push({ citation: { n: id, header: "Formula input" }, note: "Source details unavailable for this formula input." });
    }
  }
  return output.map((entry) => {
    const differing = conflicts(entry.citation);
    return differing.length ? { ...entry, note: [entry.note,
      `This citation contains conflicting ${differing.join(", ")} fields. Its original fields are retained below.`].filter(Boolean).join(" ") } : entry;
  });
}

export function conflictingCitationFields(citation: Citation): Record<string, unknown> | null {
  const differing = conflicts(citation), values = facts(citation);
  return differing.length ? Object.fromEntries(differing.map((key) => [key, values[key].filter(present)])) : null;
}
