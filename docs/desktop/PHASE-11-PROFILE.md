# Phase 11 profile: is the desktop webview the bottleneck?

Status: measured and decided, 2026-10-15 (20:46Z to 21:25Z). **Decision: skip phase 11.** No condition of the rule holds. The decision rule (section 1) was committed in 92b9c43 before the first measurement.

Phase row (docs/BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md): "Native UI (conditional) · Only if needed · Run only if profiling shows the webview is the bottleneck. Otherwise skip."

## 1. Decision rule (fixed before any measurement)

The webview is the bottleneck only if, on the same steps, the same data and the same machine, at least one of these holds:

- **(a) Interaction latency.** The p95 interaction latency (input dispatched to the next frame with the DOM updated) in the webview is above 100 ms **and** above 1.5 times the browser's p95.
- **(b) Frame time.** The p95 frame time while scrolling or resizing the heaviest windows is above 33 ms in the webview **while** the browser stays at or below 16.7 ms.
- **(c) Memory.** The webview content-process memory is above 2 times the browser tab's **and** above 1 GB.

"The browser" is Chromium driven by Playwright (the browser most clients would otherwise use). WebKit driven by Playwright is recorded as an engine reference only: it separates "WebKit is slower" from "the WKWebView embedding is slower", and does not enter the rule.

If none holds, phase 11 is skipped and the numbers are recorded here. If one holds, phase 11 is built for the windows and metric that tripped it.

## 2. Result

| Rule | Webview (WKWebView in the Tauri app) | Chromium | Threshold | Holds? |
|---|---|---|---|---|
| (a) p95 interaction latency, all steps pooled | **72 ms** (p50 38, max 77, n=185) | 43.6 ms (p50 32.4, max 50, n=222) | > 100 ms and > 1.5x browser | **No**. The ratio is 1.65x, but 72 ms is under 100 ms. |
| (b) p95 frame time, scrolling (all windows pooled) | **19 ms** (max 41, n=20,400 frames) | 18.3 ms (max 34.2, n=24,480) | webview > 33 ms while browser <= 16.7 ms | **No** |
| (b) p95 frame time, resizing the workspace | **27 ms** (max 39, n=2,250) | 17.7 ms (max 18.7, n=2,700) | same | **No**. No single window or page step has a webview p95 above 29 ms. |
| (c) content-process memory, peak RSS (max over runs) | **751 MB** (median 620; phys footprint median 570) | 560 MB renderer (median 544; footprint median 288) | > 2x browser and > 1 GB | **No**. The ratio is 1.34x, and 751 MB is under 1 GB. |

**Decision: phase 11 (native UI) is skipped.** By the rule, the webview is not the bottleneck on the terminal's heaviest windows. Applied by `scripts/perf/summarize_phase11.py` (`decision` in `logs/phase11/summary.json`: `webview_is_bottleneck: false`).

The webview is measurably slower than Chromium on this machine, but it stays inside the thresholds:

- **Interactions.** p95 is 72 ms against 44 ms, mostly on maximize/restore and page switches. Maximize Market/CAL is 77 ms against 36 ms.
- **Resizing.** The p95 frame is 27 ms against 18 ms, so roughly every other frame is dropped while the workspace narrows.
- **Engine, not embedding.** Playwright's WebKit 26.6 shows the same profile: interaction p95 76 ms, resize p95 27 ms. So the gap comes from the WebKit engine, not from the Tauri/WKWebView embedding. A native UI would replace the engine, so this is the reference to compare against if the question is reopened.
- **Startup stall.** One finding is outside the rule. In 3 of 5 valid webview runs, the first frame after the page started arrived about 1.2 s late (`rafLate`, phase `load`, `timerAfter` 1199-1200 ms, `frameAfter` 1201-1202 ms). That is a main-thread stall while the 1 MB bundle loads and first renders, not occlusion. It was not seen in Chromium or Playwright WebKit. Time to a rendered terminal (`readyMs`) is still similar: 431-482 ms against 417-470 ms (Chromium) and 431-441 ms (WebKit). This is a cold-start polish item for the desktop shell, not a reason for a native UI.

## 3. Setup (what was actually run)

