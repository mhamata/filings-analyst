// End-to-end suite: Playwright drives the built SPA served by the FastAPI app
// in APP_MODE=demo (synthetic fixtures, no database, no keys). The API runs
// from the repo root on :8531 so a development server on :8530 is left alone.
//
//   cd web && npm run build && PYTHON=.venv/bin/python npm run e2e
//
// PYTHON names the interpreter that has the locked requirements; a relative
// path is resolved against the current directory first, then the repo root,
// so both `PYTHON=.venv/bin/python` and `PYTHON=../.venv/bin/python` work
// from web/. CI sets PYTHON=python after installing requirements.lock.
import { existsSync } from "node:fs";
import { dirname, isAbsolute, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { defineConfig, devices } from "@playwright/test";

const WEB_ROOT = dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = resolve(WEB_ROOT, "..");
const PORT = 8531;
const BASE_URL = `http://127.0.0.1:${PORT}`;
const CI = Boolean(process.env.CI);

/** The interpreter for uvicorn: a bare command stays a PATH lookup; a path is
 *  made absolute against where the command was typed, else the repo root. */
function pythonExecutable(): string {
  const raw = process.env.PYTHON ?? "python";
  if (!raw.includes("/") || isAbsolute(raw)) return raw;
  const fromCwd = resolve(process.cwd(), raw);
  if (existsSync(fromCwd)) return fromCwd;
  return resolve(REPO_ROOT, raw);
}

// The API serves web/dist; without a build every page is a 404 and each spec
// would fail with an unhelpful selector timeout instead of this message.
const index = resolve(WEB_ROOT, "dist", "index.html");
if (!existsSync(index)) {
  throw new Error(
    `web/dist/index.html is missing (${index}). The demo API serves the built app: run \`npm run build\` in web/ before \`npm run e2e\`.`,
  );
}

export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  forbidOnly: CI,
  retries: CI ? 1 : 0,
  // Use the same bounded load locally and in CI. Letting local core count
  // select many browsers can starve the shared API and obscure report results.
  workers: 2,
  timeout: 30_000,
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    baseURL: BASE_URL,
    trace: "on-first-retry",
  },
  projects: [
    // The desktop suite: every spec except the mobile pane bar.
    { name: "chromium", use: { ...devices["Desktop Chrome"] }, testIgnore: /mobile\.spec\.ts$/ },
    // The pane bar only exists under 960px; Pixel 5 keeps the run on Chromium.
    { name: "mobile", use: { ...devices["Pixel 5"] }, testMatch: /mobile\.spec\.ts$/ },
  ],
  webServer: {
    // Quoted: the checkout may live under a path with spaces.
    command: `"${pythonExecutable()}" -m uvicorn api.main:app --host 127.0.0.1 --port ${PORT}`,
    cwd: REPO_ROOT,
    env: { APP_MODE: "demo", WEB_ENRICH: "0", ALLOW_PUBLIC_INGEST: "0", WATCHER_ENABLED: "0",
      // Every spec creates research accounts from one address; production keeps 5 an hour.
      WORK_OWNER_CREATIONS_PER_ADDRESS_PER_HOUR: "1000" },
    url: `${BASE_URL}/api/health/live`,
    reuseExistingServer: !CI,
    timeout: 60_000,
    stdout: "ignore",
    stderr: "pipe",
  },
});
