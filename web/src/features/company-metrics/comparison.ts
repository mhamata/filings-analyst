import type { CompanyMetricRow, CompanyMetricsOut } from "./models";
import type { Citation } from "../../api/answers";
import { citationInputs, conflictingCitationFields } from "../chat/printReferences";
import { normalizeCitation } from "../research/citations";
import { earningsCitationResolver } from "../financials/earningsMeaning";
import { comparableEarningsContext, earningsComparisonMetric, earningsComparisonReason } from "./earningsComparison";

export const METRIC_BATCH_SIZE = 20;
type PeerStatus = CompanyMetricsOut["peer_statuses"][number];
type PeerMember = NonNullable<CompanyMetricRow["median"]>["members"][number];
type PeerExclusion = NonNullable<NonNullable<CompanyMetricRow["median"]>["excluded"]>[number];
export interface PeerObservation {
  status: PeerStatus;
  rows: Record<string, { member?: PeerMember; reason?: string; observation?: PeerMember | null }>;
}
export type PeerObservations = Record<string, PeerObservation>;

export const watchedPeers = (ticker: string, watchlist: string[]) =>
  [...new Set(watchlist.map((symbol) => symbol.trim().toUpperCase()).filter((symbol) => symbol && symbol !== ticker.toUpperCase()))];
export function peerBatches(peers: string[]): string[][] {
  return Array.from({ length: Math.ceil(peers.length / METRIC_BATCH_SIZE) }, (_, index) => peers.slice(index * METRIC_BATCH_SIZE, (index + 1) * METRIC_BATCH_SIZE));
}
const issuer = (value: number | null | undefined): value is number => typeof value === "number" && Number.isSafeInteger(value) && value > 0;
const timestamp = (value: string | null | undefined) => typeof value === "string" && /(?:Z|[+-]\d{2}:\d{2})$/.test(value) && Number.isFinite(Date.parse(value));
const day = (value: unknown): value is string => typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value)
  && Number.isFinite(Date.parse(value)) && new Date(value).toISOString().slice(0, 10) === value;
const same = (left: unknown, right: unknown) => JSON.stringify(left) === JSON.stringify(right);

/** A numeric comparison requires the same closed graph that its source action
 * exposes. Never normalize away contradictory raw/span fields or choose an ID
 * from duplicated records. Formula inputs may span different filed periods. */
function completePeerSource(member: PeerMember): boolean {
  const rawSources = member.bundle?.citations;
  if (!Array.isArray(rawSources) || !rawSources.length || rawSources.length > 2048) return false;
  const sources = new Map<string, Citation>();
  for (const raw of rawSources) {
    const source = normalizeCitation(raw);
    if (!source || conflictingCitationFields(raw)) return false;
    const id = String(source.n), span = source.evidence_span ?? {};
    if (sources.has(id) || source.ticker !== member.ticker || source.cik !== member.cik
      || (span.ticker != null && span.ticker !== member.ticker) || (span.cik != null && span.cik !== member.cik)
      || typeof source.value !== "number" || !Number.isFinite(source.value) || !source.unit?.trim()
      || !day(source.period_end ?? span.period_end)) return false;
    sources.set(id, source);
  }
  const root = sources.get(member.evidence_id);
  if (!root || root.value !== member.value || root.unit !== "ratio" || (root.period_end ?? root.evidence_span?.period_end) !== member.period_end) return false;
  const complete = new Set<string>(), visiting = new Set<string>();
  const visit = (id: string, depth: number): boolean => {
    if (depth > 64 || visiting.has(id)) return false;
    if (complete.has(id)) return true;
    const source = sources.get(id);
    if (!source) return false;
    const inputs = citationInputs(source), derived = source.derived === true || source.evidence_span?.kind === "derived_fact";
    // Actual demo statement leaves intentionally have no SEC accession. Their
    // explicit synthetic tag and absent external URL identify that exception;
    // live facts continue to require the original filing accession.
    const syntheticLeaf = member.bundle.is_synthetic && ["SYNTHETIC", "SYNTHETIC FIXTURE"].includes(source.form ?? "")
      && !source.source_url && !source.url;
    if (derived ? !source.formula?.trim() || !inputs.length : inputs.length > 0 || (!source.accession?.trim() && !syntheticLeaf)) return false;
    visiting.add(id);
    if (!inputs.every((input) => visit(input, depth + 1))) return false;
    visiting.delete(id); complete.add(id);
    return true;
  };
  return visit(member.evidence_id, 0);
}

