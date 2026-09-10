import { afterEach, expect, it, vi } from "vitest";
import { createAlertStore } from "../src/features/alerts/store";
import type { AlertObservation } from "../src/features/alerts/models";

const initialTime = "2026-09-07T14:00:00Z";
const laterTime = "2026-09-07T15:00:00Z";
const observation = (keys: string[]): AlertObservation => ({ synthetic: false, note: "Observed sources", matches: keys.map((key) => ({
  key, title: key, detail: "Filed source", sourceUrl: null, target: null,
})) });

function memoryStorage(): Storage {
  const values = new Map<string, string>();
  return { get length() { return values.size; }, key: (index) => [...values.keys()][index] ?? null,
    getItem: (key) => values.get(key) ?? null, setItem: (key, value) => { values.set(key, value); },
    removeItem: (key) => { values.delete(key); }, clear: () => values.clear() };
}

function unreliableView(saved: Storage) {
  let writable = true;
  const storage: Storage = { get length() { return saved.length; }, key: (index) => saved.key(index),
    getItem: (key) => saved.getItem(key), setItem: (key, value) => { if (!writable) throw new Error("Storage quota"); saved.setItem(key, value); },
    removeItem: (key) => saved.removeItem(key), clear: () => saved.clear() };
  return { storage, setWritable: (value: boolean) => { writable = value; } };
}

function setup(baseline = true) {
  const saved = memoryStorage();
  const view = unreliableView(saved);
  const first = createAlertStore(() => view.storage);
  first.getState().add(["AAPL"], "filing", "", false);
  const rule = first.getState().rules[0];
  if (baseline) first.getState().apply(rule, observation([]), initialTime);
  return { saved, view, first, second: createAlertStore(() => saved), rule };
}

function queuedLocks() {
  const pending: { callback: () => unknown; resolve: (value?: unknown) => void; reject: (reason: Error) => void }[] = [];
  const request = vi.fn((_name: string, callback: () => unknown) => new Promise((resolve, reject) => pending.push({ callback, resolve, reject })));
  vi.stubGlobal("navigator", { locks: { request } });
  return { request, size: () => pending.length,
    next: async () => { const job = pending.shift()!; job.resolve(await job.callback()); await Promise.resolve(); await Promise.resolve(); },
    reject: async () => { pending.shift()!.reject(new Error("Lock unavailable")); await Promise.resolve(); await Promise.resolve(); },
  };
}

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

it("does not restore an older generation when a failed pause is retried", () => {
  const { saved, view, first, second, rule } = setup();
  view.setWritable(false); first.getState().toggle(rule.id);
  second.getState().remove(rule.id); second.getState().add(["AAPL"], "filing", "", false);
  const replacement = second.getState().rules[0];
  view.setWritable(true); first.getState().retry();
  expect(createAlertStore(() => saved).getState().rules[0]).toEqual(replacement);
});

it("does not delete a replacement rule when an older removal is retried", () => {
  const { saved, view, first, second, rule } = setup();
  view.setWritable(false); first.getState().remove(rule.id);
  second.getState().remove(rule.id); second.getState().add(["AAPL"], "filing", "", false);
  const replacement = second.getState().rules[0];
  view.setWritable(true); first.getState().retry();
  expect(createAlertStore(() => saved).getState().rules[0].generation).toBe(replacement.generation);
});

it("does not resurrect a deletion when a failed observation is retried", () => {
  const { saved, view, first, second, rule } = setup();
  view.setWritable(false); first.getState().apply(rule, observation(["old-result"]), initialTime);
  second.getState().remove(rule.id);
  view.setWritable(true); first.getState().retry();
  expect(createAlertStore(() => saved).getState().rules).toHaveLength(0);
});

