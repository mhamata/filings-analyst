import { useEffect, useRef, useState } from "react";
import { SourceLink } from "../documents/SourceLink";
import { releaseTime, type EconomicRelease } from "../economic-releases/models";
import { canonicalEconomicSourceJson, normalizeEconomicSourceCapture, verifyEconomicSourceAsset,
  type EconomicSourceAsset, type EconomicSourceCapture } from "./economicSourceModels";
import { readEconomicSourceAsset, saveEconomicSourceAssets } from "./economicSourceAssets";

export type EconomicOriginalAccess = { kind: "file"; assets: readonly EconomicSourceAsset[]; origin?: "saved_recovery" }
  | { kind: "preview_without_files" };

type SourceRequirement = NonNullable<EconomicRelease["original_sources"]>["required"][number];
type SourceState = { status: "unchecked" | "reading" | "missing" | "retrieving" }
  | { status: "ready"; asset: EconomicSourceAsset }
  | { status: "error"; message: string };

const mediaLabels = { pdf: "Original PDF", html: "Original HTML page", feed: "Original feed response" };
const comparisonLabels: Record<string, string> = {
  prior_period: "Prior period", prior_estimate: "Earlier estimate", prior_period_unrevised: "Unrevised prior period", prior_year: "Prior year",
};

function dependencyLabel(binding: string, release: EconomicRelease): string {
  const [, readingId, comparison] = binding.split(".");
  const reading = release.readings.find((entry) => entry.id === readingId);
  return `${reading?.label || readingId}${comparison ? ` · ${comparisonLabels[comparison] || comparison}` : " · Reading"}`;
}

function sourceFailure(error: unknown): string {
  const code = error && typeof error === "object" && "code" in error ? error.code : null;
  if (code === "integrity") return "This file's integrity could not be confirmed. Your saved readings remain available.";
  if (code === "storage") return "Browser source storage is unavailable. Your saved readings remain available.";
  if (code === "network") return "The exact archived file could not be retrieved. No current publisher page was substituted.";
  if (code === "unconfirmed") return "The file copy could not be confirmed in this browser. Retry this exact file.";
  return "This retained source could not be opened. Your saved readings remain available; retry this exact file.";
}

function exactAsset(asset: EconomicSourceAsset, capture: EconomicSourceCapture): EconomicSourceAsset {
  // The asset service verifies complete manifests and bytes. Keep a final
  // identity boundary here so an old or misrouted response cannot label a view.
  if (asset.capture.capture_id !== capture.capture_id) throw { code: "integrity" };
  return asset;
}

async function recoveryFileAsset(capture: EconomicSourceCapture, assets: readonly EconomicSourceAsset[]): Promise<EconomicSourceAsset | null> {
  const requested = normalizeEconomicSourceCapture(capture);
  if (!requested) throw new Error("Invalid source reference");
  const matches = assets.filter((asset) => asset.capture.capture_id === requested.capture_id);
  if (!matches.length) return null;
  if (matches.length !== 1) throw new Error("Ambiguous source identity");
  // The shared verifier synchronously validates and copies all input fields
  // before its first await. Use its independently verified copy instead of a
  // second clone (which can change typed-array realms in embedded runtimes).
  const supplied = await verifyEconomicSourceAsset(matches[0]);
  if (canonicalEconomicSourceJson(supplied.capture) !== canonicalEconomicSourceJson(requested)) throw new Error("Mismatched source identity");
  return supplied;
}