/** A later response supplies peers only after proving the original comparison basis. */
export function validateMetricBatch(data: CompanyMetricsOut, ticker: string, mode: "quarterly" | "ttm", peers: string[], synthetic: boolean, baseline: CompanyMetricsOut | null): void {
  if (data.ticker !== ticker || data.mode !== mode || data.is_synthetic !== synthetic || !issuer(data.cik)
    || !timestamp(data.snapshot_at) || (data.peer_reference_period_end !== null && !day(data.peer_reference_period_end))
    || !same(data.peer_tickers, peers) || !Array.isArray(data.peer_statuses) || data.peer_statuses.length !== peers.length
    || new Set(data.peer_statuses.map((status) => status.ticker)).size !== peers.length
    || data.peer_statuses.some((status) => !peers.includes(status.ticker)
      || !["available", "unavailable", "duplicate", "unassessed"].includes(status.status)
      || (status.cik !== null && !issuer(status.cik))
      || (status.snapshot_at !== null && !timestamp(status.snapshot_at))
      || (status.status === "available" && (!issuer(status.cik) || !timestamp(status.snapshot_at))))) {
    throw new Error("The metric response did not match the requested companies or source identity.");
  }
  if (baseline && (data.cik !== baseline.cik || data.peer_reference_period_end !== baseline.peer_reference_period_end)) {
    throw new Error("The company's comparison period changed. Reload the comparison to use one source period.");
  }
  const definitions = (value: CompanyMetricsOut) => value.rows.map((row) => [row.key, row.display, row.definition]);
  if (!Array.isArray(data.rows) || new Set(data.rows.map((row) => row.key)).size !== data.rows.length
    || (baseline && !same(definitions(data), definitions(baseline)))) {
    throw new Error("The metric definitions changed between comparison batches.");
  }
  const statuses = new Map(data.peer_statuses.map((status) => [status.ticker, status]));
  for (const row of data.rows) {
    if (!["percent", "multiple"].includes(row.display)) continue;
    if (!row.median || !Array.isArray(row.median.members) || !Array.isArray(row.median.excluded)) throw new Error("Peer coverage is missing from this metric.");
    const members = row.median.members;
    const covered = [...members.map((member) => member.ticker), ...row.median.excluded.map((entry) => entry.ticker)];
    if (covered.length !== peers.length || new Set(covered).size !== peers.length || covered.some((symbol) => !peers.includes(symbol))
      || row.median.excluded.some((entry) => !entry.reason?.trim())) throw new Error("Peer coverage does not account for each requested company.");
    // An excluded observation is still a source action. Validate its owner and
    // graph without claiming its period or earnings basis fits the aggregate.
    for (const [member, eligible] of [...members.map((member) => [member, true] as const),
      ...row.median.excluded.filter((entry) => entry.observation).map((entry) => [entry.observation!, false] as const)]) {
      const status = statuses.get(member.ticker);
      if (!status || eligible && status.status !== "available" || !issuer(member.cik) || member.cik !== status.cik || eligible && member.cik === data.cik
        || !Number.isFinite(member.value) || !timestamp(member.snapshot_at) || member.snapshot_at !== status.snapshot_at
        || !day(member.period_end) || eligible && (data.peer_reference_period_end === null
        || Math.abs(Date.parse(member.period_end) - Date.parse(data.peer_reference_period_end)) > 45 * 86_400_000)
        || member.bundle?.ticker !== member.ticker || member.bundle?.is_synthetic !== synthetic
        || !completePeerSource(member)) throw new Error("A peer value did not preserve its company, period and complete source graph.");
    }
    if (row.median.excluded.some((entry) => entry.observation && entry.observation.ticker !== entry.ticker)) throw new Error("An excluded observation belongs to a different company.");
  }
}

