import { useEffect, useRef, useState } from "react";
import type { EconomicSnapshot } from "./economicSnapshot";
import { saveEconomicSourceAssets } from "./economicSourceAssets";
import type { InvestigationState } from "./investigationStore";
import { canonicalEconomicSourceJson } from "./economicSourceModels";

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
export function useEconomicSourceSave(context: string, revalidate: () => boolean, notice: (message: string) => void) {
  const [pending, setPending] = useState(false);
  const [failedContext, setFailedContext] = useState<string | null>(null);
  const active = useRef(false), mounted = useRef(true), latestContext = useRef(context);
  const failed = useRef<{ context: string; economic: EconomicSnapshot } | null>(null);
  latestContext.current = context;
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);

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
  return { pending, failed: failedContext === context, run };
}