function downloadOriginal(asset: EconomicSourceAsset) {
  const extension = { pdf: "pdf", html: "html", feed: "xml" }[asset.capture.media_type];
  const body = new Uint8Array(asset.body);
  const url = URL.createObjectURL(new Blob([body.buffer], { type: "application/octet-stream" }));
  const link = document.createElement("a");
  try {
    link.href = url;
    link.download = `economic-source-${asset.capture.capture_id}.${extension}`;
    document.body.appendChild(link);
    link.click();
  } finally {
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

function RetainedCapture({ capture, originalSourceAccess }: { capture: EconomicSourceCapture; originalSourceAccess?: EconomicOriginalAccess }) {
  const fileAssets = originalSourceAccess?.kind === "file" ? originalSourceAccess.assets : undefined;
  const [result, setResult] = useState<{ assets: typeof fileAssets; state: SourceState }>({ assets: fileAssets, state: { status: "unchecked" } });
  // A newly selected recovery file cannot inherit a verified view from the
  // previous file, even when both refer to the same complete capture.
  const state: SourceState = result.assets === fileAssets ? result.state : { status: "unchecked" };
  const setState = (next: SourceState) => setResult({ assets: fileAssets, state: next });
  const sequence = useRef(0);
  // A different complete capture gets a new component key. Pending work from
  // an unmounted source must not populate another selection or start a reread.
  useEffect(() => {
    setResult({ assets: fileAssets, state: { status: "unchecked" } });
    return () => { sequence.current += 1; };
  }, [fileAssets]);
  const busy = state.status === "reading" || state.status === "retrieving";
  const fromFile = originalSourceAccess?.kind === "file";
  const fromSavedRecovery = fromFile && originalSourceAccess.origin === "saved_recovery";
  const withoutFiles = originalSourceAccess?.kind === "preview_without_files";

  async function readLocal() {
    if (withoutFiles) return;
    const operation = ++sequence.current;
    setState({ status: "reading" });
    try {
      const asset = fromFile ? await recoveryFileAsset(capture, originalSourceAccess.assets) : await readEconomicSourceAsset(capture);
      if (operation !== sequence.current) return;
      setState(asset ? { status: "ready", asset: exactAsset(asset, capture) } : { status: "missing" });
    } catch (error) {
      if (operation === sequence.current) setState({ status: "error", message: fromFile
        ? fromSavedRecovery ? "This saved recovery review's original-source integrity could not be confirmed. No archive copy was substituted."
          : "This recovery file's original-source integrity could not be confirmed. No browser or archive copy was substituted."
        : sourceFailure(error) });
    }
  }

  async function retrieveExact() {
    if (originalSourceAccess) return;
    const operation = ++sequence.current;
    setState({ status: "retrieving" });
    try {
      // This is the only API-capable action. The service resolves immutable
      // archive identities and cannot fetch a publisher's current URL.
      await saveEconomicSourceAssets([capture]);
      if (operation !== sequence.current) return;
      const asset = await readEconomicSourceAsset(capture);
      if (operation !== sequence.current) return;
      if (!asset) throw { code: "unconfirmed" };
      setState({ status: "ready", asset: exactAsset(asset, capture) });
    } catch (error) {
      if (operation === sequence.current) setState({ status: "error", message: sourceFailure(error) });
    }
  }

  return <div>
    <p>{mediaLabels[capture.media_type]} · {(capture.byte_length / 1000).toLocaleString("en-US", { maximumFractionDigits: 1 })} KB</p>
    <p>Source retrieved <time dateTime={capture.retrieved_at}>{releaseTime(capture.retrieved_at)}</time>. This is the retrieval clock, not a publication date.</p>
    {capture.media_type === "feed" && <p className="source-note">Only the complete feed response was captured. Its linked full release is a separate publication and is not included in this file.</p>}
    <p role="status" aria-live="polite">
      {state.status === "unchecked" && (withoutFiles ? "Research-only preview: this recovery file includes no original source files. Browser and archive originals are not accessed in this preview."
        : fromSavedRecovery ? "Saved recovery original not opened. Reading verifies only the retained original loaded for this review."
        : fromFile ? "Recovery file original not opened. Reading verifies only the original included in this recovery file."
          : "Browser file not checked. A saved archive reference does not establish that its original is available here.")}
      {state.status === "reading" && (fromSavedRecovery ? "Verifying the retained original loaded for this saved recovery review…"
        : fromFile ? "Verifying the original included in this recovery file…" : "Checking the exact file in this browser…")}
      {state.status === "retrieving" && "Retrieving and verifying this exact archived file…"}
      {state.status === "missing" && (fromSavedRecovery ? "Saved recovery review incomplete: this required original was not loaded. No archive copy was substituted."
        : fromFile ? "Recovery file incomplete: this required original is not included. No browser or archive copy was substituted."
        : "This original is not saved in this browser. Its exact archived copy may still be available.")}
      {state.status === "ready" && (fromSavedRecovery ? "Original verified for this saved recovery review. It was loaded from retained browser recovery data for review. No new publisher check was made."
        : fromFile ? "Original verified in this recovery file for this view. This preview does not check or save browser copies. No fresh publisher check was made."
        : "Original verified in this browser for this view. No fresh publisher check was made.")}
      {state.status === "error" && state.message}
    </p>
    <div className="investigation-actions">
      {!withoutFiles && <button type="button" disabled={busy} onClick={() => void readLocal()}>Read retained original</button>}
      {!originalSourceAccess && (state.status === "missing" || state.status === "error") && <button type="button" onClick={() => void retrieveExact()}>Retrieve exact archived file</button>}
      {state.status === "ready" && <button type="button" onClick={() => {
        try { downloadOriginal(state.asset); }
        catch { setState({ status: "error", message: "The original file could not be downloaded. Read the retained original again to retry." }); }
      }}>Download retained original</button>}
    </div>
    {!originalSourceAccess && (state.status === "missing" || state.status === "error") && <p className="source-note">Retrieval requests only this saved archive identity. A missing file is never replaced with the publisher's current page.</p>}
    {state.status === "ready" && <details open className="investigation-snapshot"><summary>Retained text view</summary>
      <p className="source-note">Literal extracted text is shown below. It does not reproduce the original visual layout, charts or images. Download the separate original file to inspect those.</p>
      {state.asset.view.pages.map((page, index) => <div key={index}>
        <p><strong>{state.asset.view.kind === "pdf_pages" ? `Source page ${index + 1}` : "Extracted source text"}</strong></p>
        <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxWidth: "100%" }}>{page}</pre>
      </div>)}
    </details>}
    <details className="investigation-snapshot"><summary>Exact file identity and source metadata</summary>
      <p>Matching file identities confirms retained bytes, not publisher authenticity or current freshness.</p>
      <pre>{JSON.stringify(capture, null, 2)}</pre>
    </details>
  </div>;
}

function requirementCapture(requirement: SourceRequirement, captures: EconomicSourceCapture[]) {
  return captures.find((capture) => capture.role === requirement.role && capture.source_url === requirement.source_url
    && capture.bindings.length === requirement.bindings.length && capture.bindings.every((binding, index) => binding === requirement.bindings[index]));
}

/** Mounting saved research renders references only. File reads stay explicit,
 * and a local miss cannot silently initiate an archive or publisher request. */
export function EconomicOriginalSources({ release, originalSourceAccess }: { release: EconomicRelease; originalSourceAccess?: EconomicOriginalAccess }) {
  const originals = release.original_sources;
  return <section className="economic-original-sources" aria-label="Retained original economic sources" style={{ minWidth: 0, overflowWrap: "anywhere" }}>
    <h5>Original source files</h5>
    {originalSourceAccess?.kind === "preview_without_files" && <p>This is a research-only recovery preview. Original files are not included or retrieved.</p>}
    {!originals ? <>
      <p>Original files were not recorded with this older snapshot. Saved readings and excerpts remain available; a current publisher link cannot restore the original.</p>
      <SourceLink url={release.source_url} label="Publisher's current source ↗" />
    </> : <>
      <p>At source capture: {originals.captures.length} of {originals.required.length} required original files had archive references. {originalSourceAccess?.kind === "file" && originalSourceAccess.origin === "saved_recovery"
        ? "Saved references alone do not establish current retained-file availability."
        : originalSourceAccess ? "Archive references alone do not establish which originals this recovery file includes." : "Browser file availability is checked separately below."}</p>
      {originals.reason && <p className="source-note">{originals.reason}</p>}
      {originals.required.map((requirement, index) => {
        const capture = requirementCapture(requirement, originals.captures);
        const role = requirement.role === "primary" ? "Primary source" : "Comparison source";
        return <article className="investigation-attachment" key={`${release.id}:${requirement.role}:${requirement.source_url}:${index}`} aria-label={`${role} ${index + 1}`}>
          <h6>{role} {index + 1}</h6>
          <p>{requirement.role === "comparison" ? "A separately sourced comparison requires its own original file." : "This file supports the reading and any comparisons printed in the same source."}</p>
          <details><summary>Readings supported by this source</summary>
            <ul>{requirement.bindings.map((binding) => <li key={binding}>{dependencyLabel(binding, release)}</li>)}</ul>
          </details>
          {capture ? <RetainedCapture key={`${originalSourceAccess?.kind ?? "stored"}:${originalSourceAccess?.kind === "file" ? originalSourceAccess.origin ?? "uploaded" : ""}:${JSON.stringify(capture)}`} capture={capture} originalSourceAccess={originalSourceAccess} />
            : <p>No capture reference was saved for this source. Its original file cannot be retrieved from this record.</p>}
          <p><SourceLink url={requirement.source_url} label="Publisher's current source ↗" /></p>
          <p className="source-note">This publisher link may now show changed content. It is separate from the retained original.</p>
        </article>;
      })}
    </>}
  </section>;
}