export function batchObservations(data: CompanyMetricsOut): PeerObservations {
  return Object.fromEntries(data.peer_statuses.map((status) => [status.ticker, { status, rows: Object.fromEntries(data.rows.filter((row) => row.median).map((row) => [row.key, {
    member: row.median!.members.find((member) => member.ticker === status.ticker),
    reason: row.median!.excluded?.find((entry) => entry.ticker === status.ticker)?.reason,
    observation: row.median!.excluded?.find((entry) => entry.ticker === status.ticker)?.observation,
  }])) }]));
}

export function unassessedPeer(ticker: string, reason: string): PeerObservation {
  return { status: { ticker, cik: null, status: "unassessed", reason, snapshot_at: null }, rows: {} };
}

/** Combine raw observations, never medians of batches or duplicate share classes. */
export function mergeMetricPeers(baseline: CompanyMetricsOut, peers: string[], observations: PeerObservations): CompanyMetricsOut {
  const issuers = new Map<number, string>([[baseline.cik, baseline.ticker]]);
  const statuses = peers.map((ticker): PeerStatus => {
    const status = observations[ticker]?.status ?? unassessedPeer(ticker, "Waiting for this comparison batch.").status;
    if (status.status !== "available" || !issuer(status.cik)) return status;
    const existing = issuers.get(status.cik);
    if (existing) return { ...status, status: "duplicate", reason: `Same verified issuer as ${existing}; counted once.` };
    issuers.set(status.cik, ticker);
    return status;
  });
  const rows = baseline.rows.map((row) => {
    if (!row.median) return row;
    const members: PeerMember[] = [], excluded: PeerExclusion[] = [];
    const sensitive = earningsComparisonMetric(row.key);
    const selected = sensitive ? comparableEarningsContext(row.key, row.latest, earningsCitationResolver(baseline.bundle.citations)) : null;
    for (const status of statuses) {
      const observed = observations[status.ticker]?.rows[row.key];
      const member = observed?.member;
      const context = sensitive && member && completePeerSource(member)
        ? comparableEarningsContext(row.key, member, earningsCitationResolver(member.bundle.citations)) : null;
      const meaningProblem = sensitive ? earningsComparisonReason(selected, context) : null;
      if (status.status === "available" && member && !observed.reason && !meaningProblem) members.push(member);
      else {
        const observation = member ?? observed?.observation;
        const reason = status.status !== "available" ? status.reason ?? "This peer was not eligible for the comparison."
          : observed?.reason ?? meaningProblem ?? "This metric has no compatible source-bearing value.";
        // Do not turn a backend exclusion back into a member when another
        // batch arrives, even if its retained observation is numerically valid.
        excluded.push({ ticker: status.ticker, reason, ...(observation ? { observation } : {}) });
      }
    }
    const sorted = members.map((member) => member.value).sort((left, right) => left - right);
    const middle = Math.floor(sorted.length / 2);
    // Halving both operands avoids overflow without changing the median rule.
    const value = sorted.length ? sorted.length % 2 ? sorted[middle] : sorted[middle - 1] / 2 + sorted[middle] / 2 : null;
    return { ...row, median: { ...row.median, value, count: members.length, members, excluded,
      ...(sensitive ? { earnings_context: selected, reason: selected ? null : earningsComparisonReason(null, null) } : {}) } };
  });
  return { ...baseline, peer_tickers: peers, peer_statuses: statuses, rows,
    availability: statuses.some((status) => status.status === "unassessed") && baseline.availability === "healthy" ? "degraded" : baseline.availability };
}
