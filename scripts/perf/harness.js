// Phase 11 in-page profiling harness (docs/desktop/PHASE-11-PROFILE.md).
//
// Loaded by scripts/perf/collector.py's /api/__perf/page before the app's own
// bundle, so it runs unchanged in WKWebView (no WebDriver), Chromium and WebKit.
// It drives one scripted scenario on the terminal and POSTs the measurements to
// /api/__perf/results (same origin, through the desktop proxy):
//
// * interaction latency: performance.now() before dispatching the input, to the
//   second requestAnimationFrame after it (the frame that shows the updated DOM);
// * settle time: input to the last DOM mutation before 400 ms of quiet (includes
//   network, reported but not used by the decision rule);
// * frame time: requestAnimationFrame deltas while scrolling a window's largest
//   scroll region (40 px per frame) and while resizing the workspace;
// * long tasks (PerformanceObserver "longtask", where supported) and DOM size.
(() => {
  "use strict";
  const params = new URLSearchParams(location.search);
  const cfg = {
    engine: params.get("engine") || "unknown",
    round: Number(params.get("round") || 0),
    attempt: Number(params.get("attempt") || 1),
    quick: params.get("quick") === "1",
  };
  history.replaceState(null, "", "/terminal");

  const now = () => performance.now();
  // An occluded WKWebView window stops rendering frames; never hang on that. A
  // frame that comes over 1 s late is logged with its phase and how late it was:
  // a main-thread stall ends within a frame or two of the timer, while occlusion
  // keeps frames away for seconds (that run is invalid, see main()).
  const rafLate = [];
  const raf = () => new Promise((resolve) => {
    const asked = performance.now();
    let done = false;
    requestAnimationFrame((t) => {
      if (!done) { done = true; resolve(t); return; }
      const late = rafLate.find((entry) => entry.asked === asked);
      if (late) late.frameAfter = round2(performance.now() - asked);
    });
    setTimeout(() => {
      if (done) return;
      done = true;
      rafLate.push({ phase, asked, timerAfter: round2(performance.now() - asked), frameAfter: null });
      resolve(performance.now());
    }, 1000);
  });
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const round2 = (x) => Math.round(x * 100) / 100;

  const out = {
    engine: cfg.engine, round: cfg.round, attempt: cfg.attempt, ua: navigator.userAgent,
    dpr: window.devicePixelRatio, started: new Date().toISOString(),
    viewport: [innerWidth, innerHeight], visibility: [], interactions: [], frames: [],
    longtasks: [], dom: [], notes: [], errors: [], longtaskSupported: false,
  };
  let phase = "load";
  document.addEventListener("visibilitychange", () => out.visibility.push([document.visibilityState, phase]));
  window.addEventListener("error", (event) => out.errors.push(String(event.message).slice(0, 200)));
  try {
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) out.longtasks.push({ phase, start: round2(entry.startTime), dur: round2(entry.duration) });
    }).observe({ type: "longtask", buffered: true });
    out.longtaskSupported = true;
  } catch { /* WebKit has no longtask entries */ }

  // Count in-flight fetches so "settled" waits for the data, not just a quiet DOM.
  let inflight = 0;
  const realFetch = window.fetch.bind(window);
  window.fetch = (...args) => {
    inflight += 1;
    return realFetch(...args).finally(() => { inflight -= 1; lastMutation = Math.max(lastMutation, now()); });
  };

  let lastMutation = now();
  const watchMutations = () => new MutationObserver(() => { lastMutation = now(); })
    .observe(document.documentElement, { subtree: true, childList: true, attributes: true, characterData: true });

  /** Input start to the last mutation before `quiet` ms with no mutation and no fetch in flight (capped). */
  async function settle(t0, quiet = 400, cap = 15000) {
    await raf();
    while ((inflight > 0 || now() - lastMutation < quiet) && now() - t0 < cap) await sleep(50);
    return round2(Math.max(0, lastMutation - t0));
  }

  const nodes = (root = document) => root.getElementsByTagName("*").length;
  const windows = () => [...document.querySelectorAll("section.tm-win")];
  const winName = (el) => (el.getAttribute("aria-label") || el.id || "?").split(/[ ·,]/)[0];
  const page = () => (document.querySelector('[role="tab"][aria-selected="true"]')?.title || "?").split(" (")[0];

  async function interaction(label, act) {
    phase = label;
    const t0 = now();
    act();
    await raf();
    await raf();
    const latency = round2(now() - t0);
    const settled = await settle(t0);
    out.interactions.push({ label, page: page(), latency, settle: settled, nodes: nodes() });
    return latency;
  }

  async function recordFrames(label, frames, step) {
    phase = label;
    const deltas = [];
    let prev = await raf();
    for (let i = 0; i < frames; i += 1) {
      step(i, frames);
      const t = await raf();
      deltas.push(round2(t - prev));
      prev = t;
    }
    out.frames.push({ label, page: page(), deltas });
  }

  function snapshotDom(label) {
    out.dom.push({
      label, page: page(), total: nodes(),
      windows: windows().map((el) => ({ fn: winName(el), nodes: nodes(el) })),
    });
  }

  function largestScroller(root) {
    let best = null;
    for (const el of [root, ...root.querySelectorAll("*")]) {
      const range = el.scrollHeight - el.clientHeight;
      if (range < 40) continue;
      const style = getComputedStyle(el);
      if (!/(auto|scroll)/.test(style.overflowY)) continue;
      if (!best || range > best.scrollHeight - best.clientHeight) best = el;
    }
    return best;
  }

  async function scrollWindow(label, root) {
    const el = largestScroller(root);
    if (!el) { out.notes.push(`${label}: no scroll region`); return; }
    const range = el.scrollHeight - el.clientHeight;
    const frames = cfg.quick ? 30 : 120;
    let pos = 0;
    let dir = 1;
    el.scrollTop = 0;
    await recordFrames(label, frames, () => {
      pos += 40 * dir;
      if (pos >= range) { pos = range; dir = -1; }
      if (pos <= 0) { pos = 0; dir = 1; }
      el.scrollTop = pos;
    });
    out.notes.push(`${label}: scroll range ${range}px`);
    el.scrollTop = 0;
  }

  async function resizeWorkspace(label) {
    const ws = document.getElementById("tm-ws");
    if (!ws) { out.notes.push(`${label}: no workspace`); return; }
    const before = ws.style.cssText;
    const full = ws.clientWidth;
    let min = full;
    await recordFrames(label, cfg.quick ? 30 : 90, (i, n) => {
      const tri = 1 - Math.abs(1 - (2 * i) / n);
      ws.style.width = `${Math.round(full * (1 - 0.45 * tri))}px`;
      ws.style.flex = "none";
      min = Math.min(min, ws.clientWidth);
    });
    ws.style.cssText = before;
    out.notes.push(`${label}: workspace width ${full}px to ${min}px`);
    await settle(now(), 300, 3000);
  }

  function clickTab(name) {
    const tab = [...document.querySelectorAll('[role="tab"]')].find((b) => (b.title || "").startsWith(`${name} (`));
    if (!tab) throw new Error(`no tab ${name}`);
    tab.click();
  }

  async function runCommand(label, text) {
    const input = document.querySelector('input[aria-label="Command line"]');
    input.focus();
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, text);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    await raf();
    await raf();
    await interaction(label, () => input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true })));
    const ribbon = document.querySelector(".tm-ribbon")?.textContent.replace(/\s+/g, " ").trim().slice(0, 80);
    out.notes.push(`${label}: ribbon "${ribbon}"`);
  }

  async function exerciseWindows(pageName) {
    for (const el of windows()) {
      if (!el.isConnected) continue;
      await scrollWindow(`scroll:${pageName}:${winName(el)}`, el);
    }
    await resizeWorkspace(`resize:${pageName}`);
    // Maximize the two windows with the most nodes, scroll each, then restore it.
    const biggestTwo = windows().sort((a, b) => nodes(b) - nodes(a)).slice(0, 2).map((el) => el.id);
    for (const id of biggestTwo) await maximizeAndScroll(pageName, document.getElementById(id));
  }

  async function maximizeAndScroll(pageName, biggest) {
    if (!biggest) return;
    const fn = winName(biggest);
    const max = biggest.querySelector(`button[aria-label="Maximize ${fn}"]`);
    if (!max) { out.notes.push(`max:${pageName}:${fn}: no button`); return; }
    await interaction(`max:${pageName}:${fn}`, () => max.click());
    snapshotDom(`max:${pageName}:${fn}`);
    await scrollWindow(`scroll-max:${pageName}:${fn}`, document.getElementById(biggest.id) || biggest);
    const restore = document.querySelector(`button[aria-label="Restore ${fn}"]`);
    if (restore) await interaction(`restore:${pageName}:${fn}`, () => restore.click());
  }

  async function openFilingReader() {
    const cf = windows().find((el) => winName(el) === "CF" || /Filings/.test(el.getAttribute("aria-label") || ""));
    const indexView = cf && [...cf.querySelectorAll("button")].find((b) => b.textContent.trim() === "Filing index");
    if (!indexView) { out.notes.push("cf-index: no Filing index button"); return; }
    await interaction("cf-index:Post-mortem:CF", () => indexView.click());
    snapshotDom("cf-index");
    await scrollWindow("scroll-index:Post-mortem:CF", cf);
    const read = cf.querySelector('button[aria-label^="Read "]');
    if (!read) { out.notes.push("cf-read: no Read button"); return; }
    await interaction("cf-read:Post-mortem:CF", () => read.click());
    snapshotDom("cf-read");
    await scrollWindow("scroll-reader:Post-mortem:CF", cf);
  }

  async function idleFrames() {
    await recordFrames("idle", 60, () => {});
  }

  async function waitReady() {
    const t0 = now();
    while (!(document.querySelector('input[aria-label="Command line"]') && document.querySelectorAll('[role="tab"]').length >= 5)) {
      if (now() - t0 > 60000) throw new Error("terminal did not render in 60 s");
      await sleep(100);
    }
    out.readyMs = round2(now());
    out.loadSettle = await settle(t0, 1000, 30000);
  }

  async function scenario() {
    await waitReady();
    out.visibility.push([document.visibilityState, document.hasFocus()]);
    await idleFrames();
    const pages = cfg.quick ? ["Company", "Post-mortem"] : ["Company", "Post-mortem", "Live print", "Market", "Prep"];
    const tickers = cfg.quick ? ["MSFT"] : ["MSFT", "NVDA", "AAPL"];
    for (const name of pages) {
      await interaction(`page:${name}`, () => clickTab(name));
      snapshotDom(`page:${name}`);
      if (["Company", "Post-mortem", "Live print"].includes(name)) {
        for (const ticker of tickers) {
          await runCommand(`ticker:${name}:${ticker}`, ticker);
          snapshotDom(`ticker:${name}:${ticker}`);
        }
      }
      await exerciseWindows(name);
      if (name === "Post-mortem") await openFilingReader();
    }
    await runCommand("cmd:AAPL FA Q", "AAPL FA Q");
    snapshotDom("cmd:AAPL FA Q");
    out.visibility.push([document.visibilityState, document.hasFocus()]);
    if (performance.memory) out.jsHeap = performance.memory.usedJSHeapSize;
  }

  async function main() {
    while (!document.documentElement) await sleep(10);
    watchMutations();
    try {
      await scenario();
      out.ok = true;
    } catch (error) {
      out.ok = false;
      out.errors.push(`scenario: ${error && error.message}`);
    }
    await sleep(3500);
    out.rafLate = rafLate.map(({ asked, ...rest }) => ({ ...rest, asked: round2(asked) }));
    out.rafTimeouts = rafLate.length;
    const occluded = rafLate.filter((entry) => entry.frameAfter === null || entry.frameAfter > 3000);
    out.valid = out.ok && occluded.length === 0 && out.visibility.every(([state]) => state === "visible");
    out.finished = new Date().toISOString();
    out.durationMs = round2(now());
    await fetch("/api/__perf/results", {
      method: "POST",
      headers: { "content-type": "application/json", "X-Requested-With": "filings-analyst" },
      body: JSON.stringify(out),
    });
    document.title = "PERF DONE";
  }
  main();
})();
