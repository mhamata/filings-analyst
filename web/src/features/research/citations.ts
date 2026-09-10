import type { Citation } from "../../api/answers";

const tickerPattern = /^[A-Z0-9][A-Z0-9.-]{0,11}$/;
const idPattern = /^[A-Za-z0-9:_-]{1,160}$/;
type JsonObject = Record<string, unknown>;
const isObject = (value: unknown): value is JsonObject => Boolean(value && typeof value === "object" && !Array.isArray(value));
const optionalText = (value: unknown) => value === undefined || value === null || typeof value === "string";
const optionalNumber = (value: unknown) => value === undefined || value === null || typeof value === "number" && Number.isFinite(value);
const inputIds = (value: unknown) => value === undefined || value === null || Array.isArray(value) && value.length <= 256 && value.every((id) => typeof id === "string" && idPattern.test(id));
const chunkIds = (value: unknown) => value === undefined || value === null || Array.isArray(value) && value.every((id) => Number.isSafeInteger(id) && id > 0);

/** Match the evidence pane's span-first precedence, including a genuine zero. */
export function normalizeCitation(value: unknown): Citation | null {
  if (!isObject(value) || !(typeof value.n === "string" && idPattern.test(value.n) || typeof value.n === "number" && Number.isSafeInteger(value.n) && value.n >= 0)) return null;
  const textFields = ["header", "snippet", "url", "source_url", "ticker", "company", "form", "filed_date", "period", "period_end", "accession", "section", "unit", "metric", "formula", "period_label"];
  if (textFields.some((key) => !optionalText(value[key]))) return null;
  if (value.ticker !== undefined && value.ticker !== null && !tickerPattern.test(value.ticker as string)) return null;
  if (["value", "cik", "tier"].some((key) => !optionalNumber(value[key]))) return null;
  if (["document_id", "chunk_id"].some((key) => value[key] !== undefined && value[key] !== null && !(Number.isSafeInteger(value[key]) && Number(value[key]) > 0))) return null;
  if (value.derived !== undefined && value.derived !== null && typeof value.derived !== "boolean") return null;
  if (!inputIds(value.inputs) || !chunkIds(value.chunk_ids)) return null;
  if (value.evidence_span !== undefined && value.evidence_span !== null && !isObject(value.evidence_span)) return null;
  const span = (value.evidence_span ?? {}) as JsonObject;
  if (["document_id", "chunk_id"].some((key) => span[key] !== undefined && span[key] !== null && !(Number.isSafeInteger(span[key]) && Number(span[key]) > 0))) return null;
  if (["kind", "text", "formula", "unit", "concept", "period_end", "start_date"].some((key) => !optionalText(span[key]))) return null;
  if (["value", "start", "end"].some((key) => !optionalNumber(span[key])) || !inputIds(span.inputs) || !chunkIds(span.chunk_ids)) return null;
  try {
    const citation = structuredClone(value) as Citation;
    for (const key of ["formula", "value", "unit", "inputs"] as const) {
      const effective = span[key] ?? value[key];
      if (effective !== undefined) Object.assign(citation, { [key]: structuredClone(effective) });
    }
    return citation;
  } catch { return null; }
}
