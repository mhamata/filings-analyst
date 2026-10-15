// Link groups (A6): a group's new issuer re-targets every unpinned window that
// follows it, pinned windows keep theirs, the toast lists kept issuers, and
// the multi-issuer warning follows prototype inventory §4.5 exactly.
import { beforeEach, describe, expect, it } from "vitest";

import { DEFAULT_GROUPS } from "../src/terminal/catalog";
import {
  assignGroup, createDefaultPages, defaultPrefs, effectiveIssuer, issuerWarning, loadTicker, pageIssuers, tickerLoadMessage,
  type Groups, type TermWindow,
} from "../src/terminal/layout";
import { makeDirectory, parseCommand } from "../src/terminal/parser";
import { useTerminalStore } from "../src/terminal/store";

const groups: Groups = { ...DEFAULT_GROUPS };
const make = (uid: string, fn: TermWindow["fn"], link: TermWindow["link"], pin: string | null = null): TermWindow =>
  ({ uid, fn, x: 0, y: 0, w: 4, h: 3, st: {}, link, pin, max: false, z: 1 });

describe("loadTicker", () => {
  it("gives the source window's group the issuer and re-targets its unpinned windows", () => {
    const wins = [make("a", "DES", "red"), make("b", "FA", "red"), make("c", "G", "amber"), make("d", "ERN", "red", "NVDA")];
    const result = loadTicker(wins, groups, "MSFT", wins[0]);
    expect(result).toMatchObject({ kind: "group", link: "red", moved: 2, changed: true });
    expect(result.groups.red).toBe("MSFT");
    expect(wins.map((win) => effectiveIssuer(win, result.groups))).toEqual(["MSFT", "MSFT", "MSFT", "NVDA"]);
  });

  it("keeps pinned windows and reports the issuers other windows kept", () => {
    const wins = [make("a", "DES", "red"), make("b", "G", "amber"), make("c", "ERN", "red", "NVDA")];
    const result = loadTicker(wins, groups, "AMZN", wins[0]);
    expect(result.kept).toEqual(["MSFT", "NVDA"]);
    expect(tickerLoadMessage(result, "AMZN")).toBe("Red group → AMZN · 1 window updated · 2 kept their issuer (MSFT, NVDA).");
  });

  it("re-pins only the source window when it is pinned", () => {
    const wins = [make("a", "DES", "red", "NVDA"), make("b", "FA", "red")];
    const result = loadTicker(wins, groups, "MSFT", wins[0]);
    expect(result).toMatchObject({ kind: "pin", uid: "a", moved: 0 });
    expect(result.groups).toEqual(groups);
    expect(result.wins[0].pin).toBe("MSFT");
    expect(tickerLoadMessage(result, "MSFT", "DES")).toBe("DES is pinned · now pinned to MSFT. Linked windows unchanged.");
  });

  it("changes the group, not a pin, from a global window", () => {
    const wins = [make("q", "QM", "blue"), make("b", "FA", "blue")];
    const result = loadTicker(wins, groups, "AAPL", wins[0]);
    expect(result).toMatchObject({ kind: "group", link: "blue", moved: 1 });
  });

  it("does not count global windows as moved or kept", () => {
    const wins = [make("q", "CAL", "red"), make("e", "ECO", "amber")];
    expect(assignGroup(wins, groups, "red", "MSFT")).toMatchObject({ moved: 0, kept: [] });
  });
});