- **Machine.** Apple M4, 10 cores, 16 GB, macOS 15.6. External display 1920x1080 at 60 Hz (the rAF interval is 16.7 ms in all engines), devicePixelRatio 1. Other Session 4 builders were running tests at the same time. The 1-minute load average is recorded for every run (section 6).
- **Desktop app.** The Session 3 unsigned build `Filings Analyst.app` (built 2026-10-15 14:07 local). It was copied read-only to the scratch dir and run from there. Its embedded web build is `assets/index-CKstOIkY.js`, `Terminal-uTrzWi1B.js`, `charts-DcHN8jaT.js`, `vendor-BF_NWvlO.js`, `index-BMYj9McP.css` and `Terminal-CPQ4L5O2.css`. The webview is the system WKWebView, WebKit 20621.3.11.11.3 (Safari 18.6). No new Tauri target was built: 9.6 GB was free, and reuse was preferred.
- **Same dist, same origin, same API for all engines.** The app embeds `web/dist` at compile time (`include_dir!`), and `fa-desktop-proxy` serves it. So the page under test is always the app's embedded build, served by the app's own proxy:
  - **Webview.** The app was started with `FA_DESKTOP_SELFTEST=load`, `FA_DESKTOP_SELFTEST_VISIBLE=1`, `FA_DESKTOP_SELFTEST_PATH=/api/__perf/page?...` and a long `FA_DESKTOP_SELFTEST_WAIT_MS`. This is the normal 1440x900 window (viewport 1440x872), opened on the harness page instead of `/terminal`.
  - **Browsers.** A fresh app launch idled its webview on `/api/__perf/blank`, and Playwright opened the same harness URL on that app's proxy origin, with viewport 1440x872.
  - `FA_DESKTOP_UPSTREAM=http://127.0.0.1:8572` is the collector (`scripts/perf/collector.py`). It serves the harness routes and forwards every other `/api` request to a local live API on 127.0.0.1:8571. That API was started with `APP_MODE=live OPENAI_API_KEY="" CACHE_DIR=<scratch> WEB_DIST=<scratch copy>` on the read-only corpus (5433), with no model calls and the work store off.
  - `FA_DESKTOP_DATA_DIR` pointed to scratch, so the proxy cache started empty there.