it("does not recreate an old unsaved addition over another tab's deletion", () => {
  const saved = memoryStorage(), view = unreliableView(saved);
  const first = createAlertStore(() => view.storage), second = createAlertStore(() => saved);
  view.setWritable(false); first.getState().add(["AAPL"], "filing", "", false);
  second.getState().add(["AAPL"], "filing", "", false);
  second.getState().remove(second.getState().rules[0].id);
  view.setWritable(true); first.getState().retry();
  expect(createAlertStore(() => saved).getState().rules).toHaveLength(0);
});

it("merges retried source identities without resetting another tab's read flags", () => {
  const { saved, view, first, second, rule } = setup();
  view.setWritable(false); first.getState().apply(rule, observation(["one"]), initialTime);
  second.getState().apply(rule, observation(["two"]), laterTime); second.getState().markRead(rule.id, "two");
  view.setWritable(true); first.getState().retry();
  expect(createAlertStore(() => saved).getState().rules[0].notices.map(({ key, read }) => [key, read])).toEqual([["two", true], ["one", false]]);
});

it("does not advance a paused rule with an earlier pending observation", () => {
  const { saved, view, first, second, rule } = setup();
  view.setWritable(false); first.getState().apply(rule, observation(["late-result"]), laterTime);
  second.getState().toggle(rule.id);
  view.setWritable(true); first.getState().retry();
  const current = createAlertStore(() => saved).getState().rules[0];
  expect([current.enabled, current.seen, current.checkedAt]).toEqual([false, [], initialTime]);
});

it("preserves new notices when a pending pause is saved", () => {
  const { saved, view, first, second, rule } = setup();
  view.setWritable(false); first.getState().toggle(rule.id);
  second.getState().apply(rule, observation(["new-source"]), laterTime);
  view.setWritable(true); first.getState().retry();
  const current = createAlertStore(() => saved).getState().rules[0];
  expect([current.enabled, current.notices.map((notice) => notice.key)]).toEqual([false, ["new-source"]]);
});

it("does not overwrite a later pause with an old unsaved resume action", () => {
  const { saved, view, first, second, rule } = setup();
  first.getState().toggle(rule.id);
  view.setWritable(false); first.getState().toggle(rule.id);
  second.getState().toggle(rule.id); second.getState().toggle(rule.id);
  view.setWritable(true); first.getState().retry();
  expect(createAlertStore(() => saved).getState().rules[0].enabled).toBe(false);
});

it("marks only the notices visible when mark-all-read was requested", () => {
  const { saved, view, first, second, rule } = setup();
  first.getState().apply(rule, observation(["one"]), initialTime);
  view.setWritable(false); first.getState().markRead(rule.id);
  second.getState().apply(rule, observation(["two"]), laterTime);
  view.setWritable(true); first.getState().retry();
  expect(createAlertStore(() => saved).getState().rules[0].notices.map(({ key, read }) => [key, read])).toEqual([["two", false], ["one", true]]);
});

it("does not overwrite a later successful check with an older unsaved failure", () => {
  const { saved, view, first, second, rule } = setup();
  view.setWritable(false); first.getState().fail(rule, "Old failure");
  second.getState().apply(rule, observation(["new-source"]), laterTime);
  view.setWritable(true); first.getState().retry();
  const current = createAlertStore(() => saved).getState().rules[0];
  expect([current.checkedAt, current.error]).toEqual([laterTime, null]);
});

it("preserves baseline semantics when another tab checks before an unsaved first observation is retried", () => {
  const { saved, view, first, second, rule } = setup(false);
  view.setWritable(false); first.getState().apply(rule, observation(["old-window"]), initialTime);
  second.getState().apply(rule, observation(["other-window"]), laterTime);
  view.setWritable(true); first.getState().retry();
  const current = createAlertStore(() => saved).getState().rules[0];
  expect([current.seen, current.notices, current.checkedAt]).toEqual([["other-window", "old-window"], [], laterTime]);
});

