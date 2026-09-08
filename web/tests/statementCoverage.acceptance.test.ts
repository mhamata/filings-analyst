/** Independent coverage continuity through actual source/record/export helpers.
 * Values and observations are labelled acceptance fixtures, not live Ford data. */
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Citation } from "../src/api/answers";
import { financialsCsv } from "../src/features/financials/export";
import type { FinancialsOut } from "../src/features/financials/models";
import { normalizeCitation } from "../src/features/research/citations";
import { createResearchPin, createResearchStore, normalizePin } from "../src/features/research/store";
import { citationStatementCoverageText, normalizeStatementCoverage } from "../src/features/financials/statementCoverage";
import { answerText, normalizeSavedAnswer, type SavedAnswer } from "../src/features/research/answerSnapshot";
import { pinReferenceText } from "../src/features/research/export";
import { investigationMarkdown } from "../src/features/research/investigationExport";
import { createInvestigationStore } from "../src/features/research/investigationStore";
import { createInvestigationBackup, parseInvestigationBackup } from "../src/features/research/investigationTransfer";

const NOW = "2026-09-08T08:30:00.123456+00:00";
const NOTE = "This compares observed financial periods with the latest locally indexed original 10-K and 10-Q. No observed gap does not establish complete line items or current publisher coverage. Unknown dates remain unassessed; financial values and their source periods are unchanged.";
function observation() {
  return { schema_version: 1, ticker: "F", cik: 37996, checked_at: NOW,
    indexed_originals: [{ accession: "0000037996-26-000080", form: "10-Q", report_date: "2026-06-30", filed: "2026-07-29" }],
    periods: [{ scope: "income", latest_period_end: "2026-03-31", newer_indexed_accessions: ["0000037996-26-000080"] }],
    status: "indexed_ahead", note: NOTE };
}
function citation(extra: unknown = observation()): Citation {
  return { n: "F-original", ticker: "F", cik: 37996, company: "Ford acceptance fixture", metric: "Revenue", value: 0, unit: "USD",
    period_end: "2026-03-31", form: "10-Q", filed_date: "2026-04-29", accession: "0000037996-26-000060",
    source_url: "https://www.sec.gov/Archives/edgar/data/37996/000003799626000060/f-20260331.htm",
    evidence_span: { kind: "structured_fact", value: 0, unit: "USD", concept: "Revenues", period_end: "2026-03-31",
      start_date: "2026-01-01", ...(extra === undefined ? {} : { statement_coverage: extra }) } };
}
function pin(source = citation()) {
  const result = createResearchPin(source, () => null, true);
  if (!result) throw new Error("The complete original fixture must remain pinnable");
  return result;
}
function answer(source = citation()): SavedAnswer {
  return { id: "answer-saved", answerId: "answer-origin", queryId: null, ticker: "F", requestTicker: "F", tickers: ["F"],
    savedAt: NOW, question: "Why are these statement periods different?", text: "The saved figure is zero [F-original].",
    trustLine: "Acceptance fixture only", route: "narrative", isSynthetic: true, sourceScope: null, limitations: [],
    report: null, reportPresentation: null, references: [{ citation: source }] };
}
function financials(available = true): FinancialsOut {
  const source = citation();
  return { ticker: "F", cik: 37996, company: "Ford acceptance fixture", source: "Acceptance fixture", is_synthetic: true,
    availability: "healthy", message: "Synthetic acceptance", notes: [], disclosed_tables: [], calculations: [], citations: [source],
    statement_coverage: observation(),
    statements: [{ statement: "income", label: "Income", cik: 37996, year_end_month: 12, flags: {},
      periods: [{ key: "Q:2026-03-31", kind: "quarter", label: "Q1 2026", start: "2026-01-01", end: "2026-03-31" }],
      lines: [{ key: "revenue", label: "Revenue", unit: "USD", kind: "duration", flow: "inflow", tagged: available,
        cells: { "Q:2026-03-31": available ? { evidence_id: "F-original", value: 0, unit: "USD", concept: "Revenues", start: "2026-01-01", end: "2026-03-31",
          form: "10-Q", filed: "2026-04-29", accession: source.accession!, primary_doc: "f-20260331.htm", frame: null,
          derived: false, derived_from: null, derivation_sources: [], formula: null, inputs: [], source_url: source.source_url! } : null } }] }] } as FinancialsOut;
}
function memoryStorage(): Storage {
  const values = new Map<string, string>();
  return { get length() { return values.size; }, key: (index) => [...values.keys()][index] ?? null,
    getItem: (key) => values.get(key) ?? null, setItem: (key, value) => { values.set(key, value); },
    removeItem: (key) => { values.delete(key); }, clear: () => values.clear() };
}
afterEach(() => vi.restoreAllMocks());

