// E3 (docs/desktop/PHASE-6-SPEC.md): the same demo suite as playwright.config.ts,
// but every page and API call goes through fa-desktop-proxy, the loopback proxy
// the desktop app embeds. The proxy serves web/dist and forwards /api to the
// demo API, with its offline cache switched on, so a passing run shows the
// desktop app ships the same UI the browser gets.
//
//   cd web && npm run build
//   (cd ../rust && CARGO_TARGET_DIR=target-proxy cargo build -p fa-desktop-proxy)
//   PYTHON=../.venv/bin/python npx playwright test -c playwright.desktop.config.ts
//
// FA_DESKTOP_PROXY_BIN names another proxy binary. The API listens on :8541 and
// the proxy on :8542, so the direct suite (:8531) and a dev server are left alone.
import { existsSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, isAbsolute, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { defineConfig, devices } from "@playwright/test";

const WEB_ROOT = dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = resolve(WEB_ROOT, "..");
const API_PORT = 8541;
const PROXY_PORT = 8542;
const BASE_URL = `http://127.0.0.1:${PROXY_PORT}`;
const CI = Boolean(process.env.CI);

function pythonExecutable(): string {
  const raw = process.env.PYTHON ?? "python";
  if (!raw.includes("/") || isAbsolute(raw)) return raw;
  const fromCwd = resolve(process.cwd(), raw);
  if (existsSync(fromCwd)) return fromCwd;
  return resolve(REPO_ROOT, raw);
}

const dist = resolve(WEB_ROOT, "dist");
if (!existsSync(resolve(dist, "index.html"))) {
  throw new Error(`web/dist/index.html is missing (${dist}). Run \`npm run build\` in web/ first.`);
}
const proxyBinary = process.env.FA_DESKTOP_PROXY_BIN
  ?? resolve(REPO_ROOT, "rust", "target-proxy", "debug", process.platform === "win32" ? "fa-desktop-proxy.exe" : "fa-desktop-proxy");
if (!existsSync(proxyBinary)) {
  throw new Error(`fa-desktop-proxy is missing (${proxyBinary}). Build it with CARGO_TARGET_DIR=target-proxy cargo build -p fa-desktop-proxy in rust/.`);
}
// A fresh cache per run, so a saved copy from an earlier run cannot answer.
const cacheDir = process.env.FA_DESKTOP_CACHE_DIR ?? mkdtempSync(join(tmpdir(), "fa-desktop-e3-"));

export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  forbidOnly: CI,
  retries: CI ? 1 : 0,
  workers: 2,
  timeout: 30_000,
  outputDir: "test-results/desktop",
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report/desktop" }]],
  use: {
    baseURL: BASE_URL,
    trace: "on-first-retry",
  },
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"] }, testIgnore: /mobile\.spec\.ts$/ },
    { name: "mobile", use: { ...devices["Pixel 5"] }, testMatch: /mobile\.spec\.ts$/ },
  ],
  webServer: [
    {
      command: `"${pythonExecutable()}" -m uvicorn api.main:app --host 127.0.0.1 --port ${API_PORT}`,
      cwd: REPO_ROOT,
      env: { APP_MODE: "demo", WEB_ENRICH: "0", ALLOW_PUBLIC_INGEST: "0", WATCHER_ENABLED: "0",
        WORK_OWNER_CREATIONS_PER_ADDRESS_PER_HOUR: "1000" },
      url: `http://127.0.0.1:${API_PORT}/api/health/live`,
      reuseExistingServer: false,
      timeout: 60_000,
      stdout: "ignore",
      stderr: "pipe",
    },
    {
      command: `"${proxyBinary}" --dist "${dist}" --upstream http://127.0.0.1:${API_PORT} --port ${PROXY_PORT} --cache-dir "${cacheDir}"`,
      cwd: REPO_ROOT,
      env: { RUST_LOG: process.env.RUST_LOG ?? "fa_desktop_proxy=warn" },
      // Through the proxy: ready only once the proxy answers and reaches the API.
      url: `${BASE_URL}/api/health/live`,
      reuseExistingServer: false,
      timeout: 60_000,
      stdout: "ignore",
      stderr: "pipe",
    },
  ],
});
