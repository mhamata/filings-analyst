# Phase 11 profile: is the desktop webview the bottleneck?

Status: decision rule recorded before measurement (2026-10-15). Results follow below once measured.

Phase row (docs/BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md): "Native UI (conditional) · Only if needed · Run only if profiling shows the webview is the bottleneck. Otherwise skip."

## 1. Decision rule (fixed before any measurement)

The webview is the bottleneck only if, on the same steps, the same data and the same machine, at least one of these holds:

- **(a) Interaction latency.** The p95 interaction latency (input dispatched to the next frame with the DOM updated) in the webview is above 100 ms **and** above 1.5 times the browser's p95.
- **(b) Frame time.** The p95 frame time while scrolling or resizing the heaviest windows is above 33 ms in the webview **while** the browser stays at or below 16.7 ms.
- **(c) Memory.** The webview content-process memory is above 2 times the browser tab's **and** above 1 GB.

"The browser" is Chromium driven by Playwright (the browser most clients would otherwise use). WebKit driven by Playwright is recorded as an engine reference only: it separates "WebKit is slower" from "the WKWebView embedding is slower", and does not enter the rule.

If none holds, phase 11 is skipped and the numbers are recorded here. If one holds, phase 11 is built for the windows and metric that tripped it.
