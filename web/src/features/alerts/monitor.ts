import { useEffect } from "react";
import { observeAlert } from "./sources";
import { useAlertStore, type createAlertStore } from "./store";
import type { AlertObservation, AlertRule } from "./models";

type AlertStore = ReturnType<typeof createAlertStore>;
type Observer = (rule: AlertRule, signal?: AbortSignal) => Promise<AlertObservation>;

/** Bound concurrent reads and preserve the baseline whenever a read fails or its owner goes away. */
export function createAlertRunner(store: AlertStore, observe: Observer = observeAlert) {
  const running = new Set<string>();
  return async (synthetic: boolean, isCurrent: () => boolean = () => true): Promise<void> => {
    store.getState().hydrate();
    const rules = store.getState().rules.filter((rule) => rule.enabled && rule.synthetic === synthetic);
    for (let offset = 0; offset < rules.length && isCurrent(); offset += 3) {
      await Promise.all(rules.slice(offset, offset + 3).map(async (rule) => {
        if (running.has(rule.id) || !isCurrent()) return;
        running.add(rule.id); store.getState().setChecking(rule.id, true);
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 25_000);
        try {
          const observation = await observe(rule, controller.signal);
          if (isCurrent()) store.getState().apply(rule, observation, new Date().toISOString());
        } catch (error) {
          if (isCurrent()) store.getState().fail(rule, controller.signal.aborted ? "The source check timed out. The saved baseline has been preserved." : error instanceof Error ? error.message : "The source could not be checked. The saved baseline has been preserved.");
        } finally {
          clearTimeout(timer); running.delete(rule.id); store.getState().setChecking(rule.id, false);
        }
      }));
    }
  };
}
const run = createAlertRunner(useAlertStore);
let modeEpoch = 0;

export async function checkAlerts(synthetic: boolean): Promise<void> {
  const epoch = modeEpoch;
  const check = () => run(synthetic, () => epoch === modeEpoch);
  // Supporting browsers serialize checks across app tabs. Saved identities also
  // deduplicate the in-app notices when a browser does not expose this API.
  if (typeof navigator !== "undefined" && navigator.locks) {
    await navigator.locks.request("filings-analyst-alert-checks", { ifAvailable: true }, async (lock) => { if (lock) await check(); });
  } else await check();
}

export function useAlertMonitoring(synthetic: boolean | undefined): void {
  const signature = useAlertStore((state) => state.rules.filter((rule) => rule.enabled && rule.synthetic === synthetic).map((rule) => `${rule.id}:${rule.generation}`).join("|"));
  useEffect(() => {
    modeEpoch += 1;
    if (synthetic === undefined || !signature) return;
    let mounted = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      await checkAlerts(synthetic);
      if (mounted) timer = setTimeout(() => void tick(), 120_000);
    };
    void tick();
    return () => { mounted = false; modeEpoch += 1; clearTimeout(timer); };
  }, [synthetic, signature]);
}
