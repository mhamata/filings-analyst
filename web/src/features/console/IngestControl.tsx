import { useEffect, useRef, useState } from "react";
import { useCompany, useRuntime } from "../../api/queries";
import type { IngestionPolicy } from "../../api/models";
import { useSettingsStore } from "../../state/settings";
import { useAppStore } from "../../state/store";
import { useChatStore } from "../../state/chat";
import { looksLikeKey } from "../settings/KeyPanel";
import { useDialogFocus } from "../settings/useDialogFocus";
import { IngestProgressView } from "./IngestButton";
import { ingestionPolicyIdentity, reviewedIngestionPolicy } from "./ingestionPolicy";
import { useIngestReview } from "./ingestReview";
import { useIngest, type IngestProgress } from "./useIngest";
import "./ingest.css";

const dollars = (value: string) => `US$${Number(value).toFixed(2)}`;
const stoppedText: Record<string, string> = {
  embedding_budget: "The embedding allowance was reached. Remaining filings were not started.",
  provider_quota: "OpenAI reported a quota limit. Remaining filings were not started.",
  provider_access: "OpenAI rejected this key or its embedding permission. Check the key in Settings before another reviewed run.",
  filing_limit: "This run reached its filing limit. More filings remain in the selected scope.",
};

function BudgetReview({ policy }: { policy: IngestionPolicy }) {
  return <section className="ingest-budget" aria-label="Ingestion scope and spending limit">
    <p><strong>Maximum {dollars(policy.max_usd)} per run</strong> for indexing, charged to your OpenAI key.</p>
    <p><strong>Past 5 years · filed since {policy.since_date}</strong></p>
    <p>Annual and quarterly reports (10-K, 10-Q), amendments, and earnings-release HTML attachments from Item 2.02 8-K filings.</p>
    <p>Existing indexed sources are kept. Missing filings are attempted within this limit; any remaining gaps appear below.</p>
    {policy.filing_limit !== null && <p>This deployment allows at most {policy.filing_limit.toLocaleString()} filing attempts per run.</p>}
    <details><summary>Embedding allowance details</summary>
      <dl><dt>Model</dt><dd>{policy.embedding_model}</dd><dt>Input allowance</dt><dd>{policy.max_input_tokens.toLocaleString()} tokens</dd>
        <dt>Recorded input price</dt><dd>US${policy.input_usd_per_million} per million tokens</dd><dt>Automatic paid retries</dt><dd>None</dd></dl>
      <p>This indexing allowance covers this run’s embedding inputs at the recorded price. It does not cover separate research questions.</p>
    </details>
  </section>;
}

