// W6 real-data journey (Phase 7). It does NOT start a server: start the API
// yourself on :8533 in live mode against the read-only local corpus with the
// research account on the disposable work database, then run
//
//   cd web && npm run build && npx playwright test -c playwright.work.config.ts
//
// Required API environment (see docs/workflows/S7-ACCEPTANCE.md):
//   APP_MODE=live  OPENAI_API_KEY= (empty)  WEB_ENRICH=0  ALLOW_PUBLIC_INGEST=0
//   WATCHER_ENABLED=0  DATABASE_URL = local corpus (read-only transactions)
//   WORK_STORE_ENABLED=1  WORK_DATABASE_URL = disposable database with
//   `python scripts/migrate.py --work` applied.
// The spec checks /api/runtime (live) and that POST /api/answers refuses
// without a key before it does anything else; it never generates an answer.
import { defineConfig, devices } from "@playwright/test";

const BASE_URL = process.env.WORK_BASE_URL ?? "http://127.0.0.1:8533";

export default defineConfig({
  testDir: "e2e-work",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 240_000,
  expect: { timeout: 30_000 },
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report-work" }]],
  use: { baseURL: BASE_URL, trace: "retain-on-failure", acceptDownloads: true },
  projects: [{ name: "work", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 1000 } } }],
});
