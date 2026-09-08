import type { components } from "../../api/types";
import type { OverviewOut } from "../../api/models";
import { fmtEps, formatHeadlineMoney } from "../../lib/format";

export type HeadlineComparison = components["schemas"]["HeadlineComparison"];
export type HeadlineObservation = components["schemas"]["HeadlineObservation"];
export type HeadlineMetric = "revenue" | "net_income" | "eps";
type JsonObject = Record<string, unknown>;
type KnownScope = "parent" | "consolidated" | "common_stockholders";
const scopes: Record<string, KnownScope> = { NetIncomeLoss: "parent", ProfitLoss: "consolidated", NetIncomeLossAvailableToCommonStockholdersBasic: "common_stockholders" };
const object = (value: unknown): value is JsonObject => Boolean(value && typeof value === "object" && !Array.isArray(value));
const finite = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value);
const date = (value: unknown): value is string => typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value)
  && Number.isFinite(Date.parse(value)) && new Date(value).toISOString().slice(0, 10) === value;
const nullableDate = (value: unknown) => value === null || date(value);
const concept = (value: unknown) => typeof value === "string" ? value.replace(/^us-gaap:/, "") : "";
const close = (left: number, right: number) => left === right || Math.abs(left - right) <= 8 * Number.EPSILON * Math.max(Math.abs(left), Math.abs(right));

function sameJson(left: unknown, right: unknown): boolean {
  if (left === right) return true;
  if (Array.isArray(left) || Array.isArray(right)) return Array.isArray(left) && Array.isArray(right)
    && left.length === right.length && left.every((value, index) => sameJson(value, right[index]));
  if (!object(left) || !object(right)) return false;
  const keys = Object.keys(left);
  return keys.length === Object.keys(right).length && keys.every((key) => Object.hasOwn(right, key) && sameJson(left[key], right[key]));
}

function originalBelongsToCompany(row: JsonObject, cik: number): boolean {
  if (typeof row.accession !== "string" || !/^\d{10}-\d{2}-\d{6}$/.test(row.accession)
    || typeof row.primary_doc !== "string" || !row.primary_doc || typeof row.url !== "string"
    || !date(row.filed_date) || !date(row.period_end) || row.filed_date < row.period_end
    || !["10-Q", "10-K", "10-Q/A", "10-K/A"].includes(String(row.form))) return false;
  const url = new URL(row.url);
  return url.protocol === "https:" && url.host === "www.sec.gov" && !url.username && !url.password
    && !url.search && !url.hash
    && url.pathname === `/Archives/edgar/data/${cik}/${row.accession.replaceAll("-", "")}/${row.primary_doc}`;
}

function residualPeriod(row: JsonObject, children: JsonObject[]): boolean {
  let cursor = Date.parse(String(children[0].period_start));
  for (const child of children.slice(1)) {
    if (Date.parse(String(child.period_start)) !== cursor) return false;
    cursor = Date.parse(String(child.period_end)) + 86_400_000;
  }
  return cursor <= Date.parse(String(children[0].period_end)) && cursor === Date.parse(String(row.period_start))
    && row.period_end === children[0].period_end;
}

function yearAgoPeriods(current: HeadlineObservation, prior: HeadlineObservation): boolean {
  if (!current.period_start || !current.period_end || !prior.period_start || !prior.period_end) return false;
  const currentLabel = /^Q([1-4]) (\d{4})$/.exec(String(current.source?.period));
  const priorLabel = /^Q([1-4]) (\d{4})$/.exec(String(prior.source?.period));
  if (!currentLabel || !priorLabel || currentLabel[1] !== priorLabel[1] || Number(currentLabel[2]) !== Number(priorLabel[2]) + 1) return false;
  const days = (end: string, start: string) => (Date.parse(end) - Date.parse(start)) / 86_400_000;
  const durations = [days(current.period_end, current.period_start) + 1, days(prior.period_end, prior.period_start) + 1];
  const separation = days(current.period_end, prior.period_end);
  // A fiscal year may have 52 or 53 weeks. Exact month/day equality would
  // incorrectly reject that valid comparison, while order alone admits years.
  return durations.every((duration) => duration >= 80 && duration <= 100) && separation >= 350 && separation <= 380;
}