describe("coverage survives the real source and research admission boundaries", () => {
  it("retains the complete optional source span without changing the zero value or evidence identity", () => {
    const original = citation();
    const normalized = normalizeCitation(original)!;
    expect(normalized).toEqual(original);
    expect(normalized.evidence_span!.statement_coverage).toEqual(observation());
    (original.evidence_span!.statement_coverage as ReturnType<typeof observation>).status = "unassessed";
    expect((normalized.evidence_span!.statement_coverage as ReturnType<typeof observation>).status).toBe("indexed_ahead");
  });

  it("carries exact coverage through the actual pin graph validator", () => {
    const saved = pin();
    expect(normalizePin(JSON.parse(JSON.stringify(saved)))).toEqual(saved);
    expect(saved.bundle.citations[0]).toEqual(citation());
  });

  it.each(["pin", "answer"] as const)("preserves %s source coverage through saved V1, continued V2, selected backup and fresh restore", (kind) => {
    const storage = memoryStorage(), originalStore = createInvestigationStore(() => storage);
    const snapshot = kind === "pin" ? { kind, pin: pin() } : { kind, answer: answer() };
    const draftId = originalStore.getState().createInvestigation("F", { title: "Original statement scope", question: "What was available at this review?",
      attachments: [{ id: "attachment-coverage", stance: "context", note: "My scope observation", snapshot }] })!;
    const saved = originalStore.getState().saveUpdate(draftId);
    expect(saved.status).toBe("saved");
    const version = originalStore.getState().versions[saved.versionId!];
    const retained = structuredClone(version);
    const nextId = originalStore.getState().reviseVersion(version.id)!;
    originalStore.getState().updateDraft(nextId, { workingView: "A later judgment cannot rewrite the earlier source period." });
    expect(originalStore.getState().saveUpdate(nextId).status).toBe("saved");
    const file = parseInvestigationBackup(JSON.stringify(createInvestigationBackup(originalStore.getState(), [version.investigationId])));
    const targetStorage = memoryStorage(), target = createInvestigationStore(() => targetStorage);
    const preview = target.getState().previewRestore(file, [version.investigationId]);
    expect(preview.canRestore).toBe(true);
    expect(target.getState().restoreBackup(preview).status).toBe("restored");
    const reopened = createInvestigationStore(() => targetStorage);
    reopened.getState().hydrate();
    expect(reopened.getState().versions[version.id]).toEqual(retained);
    const markdown = investigationMarkdown(reopened.getState().versions[version.id], "saved");
    expect(markdown).toContain(JSON.stringify(retained, null, 2));
    expect(markdown).toContain(NOTE);
  });

  it.each([null, { schema_version: 99, note: "Unsupported future observation" }, { ...observation(), status: "complete" }])(
    "keeps malformed optional coverage as original data without losing the valid source", (extra) => {
      const original = citation(extra);
      expect(normalizeCitation(original)).toEqual(original);
      expect(pin(original).bundle.citations[0]).toEqual(original);
      expect(normalizeSavedAnswer(answer(original))!.references[0].citation).toEqual(original);
    });

  it("keeps a legacy source and saved answer readable without inventing a coverage observation", () => {
    const original = citation(); delete original.evidence_span!.statement_coverage;
    expect(normalizeCitation(original)).toEqual(original);
    expect(pin(original).bundle.citations[0]).toEqual(original);
    expect(normalizeSavedAnswer(answer(original))!.references[0].citation).toEqual(original);
    expect(pinReferenceText(original, "F")).not.toContain("indexed_ahead");
  });

  it.each(["new indexed original", "normalized period arrives", "observation clock"])("retains separately reviewed pin snapshots when only %s changes", (change) => {
    const storage = memoryStorage(), store = createResearchStore(() => storage);
    const original = pin(), firstBytes = JSON.stringify(original);
    store.getState().addPin(original);
    const nextCoverage = observation();
    if (change === "new indexed original") {
      nextCoverage.indexed_originals[0] = { ...nextCoverage.indexed_originals[0], accession: "0000037996-26-000100", report_date: "2026-09-30", filed: "2026-10-29" };
      nextCoverage.periods[0].newer_indexed_accessions = ["0000037996-26-000100"];
    } else if (change === "normalized period arrives") {
      nextCoverage.periods[0].latest_period_end = "2026-06-30";
      nextCoverage.periods[0].newer_indexed_accessions = []; nextCoverage.status = "no_observed_gap";
    } else nextCoverage.checked_at = "2026-09-08T08:31:00.123456+00:00";
    const next = pin(citation(nextCoverage));
    store.getState().addPin(next);
    const reopened = createResearchStore(() => storage); reopened.getState().hydrate();
    expect(reopened.getState().pins).toHaveLength(2);
    expect(JSON.stringify(reopened.getState().pins.find((saved) => saved.id === original.id))).toBe(firstBytes);
    expect(reopened.getState().pins.find((saved) => saved.id === next.id)!.bundle.citations[0].evidence_span!.statement_coverage).toEqual(nextCoverage);
    expect(next.rootId).toBe(original.rootId); expect(next.id).not.toBe(original.id);
  });
});