describe("multi-issuer warning", () => {
  it("collects the effective issuers of non-global windows, de-duplicated in window order", () => {
    const wins = [make("a", "G", "amber"), make("b", "N", "red"), make("c", "FA", "amber"), make("d", "CAL", "green"), make("e", "DES", "red", "NVDA")];
    expect(pageIssuers(wins, groups)).toEqual(["MSFT", "AAPL", "NVDA"]);
    expect(issuerWarning(wins, groups)).toEqual({ count: 3, issuers: ["MSFT", "AAPL", "NVDA"] });
  });

  it("shows on the default Market page, where N follows red and G follows amber", () => {
    const { pages } = createDefaultPages();
    expect(issuerWarning(pages.market.wins, groups)).toEqual({ count: 2, issuers: ["AAPL", "MSFT"] });
  });

  it("is absent with one issuer, or when only global windows differ", () => {
    const { pages } = createDefaultPages();
    expect(issuerWarning(pages.prep.wins, groups)).toBeNull();
    expect(issuerWarning([make("q", "QM", "amber"), make("c", "CAL", "blue"), make("d", "DES", "red")], groups)).toBeNull();
  });

  it("clears when the second issuer goes away", () => {
    const { pages } = createDefaultPages();
    const market = pages.market.wins.map((win) => (win.fn === "G" ? { ...win, link: "red" as const } : win));
    expect(issuerWarning(market, groups)).toBeNull();
  });
});

describe("link groups in the store", () => {
  const directory = makeDirectory([["AAPL", "Apple"], ["MSFT", "Microsoft"], ["NVDA", "NVIDIA"], ["AMZN", "Amazon"]], ["AAPL", "MSFT", "NVDA", "AMZN"]);
  const run = (input: string) => {
    const result = parseCommand(input, directory);
    if (!result.ok) throw new Error(result.message);
    return useTerminalStore.getState().runCommand(result.command, directory.ingested);
  };
  const current = () => useTerminalStore.getState().pages[useTerminalStore.getState().page];

  beforeEach(() => {
    localStorage.clear();
    useTerminalStore.setState({ ...defaultPrefs(), undo: [], history: [], toasts: [], helpOpen: false, flash: null });
  });

  it("re-targets the group's windows and toasts the kept issuers when a link changes the issuer", () => {
    useTerminalStore.getState().switchPage("market");
    const outcome = run("NVDA");
    expect(outcome).toEqual({ ok: true, text: "Red group → NVDA" });
    expect(useTerminalStore.getState().groups.red).toBe("NVDA");
    expect(useTerminalStore.getState().toasts.at(-1)?.text).toBe("Red group → NVDA · 1 window updated · 1 kept their issuer (MSFT).");
  });

  it("opens TICKER FN in the focused window's group with the requested options", () => {
    const outcome = run("MSFT FA Q ADJ");
    expect(outcome.text).toBe("Red group → MSFT · FA Financial statements · Q ADJ");
    const fa = current().wins.find((win) => win.fn === "FA");
    expect(fa).toMatchObject({ link: "red", pin: null, st: { per: "Q", basis: "ADJ" } });
    expect(current().focus).toBe(fa?.uid);
  });

  it("says so when a pinned focused window makes TICKER FN use the red group (hazard 7)", () => {
    const focus = current().focus!;
    useTerminalStore.getState().setLink(focus, "blue");
    useTerminalStore.getState().togglePin(focus);
    const outcome = run("NVDA DES");
    expect(outcome.text).toBe("EVT is pinned to AMZN, so the Red group is used · Red group → NVDA · DES Company snapshot");
    expect(useTerminalStore.getState().groups.red).toBe("NVDA");
    expect(current().wins.find((win) => win.uid === focus)?.pin).toBe("AMZN");
    expect(current().wins.find((win) => win.fn === "DES")).toMatchObject({ link: "red", pin: null });
  });

  it("re-pins a pinned focused window for a ticker alone", () => {
    const focus = current().focus!;
    useTerminalStore.getState().togglePin(focus);
    expect(run("MSFT").text).toBe("EVT is pinned · now pinned to MSFT. Linked windows unchanged.");
    expect(useTerminalStore.getState().groups.red).toBe("AAPL");
  });

  it("keeps link and pin changes out of the undo stack (D7)", () => {
    const focus = current().focus!;
    useTerminalStore.getState().setLink(focus, "green");
    useTerminalStore.getState().togglePin(focus);
    run("NVDA");
    expect(useTerminalStore.getState().undo).toEqual([]);
  });
});