// Comparison annotations cannot change the headline number or borrow another
// company's graph. A malformed optional annotation leaves the original card.
function boundedJson(value: unknown): boolean {
  let remaining = 50_000;
  const visit = (node: unknown, depth: number): boolean => {
    if (--remaining < 0 || depth > 12) return false;
    if (node === null || typeof node === "boolean" || finite(node)) return true;
    if (typeof node === "string") return node.length <= 10_000;
    if (!object(node) && !Array.isArray(node)) return false;
    if (Array.isArray(node) ? Object.getPrototypeOf(node) !== Array.prototype : ![Object.prototype, null].includes(Object.getPrototypeOf(node))) return false;
    return Reflect.ownKeys(node).every((key) => {
      if (typeof key !== "string") return false;
      const descriptor = Object.getOwnPropertyDescriptor(node, key)!;
      return "value" in descriptor && (Array.isArray(node) && key === "length" || descriptor.enumerable && visit(descriptor.value, depth + 1));
    });
  };
  return visit(value, 0);
}

function sourceScope(source: JsonObject, observation: JsonObject, metric: HeadlineMetric, cik: number): string | null {
  if (source.metric !== (metric === "eps" ? "eps_diluted" : metric)) return null;
  if (!["value", "unit", "period_start", "period_end"].every((key) => source[key] === observation[key])) return null;
  if (!Array.isArray(source.sources) || !source.sources.length || !Array.isArray(source.derivations)
    || source.sources.length + source.derivations.length > 1024 || !Array.isArray(source.root_inputs) || source.root_inputs.length !== 1) return null;
  const filed = source.sources, derived = source.derivations;
  const accessions = [...new Set(filed.map((row) => object(row) ? row.accession : null))];
  const forms = [...new Set(filed.map((row) => object(row) ? row.form : null))];
  if (!filed.every((row) => object(row) && originalBelongsToCompany(row, cik))
    || !sameJson(source.accessions, accessions) || source.accession !== (accessions.length === 1 ? accessions[0] : null)
    || source.form !== forms.join(", ") || source.filed_date !== filed.map((row) => String(row.filed_date)).sort().at(-1)
    || !filed.some((row) => row.url === source.url)) return null;
  const nodes = new Map<string, JsonObject>();
  for (const row of [...source.sources, ...source.derivations]) {
    if (!object(row) || typeof row.id !== "string" || !new RegExp(`^(?:SF|SD)-${cik}-[a-f0-9]{24}$`).test(row.id)
      || nodes.has(row.id) || !finite(row.value) || row.unit !== observation.unit
      || !date(row.period_start) || !date(row.period_end) || row.period_start > row.period_end) return null;
    nodes.set(row.id, row);
  }
  const visited = new Set<string>(), active = new Set<string>();
  const visit = (id: unknown): string | null => {
    if (typeof id !== "string" || active.has(id)) return null;
    const row = nodes.get(id); if (!row) return null;
    visited.add(id); active.add(id);
    let scope: string | null;
    if (row.derived === false) {
      if (!filed.includes(row) || !id.startsWith("SF-") || row.inputs != null && (!Array.isArray(row.inputs) || row.inputs.length > 0)) return null;
      scope = metric === "net_income" ? scopes[concept(row.concept)] ?? "unknown"
        : metric === "eps" ? concept(row.concept) === "EarningsPerShareDiluted" ? "eps" : null
          : ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet", "RevenueFromContractWithCustomerIncludingAssessedTax", "RevenuesNetOfInterestExpense"].includes(concept(row.concept)) ? "revenue" : null;
    } else {
      if (row.derived !== true || metric === "eps" || !derived.includes(row) || !id.startsWith("SD-")
        || row.op !== "subtract" || !Array.isArray(row.inputs) || row.inputs.length < 2 || row.inputs.length > 256) return null;
      const children = row.inputs.map(visit);
      if (children.some((child) => child === null)) return null;
      const values = row.inputs.map((input) => nodes.get(String(input))!.value as number);
      if (!close(values.slice(1).reduce((total, value) => total - value, values[0]), row.value as number)) return null;
      if (!residualPeriod(row, row.inputs.map((input) => nodes.get(String(input))!))) return null;
      const unique = new Set(children);
      scope = unique.size === 1 ? children[0] : "mixed";
    }
    active.delete(id);
    if (metric === "net_income" && row.earnings_scope != null && row.earnings_scope !== scope) return null;
    return scope;
  };
  const rootId = source.root_inputs[0], root = typeof rootId === "string" ? nodes.get(rootId) : undefined;
  const scope = visit(rootId);
  if (!root || scope === null || visited.size !== nodes.size
    || !["value", "unit", "period_start", "period_end"].every((key) => root[key] === observation[key])) return null;
  if (metric === "net_income") {
    const basis = scope === "mixed" ? "mixed_inputs" : scope === "unknown" ? "unknown" : root.derived ? "same_scope_inputs" : "us_gaap_concept";
    if (observation.earnings_scope !== scope || observation.earnings_scope_basis !== basis
      || source.earnings_scope !== scope || source.earnings_scope_basis !== basis) return null;
  } else if (observation.earnings_scope != null || observation.earnings_scope_basis != null) return null;
  return scope;
}