function RunDetails({ progress, onViewCoverage }: { progress: IngestProgress; onViewCoverage: () => void }) {
  const result = progress.result;
  const reserved = result?.embedding_budget?.reserved_usd;
  return <section className="ingest-run" aria-label={`Ingestion progress for ${progress.ticker}`}>
    <h3>{progress.ticker} · {progress.state === "running" ? "In progress" : progress.state === "partial" ? "Finished with gaps" : progress.state === "error" ? "Needs review" : "Run finished"}</h3>
    <IngestProgressView progress={progress} />
    <button type="button" onClick={onViewCoverage}>View company coverage for {progress.ticker}</button>
    <p className="hint">Started for {progress.ticker}, with a {dollars(progress.policy.max_usd)} embedding-input limit and filings since {progress.policy.since_date}.</p>
    {progress.state === "running" && <p>You can close this drawer and change company. This run stays with {progress.ticker}. Keep this tab open to follow progress; closing the drawer does not cancel work.</p>}
    {result && <>
      <dl className="ingest-counts">
        <dt>Supported filings in scope</dt><dd>{result.scoped_filings?.toLocaleString() ?? "Not confirmed"}</dd>
        <dt>Indexed in scope</dt><dd>{result.indexed_filings?.toLocaleString() ?? "Not confirmed"}</dd>
        <dt>Ingested this run</dt><dd>{result.filings_ingested.toLocaleString()}</dd>
        <dt>Failed this run</dt><dd>{result.failed.toLocaleString()}</dd>
        <dt>Remaining filings</dt><dd>{result.remaining_filings?.toLocaleString() ?? "Not confirmed"}</dd>
        <dt>Total scope gaps</dt><dd>{result.scope_gaps?.toLocaleString() ?? "Not confirmed"}</dd>
        <dt>New passages</dt><dd>{result.chunks.toLocaleString()}</dd>
        <dt>Financial fact rows</dt><dd>{result.fact_rows.toLocaleString()}</dd>
      </dl>
      {Boolean(result.protected_filings) && <p>{result.protected_filings} previously indexed filing sources were preserved for review.</p>}
      {result.stopped_reason && <p className="ingest-warning">{stoppedText[result.stopped_reason] ?? "The run stopped before the full scope was completed."}</p>}
      {typeof reserved === "string" && /^\d+(?:\.\d+)?$/.test(reserved) && Number.isFinite(Number(reserved)) && <p>Embedding allowance reserved: US${reserved}. This is the run’s reservation, not a billing receipt.</p>}
      {result.attempts.length > 0 && <details><summary>Per-filing results ({result.attempts.length})</summary><ol className="ingest-filings">
        {result.attempts.map((attempt, index) => <li key={`${attempt.accession}:${index}`}><strong>{attempt.accession}</strong> · {attempt.state} · {attempt.chunks.toLocaleString()} passages
          {attempt.error && <span> · {attempt.error.error_type}{attempt.error.transient ? " (may be temporary)" : ""}</span>}</li>)}
      </ol></details>}
    </>}
    {progress.statuses.length > 0 && <details><summary>Filing progress log ({progress.statuses.length})</summary><ol className="ingest-filings">
      {progress.statuses.map((status, index) => <li key={index}><strong>{status.label}</strong>{status.detail && <span> · {status.detail}</span>}</li>)}
    </ol></details>}
  </section>;
}

function IngestDialog({ ticker, children, onClose }: { ticker: string; children: React.ReactNode; onClose: () => void }) {
  const root = useRef<HTMLElement>(null);
  const company = useCompany(ticker);
  useDialogFocus(true, root, onClose);
  return <aside className="drawer ingest-drawer" role="dialog" aria-modal="true" aria-label="Ingest company" ref={root}>
    <div className="row head"><h2>Ingest {ticker}</h2><button type="button" onClick={onClose} aria-label="Close ingestion review">Close</button></div>
    <p className="ingest-company"><strong>{ticker}</strong>{company.data?.ticker === ticker && typeof company.data.name === "string" ? ` · ${company.data.name}` : " · Selected company"}</p>
    {children}
  </aside>;
}

/** Always mounted above the panes so no mobile pane or company switch hides
 * the action or owns the lifetime of an already-started run. */