- **Browsers.** Playwright 1.63.0 (the main checkout's `web/node_modules`, used read-only), headed.
  - Chromium 153.0.8010.12 (`chromium-1243`).
  - WebKit: Playwright 1.63 expects build 2359, which is not installed. The installed `webkit-2370` (WebKit 26.6) was used through `executablePath`. Nothing was downloaded.

## 4. Method

1. **Harness.** `scripts/perf/harness.js` is loaded by the collector's `/api/__perf/page`. That page renames itself to `/terminal` and then loads the app's own `index.html` (fetched from the proxy) and its scripts. No WebDriver is involved, so the same script runs in WKWebView. It measures:
   - **Interaction latency.** `performance.now()` before dispatching the input, to the second `requestAnimationFrame` after it.
   - **Settle time.** Input to the last DOM mutation, once 400 ms pass with no mutation and no fetch in flight. This includes the network, so it is reported but not used by the rule.
   - **Frame times.** rAF deltas while scrolling each window's largest scroll region at 40 px per frame for 120 frames (bouncing at the ends), and while narrowing the workspace from 1012 px to 557 px and back over 90 frames.
   - **Long tasks** (Chromium only; there were none over 50 ms), DOM node counts per window, and visibility.
2. **Scenario, the same in every run.** Wait for the terminal, then 60 idle frames. Then, for each page (Company, Post-mortem, Live print, Market, Prep):
   - Switch to the page.
   - On Company, Post-mortem and Live print, switch the ticker through the command line: MSFT, then NVDA, then AAPL (typed value, then a timed Enter).
   - Scroll every window.
   - Resize the workspace.
   - Maximize the two windows with the most DOM nodes, scroll each while maximized, then restore it.
   - On Post-mortem only, open CF's Filing index, scroll it, open a filing (Read), and scroll the reader. The reader's scroll range is about 35,700 px.
   - Finally, run `AAPL FA Q`.

   That makes 37 timed interactions and about 4,600 frames per run.
3. **Heaviest windows**, measured by DOM nodes and scroll range:
   - FA, the financial statements grid: 521 nodes.
   - KPI: 516 nodes.
   - CF, the filings reader and index: 465 nodes on its median sample, up to about 1,140 while the reader is open. It has the largest scroll range, about 35,700 px.
   - Company page total: about 2,200 nodes.

   Maximize was applied to FA, KPI, CF, CAL, N, QM, ERN and G, as picked by node count.
4. **Rounds.** `scripts/perf/run_phase11.mjs` ran rounds 1-6, interleaving the three engines with the order rotated each round. The webview round 2 was invalid three times (see the limits section), so webview has 5 valid rounds (1, 3, 4, 5, 6) and each browser has 6.
   - Before each webview run, `open -a` brought the already-running app to the front, because an occluded WKWebView window renders no frames.
   - A run counts only if it was visible throughout and no frame was more than 3 s away.
5. **Memory.** `ps -o rss` was read every second for the processes new to each run. The content process is the WebContent process (webview, WebKit) or the largest `--type=renderer` process (Chromium). `footprint <pid>` was taken at the end of each run. Totals:
   - Webview: the app process plus its WebContent, Networking and GPU processes.
   - Chromium: all of its processes.
6. **Cleanup.** Every process started here (API on 8571, collector on 8572, app launches, browsers) was stopped. Ports 8571-8579 have no listener.

## 5. Per-window results

p95 at n=5-6 per step is close to the maximum (nearest-rank). The pooled figures in section 2 are what the rule uses.

### Interaction latency (ms): input to the second frame

| Step | webview p50 / p95 / max (n) | chromium p50 / p95 / max (n) | webkit p50 / p95 / max (n) |
|---|---|---|---|
| cf-index Post-mortem/CF | 21 / 42 / 42 (5) | 12 / 27 / 27 (6) | 18 / 36 / 36 (6) |
| cf-read Post-mortem/CF | 37 / 51 / 51 (5) | 32 / 35 / 35 (6) | 32 / 36 / 36 (6) |
| command AAPL FA Q | 51 / 57 / 57 (5) | 42 / 47 / 47 (6) | 59 / 77 / 77 (6) |
| max Company/FA | 62 / 73 / 73 (5) | 22 / 25 / 25 (6) | 39 / 59 / 59 (6) |
| max Company/KPI | 29 / 54 / 54 (5) | 22 / 25 / 25 (6) | 38 / 58 / 58 (6) |
| max Live print/N | 33 / 56 / 56 (5) | 13 / 18 / 18 (6) | 38 / 48 / 48 (6) |
| max Live print/QM | 37 / 53 / 53 (5) | 14 / 16 / 16 (6) | 34 / 51 / 51 (6) |
| max Market/CAL | 72 / 77 / 77 (5) | 32 / 36 / 36 (6) | 52 / 70 / 70 (6) |
| max Market/N | 64 / 76 / 76 (5) | 16 / 36 / 36 (6) | 59 / 70 / 70 (6) |
| max Post-mortem/CF | 36 / 48 / 48 (5) | 16 / 20 / 20 (6) | 29 / 66 / 66 (6) |
| max Post-mortem/FA | 39 / 62 / 62 (5) | 17 / 22 / 22 (6) | 35 / 53 / 53 (6) |
| max Prep/ERN | 43 / 64 / 64 (5) | 14 / 26 / 26 (6) | 43 / 62 / 62 (6) |
| max Prep/G | 29 / 45 / 45 (5) | 13 / 17 / 17 (6) | 31 / 49 / 49 (6) |
| page Company | 65 / 67 / 67 (5) | 49 / 50 / 50 (6) | 76 / 85 / 85 (6) |
| page Live print | 48 / 65 / 65 (5) | 33 / 41 / 41 (6) | 68 / 76 / 76 (6) |
| page Market | 56 / 72 / 72 (5) | 30 / 34 / 34 (6) | 42 / 76 / 76 (6) |
| page Post-mortem | 66 / 76 / 76 (5) | 28 / 34 / 34 (6) | 58 / 81 / 81 (6) |
| page Prep | 62 / 77 / 77 (5) | 34 / 38 / 38 (6) | 61 / 91 / 91 (6) |
| restore Company/FA | 48 / 49 / 49 (5) | 33 / 34 / 34 (6) | 35 / 47 / 47 (6) |
| restore Company/KPI | 33 / 33 / 33 (5) | 33 / 34 / 34 (6) | 33 / 41 / 41 (6) |
| restore Live print/N | 33 / 34 / 34 (5) | 33 / 33 / 33 (6) | 35 / 43 / 43 (6) |
| restore Live print/QM | 25 / 29 / 29 (5) | 10 / 26 / 26 (6) | 23 / 28 / 28 (6) |
| restore Market/CAL | 50 / 66 / 66 (5) | 33 / 34 / 34 (6) | 34 / 52 / 52 (6) |
| restore Market/N | 51 / 66 / 66 (5) | 33 / 34 / 34 (6) | 39 / 51 / 51 (6) |
| restore Post-mortem/CF | 33 / 34 / 34 (5) | 33 / 33 / 33 (6) | 33 / 42 / 42 (6) |
| restore Post-mortem/FA | 31 / 32 / 32 (5) | 33 / 34 / 34 (6) | 34 / 49 / 49 (6) |
| restore Prep/ERN | 33 / 34 / 34 (5) | 33 / 33 / 33 (6) | 33 / 38 / 38 (6) |
| restore Prep/G | 26 / 39 / 39 (5) | 15 / 17 / 17 (6) | 33 / 42 / 42 (6) |
| ticker Company | 35 / 68 / 68 (15) | 34 / 50 / 50 (18) | 34 / 69 / 69 (18) |
| ticker Live print | 33 / 39 / 39 (15) | 33 / 38 / 38 (18) | 34 / 45 / 45 (18) |
| ticker Post-mortem | 49 / 50 / 50 (15) | 34 / 45 / 45 (18) | 50 / 55 / 55 (18) |

### Frame time (ms) while scrolling or resizing

| Step | webview p50 / p95 / max (n) | chromium p50 / p95 / max (n) | webkit p50 / p95 / max (n) |
|---|---|---|---|
| idle | 17 / 18 / 25 (300) | 17 / 18 / 19 (360) | 17 / 18 / 26 (360) |
| resize Company | 23 / 27 / 39 (450) | 17 / 17 / 19 (540) | 20 / 26 / 57 (540) |
| resize Live print | 17 / 20 / 26 (450) | 17 / 18 / 19 (540) | 16 / 23 / 38 (540) |
| resize Market | 21 / 26 / 33 (450) | 17 / 18 / 19 (540) | 17 / 25 / 48 (540) |
| resize Post-mortem | 24 / 29 / 35 (450) | 17 / 18 / 19 (540) | 17 / 29 / 41 (540) |
| resize Prep | 17 / 22 / 30 (450) | 17 / 18 / 19 (540) | 17 / 21 / 44 (540) |
| scroll Company/DES | 17 / 18 / 22 (600) | 17 / 18 / 19 (720) | 17 / 18 / 19 (720) |
| scroll Company/FA | 17 / 19 / 21 (600) | 17 / 18 / 19 (720) | 17 / 18 / 19 (720) |
| scroll Company/KPI | 17 / 19 / 22 (600) | 17 / 18 / 19 (720) | 17 / 18 / 35 (720) |
| scroll Company/OWN | 17 / 19 / 21 (600) | 17 / 18 / 19 (720) | 17 / 18 / 19 (720) |
| scroll Company/PROF | 17 / 18 / 21 (600) | 17 / 18 / 19 (720) | 17 / 18 / 29 (720) |
| scroll Company/VAL | 17 / 18 / 21 (600) | 17 / 19 / 19 (720) | 17 / 18 / 19 (720) |
| scroll Live print/G | 17 / 18 / 20 (600) | 17 / 18 / 19 (720) | 17 / 18 / 19 (720) |
| scroll Live print/N | 17 / 18 / 24 (600) | 17 / 18 / 19 (720) | 17 / 18 / 19 (720) |
| scroll Live print/QM | 17 / 19 / 23 (600) | 17 / 18 / 19 (720) | 17 / 18 / 21 (720) |
| scroll Market/CAL | 17 / 19 / 21 (600) | 17 / 18 / 19 (720) | 17 / 18 / 20 (720) |
| scroll Market/ECO | 17 / 18 / 20 (600) | 17 / 18 / 19 (720) | 17 / 18 / 19 (720) |
| scroll Market/G | 17 / 19 / 21 (600) | 17 / 18 / 19 (720) | 17 / 18 / 19 (720) |
| scroll Market/N | 17 / 19 / 20 (600) | 17 / 18 / 19 (720) | 17 / 18 / 20 (720) |
| scroll Market/QM | 17 / 19 / 21 (600) | 17 / 18 / 33 (720) | 17 / 18 / 19 (720) |
| scroll Post-mortem/CF | 17 / 18 / 19 (600) | 17 / 19 / 19 (720) | 17 / 18 / 19 (720) |
| scroll Post-mortem/EE | 17 / 18 / 21 (600) | 17 / 18 / 19 (720) | 17 / 18 / 19 (720) |
| scroll Post-mortem/EVT | 17 / 18 / 20 (600) | 17 / 18 / 19 (720) | 17 / 18 / 19 (720) |
| scroll Post-mortem/FA | 17 / 18 / 20 (600) | 17 / 19 / 19 (720) | 17 / 18 / 20 (720) |
| scroll Post-mortem/NOTE | 17 / 19 / 26 (600) | 17 / 18 / 19 (720) | 17 / 18 / 25 (720) |
| scroll Prep/EE | 17 / 19 / 20 (600) | 17 / 18 / 19 (720) | 17 / 18 / 19 (720) |
| scroll Prep/ERN | 17 / 19 / 24 (600) | 17 / 18 / 19 (720) | 17 / 18 / 19 (720) |
| scroll Prep/EVT | 17 / 19 / 24 (600) | 17 / 18 / 33 (720) | 17 / 18 / 121 (720) |
| scroll Prep/G | 17 / 19 / 20 (600) | 17 / 18 / 19 (720) | 17 / 18 / 25 (720) |
| scroll Prep/NOTE | 17 / 18 / 21 (600) | 17 / 18 / 19 (720) | 17 / 18 / 19 (720) |
| scroll-index Post-mortem/CF | 17 / 18 / 29 (600) | 17 / 18 / 33 (720) | 17 / 18 / 19 (720) |
| scroll-max Company/FA | 17 / 18 / 24 (600) | 17 / 18 / 19 (720) | 17 / 18 / 21 (720) |
| scroll-max Company/KPI | 17 / 18 / 22 (600) | 17 / 18 / 19 (720) | 17 / 18 / 25 (720) |
| scroll-max Live print/N | 17 / 18 / 20 (600) | 17 / 18 / 19 (720) | 17 / 18 / 23 (720) |
| scroll-max Market/CAL | 17 / 19 / 41 (600) | 17 / 18 / 19 (720) | 17 / 18 / 19 (720) |
| scroll-max Market/N | 17 / 19 / 24 (600) | 17 / 18 / 19 (720) | 17 / 18 / 22 (720) |
| scroll-max Post-mortem/CF | 17 / 18 / 20 (600) | 17 / 18 / 19 (720) | 17 / 18 / 19 (720) |
| scroll-max Post-mortem/FA | 17 / 18 / 20 (600) | 17 / 18 / 33 (720) | 17 / 18 / 21 (720) |
| scroll-max Prep/ERN | 17 / 18 / 21 (600) | 17 / 18 / 34 (720) | 17 / 18 / 19 (720) |
| scroll-reader Post-mortem/CF | 17 / 18 / 22 (600) | 17 / 18 / 19 (720) | 17 / 18 / 99 (720) |

### Settle time (ms): input to data shown (includes local network; not used by the rule)

| Step | webview p50 / p95 / max (n) | chromium p50 / p95 / max (n) | webkit p50 / p95 / max (n) |
|---|---|---|---|
| cf-index Post-mortem/CF | 31 / 359 / 359 (5) | 16 / 22 / 22 (6) | 12 / 27 / 27 (6) |
| cf-read Post-mortem/CF | 60 / 68 / 68 (5) | 77 / 95 / 95 (6) | 80 / 90 / 90 (6) |
| command AAPL FA Q | 28 / 55 / 55 (5) | 23 / 69 / 69 (6) | 36 / 228 / 228 (6) |
| max Company/FA | 23 / 26 / 26 (5) | 15 / 18 / 18 (6) | 8 / 20 / 20 (6) |
| max Company/KPI | 7 / 21 / 21 (5) | 15 / 17 / 17 (6) | 7 / 21 / 21 (6) |
| max Live print/N | 4 / 15 / 15 (5) | 2 / 10 / 10 (6) | 3 / 13 / 13 (6) |
| max Live print/QM | 11 / 14 / 14 (5) | 8 / 9 / 9 (6) | 4 / 11 / 11 (6) |
| max Market/CAL | 54 / 56 / 56 (5) | 23 / 32 / 32 (6) | 18 / 36 / 36 (6) |
| max Market/N | 41 / 50 / 50 (5) | 14 / 32 / 32 (6) | 24 / 34 / 34 (6) |
| max Post-mortem/CF | 8 / 14 / 14 (5) | 9 / 11 / 11 (6) | 4 / 17 / 17 (6) |
| max Post-mortem/FA | 9 / 14 / 14 (5) | 9 / 12 / 12 (6) | 6 / 12 / 12 (6) |
| max Prep/ERN | 12 / 13 / 13 (5) | 8 / 10 / 10 (6) | 8 / 12 / 12 (6) |
| max Prep/G | 166 / 181 / 181 (5) | 161 / 166 / 166 (6) | 167 / 181 / 181 (6) |
| page Company | 1335 / 1910 / 1910 (5) | 1106 / 1611 / 1611 (6) | 1346 / 2500 / 2500 (6) |
| page Live print | 1069 / 1573 / 1573 (5) | 858 / 1106 / 1106 (6) | 879 / 1398 / 1398 (6) |
| page Market | 1475 / 1975 / 1975 (5) | 886 / 1096 / 1096 (6) | 1491 / 2115 / 2115 (6) |
| page Post-mortem | 58 / 68 / 68 (5) | 57 / 83 / 83 (6) | 65 / 84 / 84 (6) |
| page Prep | 175 / 1392 / 1392 (5) | 177 / 1074 / 1074 (6) | 182 / 200 / 200 (6) |
| restore Company/FA | 18 / 21 / 21 (5) | 14 / 19 / 19 (6) | 7 / 16 / 16 (6) |
| restore Company/KPI | 8 / 18 / 18 (5) | 14 / 17 / 17 (6) | 5 / 12 / 12 (6) |
| restore Live print/N | 4 / 12 / 12 (5) | 4 / 8 / 8 (6) | 6 / 11 / 11 (6) |
| restore Live print/QM | 5 / 12 / 12 (5) | 6 / 10 / 10 (6) | 3 / 11 / 11 (6) |
| restore Market/CAL | 38 / 49 / 49 (5) | 20 / 31 / 31 (6) | 16 / 32 / 32 (6) |
| restore Market/N | 37 / 56 / 56 (5) | 22 / 30 / 30 (6) | 22 / 30 / 30 (6) |
| restore Post-mortem/CF | 8 / 13 / 13 (5) | 5 / 13 / 13 (6) | 4 / 11 / 11 (6) |
| restore Post-mortem/FA | 9 / 10 / 10 (5) | 7 / 11 / 11 (6) | 4 / 12 / 12 (6) |
| restore Prep/ERN | 11 / 12 / 12 (5) | 6 / 8 / 8 (6) | 6 / 12 / 12 (6) |
| restore Prep/G | 177 / 180 / 180 (5) | 169 / 173 / 173 (6) | 174 / 178 / 178 (6) |
| ticker Company | 1324 / 3024 / 3024 (15) | 955 / 2609 / 2609 (18) | 971 / 2609 / 2609 (18) |
| ticker Live print | 24 / 424 / 424 (15) | 21 / 40 / 40 (18) | 25 / 39 / 39 (18) |
| ticker Post-mortem | 44 / 60 / 60 (15) | 45 / 60 / 60 (18) | 50 / 118 / 118 (18) |

### DOM nodes per window (median over samples; identical across engines)

| Page/window | webview | chromium | webkit |
|---|---|---|---|
| Company/(page total) | 2195 | 2195 | 2194 |
| Company/DES | 225 | 225 | 225 |
| Company/FA | 521 | 521 | 521 |
| Company/KPI | 516 | 516 | 516 |
| Company/OWN | 344 | 344 | 344 |
| Company/PROF | 231 | 231 | 231 |
| Company/VAL | 215 | 215 | 215 |
| Live print/(page total) | 836 | 836 | 836 |
| Live print/EVT | 47 | 47 | 47 |
| Live print/G | 98 | 98 | 98 |
| Live print/N | 350 | 350 | 350 |
| Live print/QM | 158 | 158 | 158 |
| Live print/TR | 37 | 37 | 37 |
| Market/(page total) | 1318 | 1318 | 1318 |
| Market/CAL | 300 | 300 | 300 |
| Market/ECO | 270 | 270 | 270 |
| Market/G | 98 | 98 | 98 |
| Market/N | 350 | 350 | 350 |
| Market/QM | 158 | 158 | 158 |
| Post-mortem/(page total) | 1309 | 1309 | 1309 |
| Post-mortem/CF | 465 | 465 | 465 |
| Post-mortem/EE | 48 | 48 | 48 |
| Post-mortem/EVT | 47 | 47 | 47 |
| Post-mortem/FA | 521 | 521 | 521 |
| Post-mortem/NOTE | 87 | 87 | 87 |
| Prep/(page total) | 659 | 659 | 659 |
| Prep/EE | 48 | 48 | 48 |
| Prep/ERN | 183 | 183 | 183 |
| Prep/EVT | 47 | 47 | 47 |
| Prep/FA | 521 | 521 | 521 |
| Prep/G | 98 | 98 | 98 |
| Prep/GUID | 30 | 30 | 30 |
| Prep/NOTE | 87 | 87 | 87 |

## 6. Memory and load per run

| Engine | Content process peak RSS, median / max | Content footprint at end, median / max | All engine processes peak RSS, median / max | 1-min load before runs |
|---|---|---|---|---|
| webview | 620 / 751 MB | 570 / 597 MB | 807 / 1,019 MB | 2.07-5.02 |
| chromium | 544 / 560 MB | 288 / 323 MB | 1,315 / 1,332 MB | 1.52-15.65 |
| webkit (reference) | 575 / 606 MB | 444 / 478 MB | 844 / 884 MB | 2.14-7.45 |

The per-run rows (PIDs, `uptime` before each run, attempts and results) are in `logs/phase11/runs.csv`. Chromium's round 4 ran at load 15.65 because of another builder. Its numbers in that round are in line with its other rounds.

## 7. Raw data

All paths are under `docs/desktop/logs/phase11/`.

- `summary.json`: pooled statistics, memory, load and the decision as computed.
- `interactions.csv`: every timed interaction (round, engine, label, latency, settle, DOM nodes).
- `frame-series.csv`: per-run statistics for each frame series (frames, p50, p95, max, frames over 25 ms and over 33 ms).
- `runs.csv`: one row per run, including invalid attempts.
- `raw-results.jsonl.gz`: every harness result as posted, including all frame deltas, notes, `rafLate` and the user agent.
- `memory.csv.gz`: the one-second RSS samples by role and PID.

To reproduce:

1. Start the live API on 8571 and `python scripts/perf/collector.py --port 8572 --out <file>`.
2. Run `node scripts/perf/run_phase11.mjs` with `FA_APP`, `PW_NODE_MODULES`, `PW_WEBKIT`, `PERF_OUT` and `FA_DATA_DIR` set (see the header of the script).
3. Run `python scripts/perf/summarize_phase11.py --results <file> --runs <PERF_OUT>/runs.csv --out <dir>`.

## 8. Limits of the measurement

- **Synthetic input.** Inputs are dispatched from script (`click()`, a synthetic `keydown`, `scrollTop` per frame). They skip OS event delivery and hit-testing, and scrolling is not compositor-driven wheel scrolling. Latency is measured as input to the second rAF, which approximates "the next frame with the DOM updated". It does not capture display latency.
- **Simulated window resizing.** The webview window cannot be resized from the page without OS automation, which was not used. So "resizing" narrows the workspace element, which reflows the window grid. It does not resize the OS window.
- **Timer resolution.** WebKit rounds `performance.now()` to 1 ms (webview and WebKit values are whole numbers), against about 0.1 ms in Chromium. This does not change any verdict.
- **Excluded webview round.** Webview round 2 (three attempts) was excluded. That harness version counted any frame later than 1 s as invalid. Re-run with the corrected harness (it records how late the frame came), the same pattern turned out to be the about 1.2 s startup stall, not occlusion. Those three attempts are still in `raw-results.jsonl.gz` and `runs.csv`, marked invalid. Round 6 was added for all engines to keep 5 valid webview rounds.
- **WebKit build.** The engine reference is Playwright's WebKit 26.6, which is newer than the system WebKit (Safari 18.6) behind the webview. Agreement between the two supports the "engine, not embedding" reading, but it is not the same build.
- **Process attribution.** Content processes are identified as processes new during the run. A WebContent process started by another app at the same moment could be mistaken for the app's. The PIDs are in `runs.csv`.
- **Scope.** One machine (M4, 60 Hz display, DPR 1) and one corpus slice: the four default issuers, with the terminal at its default layout plus maximized windows. The test did not cover Windows (WebView2), Retina or 120 Hz displays, low-memory machines, long sessions (leaks over hours) or answer streaming (no model calls were allowed).
- **Load.** Other builders shared the machine (load 1.5-15.7). The engines were interleaved and rotated so that load affects them alike, not removed.
