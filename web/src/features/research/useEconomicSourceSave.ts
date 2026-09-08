import { useEffect, useRef, useState } from "react";
import type { EconomicSnapshot } from "./economicSnapshot";
import { saveEconomicSourceAssets } from "./economicSourceAssets";
import type { InvestigationState } from "./investigationStore";
import { canonicalEconomicSourceJson } from "./economicSourceModels";
import { createEconomicSourceSaveIntent, type EconomicSourceSaveIntent, type EconomicSourceSaveIntentInput } from "./economicSourceSaveIntent";
import { saveEconomicSourceSaveIntent } from "./economicSourceSaveJournal";
import { reviewEconomicSourceSave, commitEconomicSourceSave, keepEconomicSourceSaveReadings, type EconomicSourceSaveResult } from "./economicSourceSaveRecovery";

export function economicSourceSaveContext(value: unknown): string {
  try { return canonicalEconomicSourceJson(value); }
  catch { return "invalid-source-context"; }
}

/** Freeze the whole destination and its saved history, including save state.
 * A new head, changed ancestry or resumed draft requires another explicit review. */
export function investigationDestinationSignature(state: InvestigationState, investigationId: string): string {
  const records = [...Object.values(state.drafts), ...Object.values(state.versions)]
    .filter((record) => record.investigationId === investigationId).sort((a, b) => a.id.localeCompare(b.id));
  return JSON.stringify({ records, persistence: records.map((record) => [record.id, state.persistence[record.id]]), issues: state.issues });
}

/** File copying precedes metadata changes. Failure keeps the exact attempted
 * snapshot retryable, while an explicit choice can retain useful readings alone. */
export function useEconomicSourceSave(context: string, revalidate: () => boolean, notice: (message: string) => void, formContext = context) {
  const [pending, setPending] = useState(false);
  const [failedContext, setFailedContext] = useState<string | null>(null);
  const active = useRef(false), mounted = useRef(true), latestContext = useRef(context);
  const failed = useRef<{ context: string; economic: EconomicSnapshot } | null>(null);
  const attempted = useRef<{ context: string; intent: Promise<EconomicSourceSaveIntent>; journaled: boolean } | null>(null);
  latestContext.current = context;
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);

  function runIntent(input: EconomicSourceSaveIntentInput, keepWithoutOriginals: boolean, commit: (result: EconomicSourceSaveResult) => void) {
    if (active.current) return;
    // Keep the very first complete proposal, including all semantic IDs and
    // entered text, across retries of this unchanged form.
    if (attempted.current?.context !== formContext) attempted.current = { context: formContext, intent: createEconomicSourceSaveIntent(input), journaled: false };
    const attempt = attempted.current, expectedContext = context;
    const isCurrent = () => mounted.current && latestContext.current === expectedContext && revalidate();
    active.current = true; setPending(true); notice("Retaining the exact save attempt before checking or copying original files…");
    void (async () => {
      try {
        const intent = await attempt.intent;
        if (!isCurrent()) { if (mounted.current) notice("The source or destination changed before the attempt was retained. Review the current selection."); return; }
        let result: EconomicSourceSaveResult;
        if (keepWithoutOriginals && !attempt.journaled) result = await keepEconomicSourceSaveReadings(intent, undefined, isCurrent);
        else {
          await saveEconomicSourceSaveIntent(intent); attempt.journaled = true;
          if (!isCurrent()) { if (mounted.current) notice("The source or destination changed. The exact attempt is retained in Interrupted source saves; no research was attached."); return; }
          const review = await reviewEconomicSourceSave(intent.id);
          if (!isCurrent() || review.destinationChanged) { if (mounted.current) notice("The source or destination changed while originals were saving. Review the retained attempt in Interrupted source saves before continuing. No research was attached."); return; }
          result = await commitEconomicSourceSave(review, { mode: keepWithoutOriginals ? "readings_only" : "with_originals", allowArchive: !keepWithoutOriginals, isCurrent });
        }
        if (!mounted.current) return;
        if (result.status === "saved" || result.draft) { setFailedContext(null); commit(result); }
        else { setFailedContext(formContext); notice(result.message + " Your research has not been attached unless the exact saved draft is explicitly reported. The same attempt remains available for review."); }
      } catch (error) {
        if (!mounted.current) return;
        setFailedContext(formContext);
        notice(`${error instanceof Error ? error.message : "This source save could not be confirmed."} ${attempt.journaled ? "The exact attempt is retained in Interrupted source saves." : "No durable recovery attempt was confirmed."} Your research has not been attached. Retry saving originals or explicitly keep readings without originals.`);
      } finally { active.current = false; if (mounted.current) setPending(false); }
    })();
  }

  function run(economic: EconomicSnapshot | null, keepWithoutOriginals: boolean,
    commit: (snapshot: EconomicSnapshot | null, sourceStatus: string) => void) {
    if (active.current) return;
    const frozen = failed.current?.context === context ? failed.current.economic : economic;
    const sources = frozen?.release.original_sources;
    if (!sources?.captures.length || keepWithoutOriginals) {
      failed.current = null; setFailedContext(null);
      commit(frozen, sources ? "Original source files are incomplete in this browser." : "This record has no retained original files; its readings and excerpts remain available.");
      return;
    }
    active.current = true; setPending(true); notice("Saving the exact original files before attaching the research…");
    const expectedContext = context;
    void (async () => {
      try {
        await saveEconomicSourceAssets(sources.captures);
        if (!mounted.current) return;
        if (latestContext.current !== expectedContext || !revalidate()) {
          failed.current = null; setFailedContext(null);
          notice("The source or destination changed while originals were saving. Review the current selection and use the action again. Verified files remain available; no research was attached.");
          return;
        }
        failed.current = null; setFailedContext(null);
        commit(frozen, sources.status === "retained" ? "Original files saved and verified in this browser."
          : "Available original files saved in this browser; the required source set is incomplete.");
      } catch (error) {
        if (!mounted.current) return;
        failed.current = frozen ? { context: expectedContext, economic: frozen } : null;
        setFailedContext(expectedContext);
        notice(`Original files could not be saved. ${error instanceof Error ? error.message : "Browser storage or the exact archive is unavailable."} Your research has not been attached. Retry saving originals or explicitly keep readings without originals.`);
      } finally {
        active.current = false;
        if (mounted.current) setPending(false);
      }
    })();
  }
  return { pending, failed: failedContext === context || failedContext === formContext, run, runIntent };
}
