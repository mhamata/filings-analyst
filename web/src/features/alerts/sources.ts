import { api, paths } from "../../api/client";
import type { FilingsOut } from "../../api/models";
import type { ActivityOut } from "../activity/models";
import type { ChangesOut } from "../changes/models";
import type { FilingSearchOut } from "../documents/models";
import { safeSourceUrl } from "../documents/SourceLink";
import type { AlertMatch, AlertObservation, AlertRule } from "./models";

function usable(value: { availability: string; is_synthetic: boolean; message: string }, rule: AlertRule): void {
  if (value.is_synthetic !== rule.synthetic) throw new Error("The source mode changed. This rule's saved baseline has been preserved.");
  if (value.availability === "unavailable") throw new Error(value.message || "The source is unavailable. The saved baseline has been preserved.");
}
const sourceUrl = safeSourceUrl;

/** Rules compare observed source identities; they never infer that an unseen item did not occur. */
export async function observeAlert(rule: AlertRule, signal?: AbortSignal): Promise<AlertObservation> {
  const company = `/api/companies/${encodeURIComponent(rule.ticker)}`;
  if (rule.kind === "filing") {
    const data = await api<FilingsOut>(paths.filings(rule.ticker), { signal });
    usable(data, rule);
    if (data.filings.some((filing) => filing.ticker && filing.ticker !== rule.ticker)) throw new Error("The filing list returned another company's source; the saved baseline has been preserved.");
    const matches = data.filings.flatMap((filing): AlertMatch[] => {
      const date = filing.filed || filing.date;
      // The old demo fixtures lack accession IDs. Their identities remain explicitly synthetic.
      const key = filing.accession || (rule.synthetic && date ? `demo:${filing.form}:${date}` : null);
      if (!key) return [];
      return [{ key, title: `${rule.ticker} ${filing.form} filing`, detail: `Filed ${date || "date unavailable"}. ${filing.title || ""}`,
        sourceUrl: rule.synthetic ? null : sourceUrl(filing.url), target: filing.accession ? { ticker: rule.ticker, accession: filing.accession } : null }];
    });
    return { matches, synthetic: data.is_synthetic, note: `${data.source}. Checks up to six recent 10-K, 10-Q, 8-K, 10-K/A, 10-Q/A, DEF 14A, 20-F or 6-K filings in SEC submissions. The upstream list can be cached for 30 minutes; a two-minute check does not force a fresh SEC fetch. This list is independent of passage indexing. ${data.message}` };
  }
  if (rule.kind === "risk_change") {
    const data = await api<ChangesOut>(`${company}/changes`, { signal });
    usable(data, rule);
    if (data.ticker !== rule.ticker || !data.comparison_available) throw new Error(data.message || "Two comparable indexed 10-Ks are required.");
    return { synthetic: data.is_synthetic, note: data.message,
      matches: data.rows.flatMap((row): AlertMatch[] => row.latest && (row.status === "added" || row.status === "reworded") ? [{
        key: `${row.latest.accession}:${row.id}`, title: `${rule.ticker} ${row.status === "added" ? "added" : "reworded"} risk-heading candidate`,
        detail: `${row.latest.text}${row.prior ? ` Previously: ${row.prior.text}` : ""} Heading wording is not a determination that risk changed.`,
        sourceUrl: rule.synthetic ? null : sourceUrl(row.latest.source_url),
        target: { ticker: rule.ticker, accession: row.latest.accession, documentId: row.latest.document_id, chunkId: row.latest.chunk_id, item: "1A" },
      }] : []) };
  }
  if (rule.kind === "keyword") {
    const query = new URLSearchParams({ q: rule.keyword, tickers: rule.ticker, limit: "20" });
    const data = await api<FilingSearchOut>(`/api/search?${query}`, { signal });
    usable(data, rule);
    if (data.results.some((hit) => hit.filing.ticker !== rule.ticker)) throw new Error("The search returned another company's source; the saved baseline has been preserved.");
    return { synthetic: data.is_synthetic, note: `Checks the first 20 ranked indexed matches for “${rule.keyword}”. Results can include older filings; this does not monitor every archive passage. ${data.has_more ? "More matches exist beyond this window. " : ""}${data.message}`,
      matches: data.results.map((hit) => ({ key: `${hit.filing.accession}:${hit.filing.document_id}:${hit.chunk_id}`, title: `${rule.ticker} keyword match in ${hit.filing.form}`,
        detail: `Filed ${hit.filing.filing_date}. ${hit.snippet}`, sourceUrl: rule.synthetic ? null : sourceUrl(hit.filing.source_url),
        target: { ticker: rule.ticker, accession: hit.filing.accession, documentId: hit.filing.document_id, chunkId: hit.chunk_id, item: hit.section_label } })) };
  }
  const data = await api<ActivityOut>(`${company}/activity/insiders`, { signal });
  usable(data, rule);
  if (data.ticker !== rule.ticker || data.kind !== "insiders") throw new Error("The insider source does not match this company.");
  const code = rule.kind === "insider_sale" ? "S" : "P";
  return { synthetic: data.is_synthetic, note: `${data.coverage_note} Checks available transactions in the latest five Form 4 filings. Dollar thresholds are unavailable when the filing does not identify price currency. ${data.message}`,
    matches: data.transactions.filter((row) => row.code === code).map((row) => ({ key: `${row.accession}:${row.id}`,
      title: `${rule.ticker} insider ${code === "S" ? "sale" : "purchase"} reported`,
      detail: `${row.owners.map((owner) => owner.name).join("; ")}. Form ${row.form}; ${row.security_type === "derivative" ? "derivative security" : "non-derivative security"}. Transaction ${row.transaction_date || "date unavailable"}; filed ${row.filing_date}. ${row.shares === null ? "Shares unavailable" : `${row.shares.toLocaleString("en-US")} shares`}. ${row.security_title || ""}. ${row.data_note} ${row.footnotes.join(" ")}`,
      sourceUrl: rule.synthetic ? null : sourceUrl(row.source_url), target: null })) };
}