it("keeps malformed saved data intact and retains the intended action for repair and retry", () => {
  const { saved, view, first, rule } = setup();
  const key = saved.key(0)!, original = saved.getItem(key)!;
  view.setWritable(false); first.getState().toggle(rule.id);
  saved.setItem(key, "{broken"); view.setWritable(true); first.getState().retry();
  expect(saved.getItem(key)).toBe("{broken");
  saved.setItem(key, original); first.getState().retry();
  expect(createAlertStore(() => saved).getState().rules[0].enabled).toBe(false);
});

it("preserves unsaved actions while all browser storage reads are unavailable", () => {
  const { saved, view, first, rule } = setup();
  view.setWritable(false); first.getState().toggle(rule.id);
  const failedRead = vi.spyOn(view.storage, "key").mockImplementation(() => { throw new Error("Storage unavailable"); });
  first.getState().hydrate();
  expect(first.getState().rules[0].enabled).toBe(false);
  failedRead.mockRestore(); view.setWritable(true); first.getState().retry();
  expect(createAlertStore(() => saved).getState().rules[0].enabled).toBe(false);
});

it("keeps writes optimistic while serializing persistence under one shared lock", async () => {
  const { saved, first, second, rule } = setup();
  const locks = queuedLocks(), write = vi.spyOn(saved, "setItem");
  first.getState().toggle(rule.id); second.getState().apply(rule, observation(["late-result"]), laterTime);
  expect([first.getState().rules[0].enabled, write.mock.calls.length, locks.size()]).toEqual([false, 0, 2]);
  await locks.next(); await locks.next();
  expect(createAlertStore(() => saved).getState().rules[0].seen).toEqual([]);
  expect(new Set(locks.request.mock.calls.map(([name]) => name)).size).toBe(1);
});

it("merges a queued read action before saving another tab's new observation", async () => {
  const { saved, first, second, rule } = setup();
  first.getState().apply(rule, observation(["one"]), initialTime);
  const locks = queuedLocks();
  first.getState().markRead(rule.id, "one"); second.getState().apply(rule, observation(["one", "two"]), laterTime);
  await locks.next(); await locks.next();
  expect(createAlertStore(() => saved).getState().rules[0].notices.map(({ key, read }) => [key, read])).toEqual([["two", false], ["one", true]]);
});

it("keeps a queued deletion when another tab saves an in-flight source result", async () => {
  const { saved, first, second, rule } = setup();
  const locks = queuedLocks();
  first.getState().remove(rule.id); second.getState().apply(rule, observation(["late-result"]), laterTime);
  await locks.next(); await locks.next();
  expect(createAlertStore(() => saved).getState().rules).toHaveLength(0);
});

it("can remove and recreate its own rule before an asynchronous save is granted", async () => {
  const { saved, first, rule } = setup();
  const locks = queuedLocks();
  first.getState().remove(rule.id); first.getState().add(["AAPL"], "filing", "", false);
  const replacement = first.getState().rules[0];
  await locks.next();
  expect(createAlertStore(() => saved).getState().rules[0]).toEqual(replacement);
});

it("retains an unsaved action when the browser rejects its lock request", async () => {
  const { saved, first, rule } = setup();
  const locks = queuedLocks();
  first.getState().toggle(rule.id); await locks.reject();
  expect(Boolean(first.getState().storageError)).toBe(true);
  first.getState().retry(); await locks.next();
  expect(createAlertStore(() => saved).getState().rules[0].enabled).toBe(false);
});

it("rechecks capacity when two tabs queue an addition into the final available slot", async () => {
  const { saved, first, second } = setup();
  first.getState().add(["NVDA", "TSLA", "HOOD", "META", "AMZN", "GOOG", "MU", "HPE", "LULU", "JPM"], "filing", "", false);
  const locks = queuedLocks();
  first.getState().add(["MSFT"], "filing", "", false); second.getState().add(["V"], "filing", "", false);
  await locks.next(); await locks.next();
  expect([createAlertStore(() => saved).getState().rules.length, second.getState().rules.length, Boolean(second.getState().storageError)]).toEqual([12, 12, true]);
});
