// Phase 11 profiling runner (docs/desktop/PHASE-11-PROFILE.md).
//
// Runs the harness scenario in interleaved rounds in three engines that all load
// the same page from the same desktop proxy build:
//   webview  - the built Tauri app (WKWebView), opened on /api/__perf/page;
//   chromium - Playwright Chromium (headed), against a second app launch whose
//              webview idles on /api/__perf/blank and whose proxy serves the page;
//   webkit   - Playwright WebKit (headed), the same way (engine reference).
// The collector (scripts/perf/collector.py) must already run as the app's upstream.
// Memory is sampled from the OS (ps rss every second; footprint at the end).
//
// Env: FA_APP (path to the .app), PW_NODE_MODULES (a node_modules with playwright),
// PW_WEBKIT (optional WebKit executable), PERF_OUT (output dir), PERF_ROUNDS,
// PERF_ENGINES (comma list), PERF_QUICK=1, COLLECTOR (default http://127.0.0.1:8572),
// FA_DATA_DIR (scratch app data).
import { spawn, execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";

const require = createRequire(path.join(process.env.PW_NODE_MODULES, "x.js"));
const { chromium, webkit } = require("playwright");

const APP = process.env.FA_APP;
const BIN = path.join(APP, "Contents/MacOS/filings-analyst-desktop");
const OUT = process.env.PERF_OUT;
const ROUNDS = Number(process.env.PERF_ROUNDS || 5);
const ENGINES = (process.env.PERF_ENGINES || "webview,chromium,webkit").split(",");
const QUICK = process.env.PERF_QUICK === "1";
const COLLECTOR = process.env.COLLECTOR || "http://127.0.0.1:8572";
const DATA_DIR = process.env.FA_DATA_DIR;
const TIMEOUT_MS = 8 * 60 * 1000;
fs.mkdirSync(OUT, { recursive: true });
const memLog = path.join(OUT, "memory.csv");
const runLog = path.join(OUT, "runs.csv");
if (!fs.existsSync(memLog)) fs.writeFileSync(memLog, "round,engine,t_ms,role,pid,rss_kb\n");
if (!fs.existsSync(runLog)) fs.writeFileSync(runLog, "round,engine,attempt,order,started,load1_before,load1_after,uptime_before,content_pid,content_rss_peak_kb,content_footprint_kb,total_rss_peak_kb,result\n");

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const uptime = () => execFileSync("uptime").toString().trim();
const load1 = (u) => Number((u.match(/load averages?: ([\d.]+)/) || [])[1]);

function processes() {
  const rows = execFileSync("ps", ["-axo", "pid=,ppid=,rss=,command="], { maxBuffer: 1 << 24 }).toString().split("\n");
  return rows.filter(Boolean).map((line) => {
    const m = line.trim().match(/^(\d+)\s+(\d+)\s+(\d+)\s+(.*)$/);
    return m && { pid: +m[1], ppid: +m[2], rss: +m[3], cmd: m[4] };
  }).filter(Boolean);
}

function footprintKb(pid) {
  try {
    const text = execFileSync("footprint", [String(pid)], { stdio: ["ignore", "pipe", "ignore"] }).toString();
    const m = text.match(/Footprint: ([\d.]+) (KB|MB|GB)/);
    if (!m) return "";
    return Math.round(Number(m[1]) * { KB: 1, MB: 1024, GB: 1024 * 1024 }[m[2]]);
  } catch { return ""; }
}

/** Classify the processes that belong to one engine run. */
function roles(engine, appPid, baseline) {
  const all = processes();
  const fresh = all.filter((p) => !baseline.has(p.pid));
  const out = [];
  if (engine === "webview") {
    for (const p of all) if (p.pid === appPid) out.push({ role: "app", ...p });
    for (const p of fresh) {
      if (/com\.apple\.WebKit\.WebContent/.test(p.cmd) && !/ms-playwright/.test(p.cmd)) out.push({ role: "content", ...p });
      else if (/com\.apple\.WebKit\.(Networking|GPU)/.test(p.cmd) && !/ms-playwright/.test(p.cmd)) out.push({ role: "webkit-aux", ...p });
    }
  } else if (engine === "chromium") {
    for (const p of fresh) {
      if (!/ms-playwright\/chromium-\d+\//.test(p.cmd)) continue;
      out.push({ role: /--type=renderer/.test(p.cmd) ? "renderer" : "browser-aux", ...p });
    }
  } else {
    for (const p of fresh) {
      if (!/ms-playwright\/webkit/.test(p.cmd)) continue;
      out.push({ role: /WebContent/.test(p.cmd) ? "content" : "browser-aux", ...p });
    }
  }
  return out;
}

async function launchApp(pagePath, tag) {
  const log = fs.openSync(path.join(OUT, `app-${tag}.log`), "w");
  const child = spawn(BIN, [], {
    env: {
      ...process.env, OPENAI_API_KEY: "",
      FA_DESKTOP_UPSTREAM: COLLECTOR, FA_DESKTOP_DATA_DIR: DATA_DIR,
      FA_DESKTOP_SELFTEST: "load", FA_DESKTOP_SELFTEST_PATH: pagePath,
      FA_DESKTOP_SELFTEST_VISIBLE: "1", FA_DESKTOP_SELFTEST_WAIT_MS: String(TIMEOUT_MS + 60000),
    },
    stdio: ["ignore", "ignore", "pipe"],
  });
  let origin = null;
  child.stderr.on("data", (buf) => {
    fs.writeSync(log, buf);
    const m = buf.toString().match(/proxy (http:\/\/127\.0\.0\.1:\d+)/);
    if (m) origin = m[1];
  });
  const t0 = Date.now();
  while (!origin) {
    if (Date.now() - t0 > 20000 || child.exitCode !== null) throw new Error(`app did not report its proxy (${tag})`);
    await sleep(100);
  }
  return { child, origin, close: () => fs.closeSync(log) };
}

async function stopApp(app) {
  if (app.child.exitCode === null) {
    app.child.kill("SIGTERM");
    for (let i = 0; i < 50 && app.child.exitCode === null; i += 1) await sleep(100);
    if (app.child.exitCode === null) app.child.kill("SIGKILL");
  }
  app.close();
}

async function waitDone(engine, round, attempt, sample) {
  const t0 = Date.now();
  while (Date.now() - t0 < TIMEOUT_MS) {
    sample(Date.now() - t0);
    const r = await fetch(`${COLLECTOR}/api/__perf/status?engine=${engine}&round=${round}&attempt=${attempt}`).then((x) => x.json());
    if (r.done) return r.valid ? "ok" : "invalid";
    await sleep(1000);
  }
  return "timeout";
}

async function runEngine(engine, round, order, attempt) {
  const uBefore = uptime();
  const started = new Date().toISOString();
  const baseline = new Set(processes().map((p) => p.pid));
  const query = `/api/__perf/page?engine=${engine}&round=${round}&attempt=${attempt}${QUICK ? "&quick=1" : ""}`;
  const app = await launchApp(engine === "webview" ? query : "/api/__perf/blank", `${engine}-r${round}-a${attempt}`);
  if (engine === "webview") {
    // A WKWebView window that is occluded renders no frames; bring the running
    // app to the front (LaunchServices activates the existing process).
    await sleep(1500);
    try { execFileSync("open", ["-a", APP]); } catch { /* recorded by the harness as invalid */ }
  }
  let browser = null;
  const peaks = new Map();
  let totalPeak = 0;
  const sample = (t) => {
    const rs = roles(engine, app.child.pid, baseline);
    let total = 0;
    for (const p of rs) {
      fs.appendFileSync(memLog, `${round},${engine},${t},${p.role},${p.pid},${p.rss}\n`);
      if (["content", "renderer"].includes(p.role)) peaks.set(p.pid, Math.max(peaks.get(p.pid) || 0, p.rss));
      if (p.role !== "app" || engine === "webview") total += p.rss;
    }
    totalPeak = Math.max(totalPeak, total);
  };
  let ok = "error";
  try {
    if (engine !== "webview") {
      const type = engine === "chromium" ? chromium : webkit;
      const opts = { headless: false };
      if (engine === "webkit" && process.env.PW_WEBKIT) opts.executablePath = process.env.PW_WEBKIT;
      browser = await type.launch(opts);
      const context = await browser.newContext({ viewport: { width: 1440, height: 872 } });
      const page = await context.newPage();
      await page.goto(app.origin + query);
    }
    ok = await waitDone(engine, round, attempt, sample);
  } catch (error) {
    fs.appendFileSync(path.join(OUT, "errors.log"), `${engine} r${round}: ${error.stack}\n`);
  }
  // The content process with the highest peak is the one that ran the page.
  const [contentPid, contentPeak] = [...peaks.entries()].sort((a, b) => b[1] - a[1])[0] || ["", ""];
  const fp = contentPid ? footprintKb(contentPid) : "";
  if (browser) await browser.close().catch(() => {});
  await stopApp(app);
  const uAfter = uptime();
  fs.appendFileSync(runLog, [round, engine, attempt, order, started, load1(uBefore), load1(uAfter), `"${uBefore}"`,
    contentPid, contentPeak, fp, totalPeak, ok].join(",") + "\n");
  console.log(`${started} r${round} a${attempt} ${engine}: ${ok} content=${contentPid} peak=${contentPeak}KB fp=${fp}KB load=${load1(uBefore)}`);
  await sleep(2000);
  return ok;
}

const startRound = Number(process.env.PERF_START_ROUND || 1);
for (let round = startRound; round < startRound + ROUNDS; round += 1) {
  const shift = (round - 1) % ENGINES.length;
  const order = [...ENGINES.slice(shift), ...ENGINES.slice(0, shift)];
  for (const [i, engine] of order.entries()) {
    for (let attempt = 1; attempt <= 3; attempt += 1) {
      if ((await runEngine(engine, round, i + 1, attempt)) === "ok") break;
    }
  }
}
