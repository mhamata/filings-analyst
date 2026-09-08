/** Explain attribution from the retained concepts and complete input graph.
 * This is a consistency check of research records, never a publisher check or
 * a replacement for the issuer's original row wording. */
export type EarningsScope = "parent" | "consolidated" | "common_stockholders" | "unknown" | "mixed";
export type EarningsScopeBasis = "us_gaap_concept" | "same_scope_inputs" | "unknown" | "mixed_inputs";
export interface EarningsContext { scope: EarningsScope; role: "numerator" | "denominator"; label: string; note: string }
export interface EarningsMetadata { earnings_scope?: EarningsScope | null; earnings_scope_basis?: EarningsScopeBasis | null; earnings_context?: EarningsContext | null }
export type EarningsResolver = (id: string) => unknown | null | undefined;
export interface EarningsMeaning { scope: EarningsScope | null; scopeLabel: string | null; context: EarningsContext | null; contextNote: string | null; summary: string | null; warnings: string[]; text: string }
type RecordValue = Record<string, unknown>;
const object = (value: unknown): value is RecordValue => Boolean(value && typeof value === "object" && !Array.isArray(value));
const present = (value: unknown) => value !== null && value !== undefined;
const scopes: EarningsScope[] = ["parent", "consolidated", "common_stockholders", "unknown", "mixed"];
const bases: EarningsScopeBasis[] = ["us_gaap_concept", "same_scope_inputs", "unknown", "mixed_inputs"];
const concepts: Record<string, EarningsScope> = { NetIncomeLoss: "parent", ProfitLoss: "consolidated", NetIncomeLossAvailableToCommonStockholdersBasic: "common_stockholders" };
const labels: Record<EarningsScope, string> = { parent: "net income attributable to parent", consolidated: "consolidated net income including noncontrolling interests", common_stockholders: "net income available to common stockholders", unknown: "earnings with unknown attribution", mixed: "earnings with mixed attribution" };
const conceptName = (value: unknown) => typeof value === "string" && (!value.includes(":") || value.startsWith("us-gaap:")) ? value.replace(/^us-gaap:/, "") : "";
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
const exactDate = (value: unknown): value is string => typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(Date.parse(`${value}T00:00:00Z`)) && new Date(`${value}T00:00:00Z`).toISOString().slice(0, 10) === value;
function period(record: RecordValue): { start: unknown; end: unknown } {
  const span = object(record.evidence_span) ? record.evidence_span : {};
  return { start: record.start_date ?? record.period_start ?? record.start ?? span.start_date,
    end: record.period_end ?? record.end ?? span.period_end };
}

/** Duplicate identifiers are ambiguous even if one happens to look useful. */
export function earningsCitationResolver(citations: readonly unknown[]): EarningsResolver {
  const sources = new Map<string, unknown | null>();
  for (const citation of citations) if (object(citation) && (typeof citation.n === "string" || typeof citation.n === "number")) {
    const key = String(citation.n); sources.set(key, sources.has(key) ? null : citation);
  }
  return (id) => sources.get(id) ?? null;
}

interface Examined { record: RecordValue; scope: EarningsScope | null; concepts: Set<string>; complete: boolean; children: Examined[]; context: EarningsContext | null; annotated: boolean }

/** Legacy embedded statement originals omit fields owned by their containing
 * observation. Read those defaults without changing stored records; an explicit
 * child field, including null or a source-span field, always takes precedence.
 * Dates, amounts and attribution are never inherited. */
function embeddedDefaults(child: unknown, parent: RecordValue): RecordValue {
  if (!object(child)) return {};
  const ownSpan = object(child.evidence_span) ? child.evidence_span : {};
  const parentSpan = object(parent.evidence_span) ? parent.evidence_span : {};
  return Object.fromEntries(["unit", "ticker", "cik", "taxonomy", "namespace"].flatMap((key) => {
    const value = parent[key] ?? parentSpan[key];
    return !Object.hasOwn(child, key) && !Object.hasOwn(ownSpan, key) && present(value) ? [[key, value]] : [];
  }));
}