export function IngestControl({ ticker }: { ticker: string }) {
  const runtime = useRuntime();
  const { ticker: target, open, close } = useIngestReview();
  const { progress, running, run, refreshCompany } = useIngest();
  const key = useSettingsStore((state) => state.apiKey);
  const settingsOpen = useAppStore((state) => state.settingsOpen);
  const [review, setReview] = useState<{ ticker: string; policy: IngestionPolicy } | null>(null);
  const [checking, setChecking] = useState(false);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const epoch = useRef(0);
  const toolbarButton = useRef<HTMLButtonElement>(null);
  const returningFromSettings = useRef(false);
  const currentPolicy = reviewedIngestionPolicy(runtime.data?.ingestion_policy);
  const hasKey = Boolean(key && looksLikeKey(key));
  const current = Boolean(review && review.ticker === target && target === ticker && currentPolicy &&
    ingestionPolicyIdentity(review.policy) === ingestionPolicyIdentity(currentPolicy));
  const allowed = runtime.data?.can_ingest === true && !runtime.isError;

  const refresh = async () => {
    const company = useIngestReview.getState().ticker;
    if (!company) return;
    const attempt = ++epoch.current;
    setReview(null); setReviewError(null); setChecking(true);
    try {
      const latest = await runtime.refetch();
      if (attempt !== epoch.current || useIngestReview.getState().ticker !== company) return;
      const policy = reviewedIngestionPolicy(latest.data?.ingestion_policy);
      if (latest.isError || !policy) setReviewError("The current scope and spending limit could not be verified. Refresh the review before starting.");
      else setReview({ ticker: company, policy });
    } catch {
      if (attempt === epoch.current) setReviewError("The current scope and spending limit could not be verified. Refresh the review before starting.");
    } finally { if (attempt === epoch.current) setChecking(false); }
  };
  useEffect(() => {
    setReview(null); setReviewError(null);
    if (target) void refresh();
    return () => { epoch.current += 1; };
    // Each explicit opening gets a fresh read; automatic runtime updates only
    // invalidate an old review and never grant a fresh paid action themselves.
  }, [target]);
  useEffect(() => {
    if (!settingsOpen && returningFromSettings.current) { returningFromSettings.current = false; toolbarButton.current?.focus(); }
  }, [settingsOpen]);

  const start = () => {
    if (!current || !allowed || !hasKey || running || checking || !review) return;
    const confirmed = review;
    setReview(null);
    void run(confirmed.ticker, confirmed.policy);
  };
  const settings = () => {
    close(); returningFromSettings.current = true;
    useAppStore.getState().setSettingsOpen(true);
  };
  const viewCoverage = () => {
    if (!progress) return;
    close();
    useAppStore.getState().setTicker(progress.ticker);
    useAppStore.getState().setEvidenceOpen(true);
    useChatStore.getState().setEtab("company");
    useChatStore.getState().setMobile("evid");
    void refreshCompany(progress.ticker);
  };
  const shownPolicy = review?.policy ?? currentPolicy;
  return <>
    <div className="company-ingest-toolbar" role="region" aria-label="Company ingestion">
      <span className="ingest-selected">Company <strong>{ticker}</strong></span>
      <button type="button" ref={toolbarButton} onClick={() => open(ticker)} aria-haspopup="dialog">Ingest company</button>
      {progress && <button type="button" className="ingest-run-link" onClick={() => open(progress.ticker)}>
        {progress.ticker} · {running ? "Ingesting" : progress.state === "partial" ? "Coverage gaps" : progress.state === "error" ? "Needs review" : "Run finished"} · View progress
      </button>}
    </div>
    {target && !settingsOpen && <IngestDialog ticker={target} onClose={close}>
      {progress && <RunDetails progress={progress} onViewCoverage={viewCoverage} />}
      {target !== ticker && <p className="ingest-warning">The selected company is now {ticker}. This review remains for {target}. <button type="button" onClick={() => open(ticker)}>Review {ticker} instead</button></p>}
      {shownPolicy ? <BudgetReview policy={shownPolicy} /> : <p>The current filing scope and cost limit are unavailable. Refresh the review before starting.</p>}
      {!allowed && <p className="ingest-warning" role="status">{runtime.isError ? "The server could not be reached. Ingestion is unavailable until its current policy can be checked." : runtime.data?.ingest_unavailable_reason || "Ingestion is currently unavailable on this deployment. The review remains accessible."}</p>}
      {reviewError && <p role="alert" className="ingest-warning">{reviewError}</p>}
      {!current && review && !checking && <p className="ingest-warning">The company or spending policy changed. Refresh and review it again.</p>}
      {!hasKey || ["api_key_required", "api_key_invalid"].includes(progress?.code ?? "") || progress?.result?.stopped_reason === "provider_access" ? <div className="ingest-key"><p>{hasKey ? "Your key was not accepted for this run. Check it in Settings." : "Add your own OpenAI API key in Settings before starting."}</p><button type="button" onClick={settings}>Open Settings for your key</button></div> : <p>Your OpenAI key is ready.</p>}
      {running && <p>A run for {progress?.ticker} is already in progress. Starting another run is disabled.</p>}
      <div className="ingest-actions">
        <button type="button" disabled={checking || running} onClick={() => void refresh()}>{checking ? "Checking current policy…" : "Refresh scope and budget review"}</button>
        <button type="button" className="ingest-start" disabled={!current || !allowed || !hasKey || running || checking} onClick={start}>Start ingestion</button>
      </div>
      <p className="hint">Start ingestion begins this paid run. Interrupted connections are never retried automatically.</p>
    </IngestDialog>}
  </>;
}
