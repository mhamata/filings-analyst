import type { IngestionPolicy } from "../../api/models";

const FORMS = new Set(["10-K", "10-K/A", "10-Q", "10-Q/A", "8-K"]);
const decimal = (value: unknown): value is string => typeof value === "string" && value.trim() === value && /^(?:0|[1-9]\d*)(?:\.\d{1,12})?$/.test(value);

/** A missing or malformed spending review never authorizes a request. The
 * server rechecks this exact policy identity before any external work. */
export function reviewedIngestionPolicy(value: unknown): IngestionPolicy | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const p = value as Record<string, unknown>;
  if (typeof p.policy_id !== "string" || p.policy_id.length !== 64 || !/^[a-f0-9]{64}$/.test(p.policy_id) ||
      p.lookback_years !== 5 || p.earnings_8k_only !== true || p.requires_user_key !== true ||
      p.scope !== "embedding_input_only" || p.sdk_retries !== 0 ||
      typeof p.since_date !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(p.since_date) ||
      !Number.isFinite(Date.parse(p.since_date)) || new Date(p.since_date).toISOString().slice(0, 10) !== p.since_date ||
      !Array.isArray(p.supported_forms) || p.supported_forms.length !== 5 ||
      new Set(p.supported_forms).size !== p.supported_forms.length || p.supported_forms.some((form) => typeof form !== "string" || !FORMS.has(form)) ||
      typeof p.embedding_model !== "string" || p.embedding_model.trim() !== p.embedding_model || !/^[A-Za-z0-9_.:-]{1,120}$/.test(p.embedding_model) ||
      typeof p.max_input_tokens !== "number" || !Number.isSafeInteger(p.max_input_tokens) || p.max_input_tokens <= 0 ||
      !decimal(p.max_usd) || Number(p.max_usd) <= 0 || Number(p.max_usd) > 1 ||
      !decimal(p.input_usd_per_million) || Number(p.input_usd_per_million) <= 0 ||
      p.max_input_tokens * Number(p.input_usd_per_million) / 1_000_000 > Number(p.max_usd) + 1e-12 ||
      !(p.filing_limit === null || typeof p.filing_limit === "number" && Number.isSafeInteger(p.filing_limit) && p.filing_limit > 0)) return null;
  return { ...p, supported_forms: [...p.supported_forms] } as unknown as IngestionPolicy;
}

export function ingestionPolicyIdentity(policy: IngestionPolicy): string {
  return JSON.stringify([policy.policy_id, policy.lookback_years, policy.since_date, policy.supported_forms,
    policy.embedding_model, policy.max_input_tokens, policy.max_usd, policy.input_usd_per_million, policy.filing_limit]);
}