export function earningsMeaning(value: unknown, resolve?: EarningsResolver): EarningsMeaning {
  const warnings = new Set<string>();
  const warn = (detail: string) => warnings.add(`Earnings meaning unverified: ${detail} Original figures and source wording are retained.`);
  let visited = 0;
  const examine = (input: unknown, ancestors: Set<object>, depth: number, defaults: RecordValue = {}): Examined => {
    const empty = (record: RecordValue = {}): Examined => ({ record, scope: "unknown", concepts: new Set(), complete: false, children: [], context: null, annotated: false });
    if (!object(input) || depth > 24 || ++visited > 512 || ancestors.has(input)) { warn("The source inputs are missing, cyclic or too large."); return empty(); }
    let record = Object.keys(defaults).length ? { ...defaults, ...input } : input;
    // Metric points and financial cells refer to their own citation. Check
    // both representations instead of letting the display point overwrite it.
    if (!present(input.n) && typeof input.evidence_id === "string" && resolve) {
      const reference = resolve(input.evidence_id);
      if (object(reference)) {
        for (const key of ["value", "unit", "ticker", "cik", "earnings_scope", "earnings_scope_basis", "earnings_context"]) {
          const recorded = reference[key] ?? (object(reference.evidence_span) ? reference.evidence_span[key] : undefined);
          if (present(input[key]) && present(recorded) && !same(input[key], recorded)) warn(`The displayed ${key.replaceAll("_", " ")} conflicts with its source.`);
        }
        record = { ...reference, ...input, evidence_span: reference.evidence_span };
      } else if (present(input.earnings_scope) || present(input.earnings_context)) warn("The referenced source is missing or ambiguous.");
    }
    const span = object(record.evidence_span) ? record.evidence_span : {};
    let invalid = false;
    const field = (key: string): unknown => {
      if (present(record[key]) && present(span[key]) && !same(record[key], span[key])) { invalid = true; warn(`The citation and source span disagree about ${key.replaceAll("_", " ")}.`); }
      return record[key] ?? span[key];
    };
    for (const key of ["value", "unit", "ticker", "cik", "accession", "period_end", "start_date", "inputs", "op", "taxonomy", "namespace"]) field(key);
    const ownPeriod = period({ ...record, evidence_span: undefined }), spanPeriod = period(span);
    if (present(ownPeriod.start) && present(spanPeriod.start) && ownPeriod.start !== spanPeriod.start || present(ownPeriod.end) && present(spanPeriod.end) && ownPeriod.end !== spanPeriod.end) { invalid = true; warn("The recorded source periods conflict."); }
    const ownConcept = conceptName(record.concept), spanConcept = conceptName(span.concept);
    if (present(record.concept) && present(span.concept) && ownConcept !== spanConcept) { invalid = true; warn("The recorded source concepts conflict."); }
    const concept = ownConcept || spanConcept;
    if (concept && ["taxonomy", "namespace"].some((key) => present(field(key)) && field(key) !== "us-gaap")) { invalid = true; warn("The source explicitly identifies a non-US-GAAP or unknown taxonomy; the concept name alone cannot establish earnings attribution."); }
    const claim = field("earnings_scope"), basis = field("earnings_scope_basis"), rawContext = field("earnings_context");
    const annotated = present(claim) || present(basis) || present(rawContext);
    if ((concepts[concept] || concept === "NetCashProvidedByUsedInOperatingActivities") && (typeof field("value") !== "number" || !Number.isFinite(field("value")) || field("unit") !== "USD")) { invalid = true; warn("The earnings or cash-flow source lacks a finite USD observation."); }
    if (present(claim) && !scopes.includes(claim as EarningsScope) || present(basis) && !bases.includes(basis as EarningsScopeBasis)) { invalid = true; warn("The recorded attribution or its basis is malformed."); }
    let context: EarningsContext | null = null;
    if (present(rawContext)) {
      if (!object(rawContext) || !scopes.includes(rawContext.scope as EarningsScope) || !["numerator", "denominator"].includes(String(rawContext.role))
        || typeof rawContext.label !== "string" || rawContext.label !== labels[rawContext.scope as EarningsScope]
        || typeof rawContext.note !== "string" || !rawContext.note.trim() || rawContext.note.length > 5000
        || Object.keys(rawContext).some((key) => !["scope", "role", "label", "note"].includes(key))) { invalid = true; warn("The recorded ratio qualification is malformed."); }
      else context = rawContext as unknown as EarningsContext;
    }
    const rawInputs = field("inputs");
    const ids = Array.isArray(rawInputs) && rawInputs.every((id) => typeof id === "string" && id.length > 0) ? rawInputs as string[] : [];
    if (present(rawInputs) && (!Array.isArray(rawInputs) || ids.length !== rawInputs.length)) { invalid = true; warn("The recorded formula input identifiers are malformed."); }
    const embedded = Array.isArray(record.derivation_sources) ? record.derivation_sources : [];
    const derived = record.derived === true || span.kind === "derived_fact" || ids.length > 0 || embedded.length > 0;
    const next = new Set(ancestors).add(input);
    const children = ids.length ? ids.map((id) => examine(resolve?.(id), next, depth + 1))
      : embedded.map((child) => examine(child, next, depth + 1, embeddedDefaults(child, record)));
    if (derived && !children.length) { invalid = true; if (annotated || concepts[concept]) warn("The complete original inputs are unavailable."); }
    for (const child of children) for (const key of ["ticker", "cik"]) {
      const childSpan = object(child.record.evidence_span) ? child.record.evidence_span : {};
      const owner = record[key] ?? span[key], childOwner = child.record[key] ?? childSpan[key];
      if (present(owner) && present(childOwner) && owner !== childOwner) { invalid = true; warn("A formula input belongs to a different company."); }
    }
    const terminalConcepts = derived ? new Set(children.flatMap((child) => [...child.concepts])) : new Set(concept ? [concept] : []);
    const childScopes = new Set(children.map((child) => child.scope));
    let scope: EarningsScope | null = concepts[concept] ?? null;
    if (derived) {
      const known = new Set([...childScopes, ...(scope ? [scope] : [])].filter((s) => s && s !== "unknown" && s !== "mixed"));
      scope = known.size > 1 || childScopes.has("mixed") ? "mixed" : children.length && children.every((child) => child.scope && child.scope !== "unknown") && known.size === 1 ? [...known][0]! : scope ? "unknown" : null;
    }
    // A sum's own dates must follow its selected normalized observations.
    // Checking only a ratio and numerator against each other would accept
    // coherently relabelled dates over an unchanged four-quarter source graph.
    // A derived Q4 keeps its own interval here, not its annual leaf's start.
    if (derived && field("op") === "sum" && scope && scope !== "unknown" && scope !== "mixed") {
      const intervals = children.map((child) => period(child.record));
      const window = period(record);
      const consecutive = intervals.length >= 2 && intervals.every((interval, index) =>
        exactDate(interval.start) && exactDate(interval.end) && interval.start <= interval.end
        && (index === 0 || Date.parse(String(intervals[index - 1].end)) + 86_400_000 === Date.parse(interval.start)));
      if (!consecutive || window.start !== intervals[0]?.start || window.end !== intervals.at(-1)?.end) {
        invalid = true; warn("The summed earnings period does not match its complete chronological source intervals.");
      }
    }
    const complete = !invalid && (!derived || children.length >= 2 && children.every((child) => child.complete));
    if (present(claim) && claim !== scope || present(basis) && basis !== (scope === "mixed" ? "mixed_inputs" : !scope || scope === "unknown" ? "unknown" : derived ? "same_scope_inputs" : "us_gaap_concept")) { invalid = true; warn("Recorded attribution does not match the original concept or every formula input."); }
    if (scope === "mixed") warn("The formula combines parent, consolidated or common-stockholder earnings bases.");
    return { record, scope, concepts: terminalConcepts, complete: complete && !invalid, children, context, annotated };
  };
  if (!object(value)) return { scope: null, scopeLabel: null, context: null, contextNote: null, summary: null, warnings: [], text: "" };
  const result = examine(value, new Set(), 0);
  const relevant = (entry: Examined): boolean => entry.annotated || Boolean(entry.scope && entry.scope !== "unknown") || entry.children.some(relevant);
  if (!relevant(result)) return { scope: null, scopeLabel: null, context: null, contextNote: null, summary: null, warnings: [], text: "" };
  let scopeLabel: string | null = null, contextNote: string | null = null;
  const shortLabels: Record<EarningsScope, string> = { parent: "Parent-attributable earnings", consolidated: "Consolidated earnings including noncontrolling interests", common_stockholders: "Earnings available to common stockholders", mixed: "Mixed earnings attribution", unknown: "Unknown earnings attribution" };
  let summary = result.scope ? shortLabels[result.scope] : null;
  if (result.scope && result.scope !== "unknown" && result.scope !== "mixed" && result.complete) scopeLabel = `Earnings basis: ${labels[result.scope]}. Based on recorded US GAAP concepts; the issuer’s original row wording remains separate.`;
  // A ratio's earnings role is explained by its context below; the ratio
  // itself is not an earnings amount with a missing attribution.
  else if (result.scope || result.annotated && !result.context) scopeLabel = "Earnings basis: unavailable or mixed in the retained source inputs.";
  if (result.context) {
    const context = result.context;
    const target = result.children[context.role === "numerator" ? 0 : 1];
    const other = result.children[context.role === "numerator" ? 1 : 0];
    const span = object(result.record.evidence_span) ? result.record.evidence_span : {};
    const targetPeriod = target ? period(target.record) : { start: null, end: null }, otherPeriod = other ? period(other.record) : { start: null, end: null };
    const rootPeriod = period(result.record);
    const sameRootPeriod = exactDate(rootPeriod.start) && exactDate(rootPeriod.end) && same(rootPeriod, targetPeriod);
    const matchedPeriods = exactDate(targetPeriod.start) && exactDate(targetPeriod.end) && targetPeriod.start <= targetPeriod.end && same(targetPeriod, otherPeriod);
    // ROE uses a duration earnings numerator and two dated equity balances.
    // Equal units alone cannot establish either equity ownership or its window.
    const equityConcepts: Record<string, EarningsScope> = { StockholdersEquity: "parent", StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest: "consolidated", CommonStockholdersEquity: "common_stockholders" };
    const equity = result.children.slice(1), op = result.record.op ?? span.op;
    const datedEquity = op === "ratio_to_avg" && context.role === "numerator" && result.children.length === 3
      && sameRootPeriod && exactDate(targetPeriod.start) && exactDate(targetPeriod.end)
      && equity.every((entry) => entry.complete && (!present(period(entry.record).start) || period(entry.record).start === "")
        && entry.concepts.size === 1 && equityConcepts[[...entry.concepts][0]] === context.scope
        && (entry.record.unit ?? (object(entry.record.evidence_span) ? entry.record.evidence_span.unit : undefined)) === "USD"
        && typeof entry.record.value === "number" && Number.isFinite(entry.record.value))
      && period(equity[0].record).end === targetPeriod.end
      && exactDate(period(equity[1].record).end)
      && Date.parse(String(period(equity[1].record).end)) + 86_400_000 === Date.parse(targetPeriod.start)
      && Number(equity[0].record.value) / 2 + Number(equity[1].record.value) / 2 > 0;
    const orderedRatio = op === "ratio" && result.children.length === 2 && sameRootPeriod && matchedPeriods;
    if (!result.complete || !(orderedRatio || datedEquity) || !target?.complete || target.scope !== context.scope || context.scope === "unknown" || context.scope === "mixed") warn("The ratio qualification cannot be established from its complete ordered source inputs and matching periods.");
    else {
      contextNote = `Recorded ratio qualification: ${context.note}`;
      summary = `${context.role === "denominator" ? "Denominator" : "Numerator"}: ${shortLabels[context.scope].toLowerCase()}`;
      const cash = other?.complete && other.concepts.size === 1 && other.concepts.has("NetCashProvidedByUsedInOperatingActivities");
      if (/operating cash flow/i.test(context.note) && (!cash || context.role !== "denominator")) warn("The recorded cash-flow qualification does not match the other formula input.");
      if (cash && context.role === "denominator") { summary = `Consolidated operating cash flow ÷ ${shortLabels[context.scope].toLowerCase()}`; contextNote += `\nRatio basis: consolidated operating cash flow ÷ ${labels[context.scope]}. ${context.scope === "consolidated" ? "Common-stockholder earnings are not inferred." : "No adjustment between consolidated cash flow and this earnings basis is inferred."}`; }
      contextNote += "\nThis checks the recorded source/input basis, not independent source verification.";
    }
  }
  // A forged annotation must not be promoted by a sound-looking concept on
  // another record. Keep all amounts and original fields readable elsewhere.
  if (warnings.size) { summary = "Earnings basis unverified"; scopeLabel = result.scope || result.annotated ? "Earnings basis: unverified; inspect the original figures and inputs." : null; contextNote = null; }
  const notes = [...warnings];
  return { scope: result.scope, scopeLabel, context: contextNote && !warnings.size ? result.context : null, contextNote, summary, warnings: notes, text: [scopeLabel, contextNote, ...notes].filter(Boolean).join("\n") };
}