export function normalizeHeadlineComparison(value: unknown, metric: HeadlineMetric, overview: OverviewOut): HeadlineComparison | null {
  try {
    if (!boundedJson(value) || !object(value) || !Number.isSafeInteger(overview.cik) || Number(overview.cik) <= 0
      || !["increase", "decrease", "loss_to_profit", "profit_to_loss", "unchanged", "zero_base", "unavailable"].includes(String(value.change_kind))
      || value.reason !== null && (typeof value.reason !== "string" || value.reason.length > 4000)
      || value.change_ratio !== null && !finite(value.change_ratio)) return null;
    const scalar = metric === "eps" ? overview.eps : metric === "net_income" ? overview.net_income_b : overview.revenue_b;
    const ratio = metric === "eps" ? overview.eps_yoy : metric === "net_income" ? overview.net_income_yoy : overview.revenue_yoy;
    const inspect = (entry: unknown): { observation: HeadlineObservation | null; scope: string | null } | null => {
      if (entry === null) return { observation: null, scope: null };
      if (!object(entry) || !finite(entry.value) || entry.unit !== (metric === "eps" ? "USD/shares" : "USD")
        || !nullableDate(entry.period_start) || !nullableDate(entry.period_end)
        || entry.period_start !== null && entry.period_end !== null && String(entry.period_start) > String(entry.period_end)) return null;
      if (entry.source === null) return { observation: entry as HeadlineObservation, scope: null };
      if (!object(entry.source)) return null;
      const scope = sourceScope(entry.source, entry, metric, Number(overview.cik));
      return scope === null ? null : { observation: entry as HeadlineObservation, scope };
    };
    const current = inspect(value.current), prior = inspect(value.prior);
    if (!current || !prior) return null;
    const now = current.observation, then = prior.observation;
    if (now === null ? scalar !== null : (metric === "eps" ? now.value : now.value / 1e9) !== scalar) return null;
    // A second plausible graph cannot replace the evidence attached to the
    // headline. Compare complete JSON values independently of property order.
    const expectedSource = overview.metric_provenance?.[metric] ?? null;
    if (!boundedJson(expectedSource) || now && !sameJson(now.source, expectedSource)) return null;
    const comparable = Boolean(now && then && current.scope !== null && current.scope === prior.scope
      && !["unknown", "mixed"].includes(current.scope) && now.period_start && now.period_end && then.period_start && then.period_end
      && then.period_end < now.period_start && yearAgoPeriods(now, then));
    if (value.change_kind === "unavailable") {
      if (value.change_ratio !== null || ratio !== null || !value.reason) return null;
    } else {
      if (!comparable || !now || !then) return null;
      const kind = then.value === 0 ? "zero_base" : then.value < 0 && now.value > 0 ? "loss_to_profit"
        : now.value < 0 && then.value > 0 ? "profit_to_loss" : now.value > then.value ? "increase" : now.value < then.value ? "decrease" : "unchanged";
      if (value.change_kind !== kind) return null;
      if (then.value === 0) { if (value.change_ratio !== null || ratio !== null) return null; }
      else if (!finite(value.change_ratio) || !finite(ratio) || !close(value.change_ratio, ratio)
        || !close(value.change_ratio, (now.value - then.value) / Math.abs(then.value))) return null;
    }
    return structuredClone(value) as HeadlineComparison;
  } catch { return null; }
}

export function headlineObservationValue(value: HeadlineObservation): string {
  return value.unit === "USD" ? formatHeadlineMoney(value.value) : fmtEps(value.value);
}

export function headlineChangeText(value: HeadlineComparison): string {
  const current = value.current, prior = value.prior;
  if (value.change_kind === "unavailable" || !current || !prior) return value.reason || "Comparison unavailable";
  const transition = `${headlineObservationValue(prior)} → ${headlineObservationValue(current)}`;
  if (value.change_kind === "loss_to_profit") return `Loss to profit · ${transition}`;
  if (value.change_kind === "profit_to_loss") return `Profit to loss · ${transition}`;
  if (value.change_kind === "zero_base") return `Prior value was zero · ${transition}; percentage unavailable`;
  if (prior.value < 0) return `${current.value === 0 ? "Loss to break-even" : current.value > prior.value ? "Loss narrowed" : current.value < prior.value ? "Loss widened" : "Loss unchanged"} · ${transition}`;
  return `${value.change_ratio! >= 0 ? "▲" : "▼"} ${Math.abs(value.change_ratio! * 100).toFixed(1)}%`;
}