describe("optional coverage interpretation is separate from retaining source data", () => {
  it("accepts the exact owner and scope comparison without altering its recorded microsecond clock", () => {
    expect(normalizeStatementCoverage(observation(), { ticker: "F", cik: 37996 })).toEqual(observation());
  });

  it.each(["issuer", "ticker", "unknown status", "false aligned", "wrong accession", "unknown field", "invalid date", "duplicate scope", "amendment"])("refuses trustworthy interpretation for %s while preserving original source fields", (fault) => {
    const value = observation();
    if (fault === "issuer") value.cik = 320193;
    else if (fault === "ticker") value.ticker = "AAPL";
    else if (fault === "unknown status") value.status = "complete";
    else if (fault === "false aligned") value.status = "no_observed_gap";
    else if (fault === "wrong accession") value.periods[0].newer_indexed_accessions = ["0000320193-26-000020"];
    else if (fault === "unknown field") Object.assign(value, { all_lines_current: true });
    else if (fault === "invalid date") value.indexed_originals[0].report_date = "2026-06-31";
    else if (fault === "duplicate scope") value.periods.push(structuredClone(value.periods[0]));
    else value.indexed_originals[0].form = "10-Q/A";
    const source = citation(value);
    expect(normalizeStatementCoverage(value, source)).toBeNull();
    expect(citationStatementCoverageText(source)).toMatch(/could not be verified/);
    expect(normalizeCitation(source)).toEqual(source);
    expect(pinReferenceText(source, "F")).toContain("0 USD");
  });

  it("rejects a getter before reading untrusted coverage fields", () => {
    const value = observation(); let reads = 0;
    Object.defineProperty(value, "ticker", { enumerable: true, get() { reads++; return "F"; } });
    expect(normalizeStatementCoverage(value, { ticker: "F", cik: 37996 })).toBeNull();
    expect(reads).toBe(0);
  });
});

describe("coverage is visible in deliberate text exports", () => {
  it.each(["memo", "answer"] as const)("includes the saved observation and limits in the readable %s source", (kind) => {
    const text = kind === "memo" ? pinReferenceText(citation(), "F") : answerText(answer());
    expect(text).toContain("2026-03-31"); expect(text).toContain("2026-06-30");
    expect(text).toContain("0000037996-26-000080"); expect(text).toContain(NOTE);
    expect(text).toContain("0 USD");
  });

  it.each([true, false])("keeps the scope observation in CSV even when the selected line availability is %s", (available) => {
    const data = financials(available), before = JSON.stringify(data);
    const csv = financialsCsv(data, data.statements[0], "quarter");
    expect(csv).toContain("indexed_ahead"); expect(csv).toContain("2026-06-30");
    expect(csv).toContain("0000037996-26-000080");
    expect(JSON.stringify(data)).toBe(before);
    if (available) expect(csv).toContain('"2026-03-31",0,"USD"');
  });
});
