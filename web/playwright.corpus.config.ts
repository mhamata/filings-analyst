// Local-corpus acceptance run (phase 3, A2 and A13 on real data). It does NOT
// start a server: start the API yourself on :8532 against the local
// full-corpus Postgres with every paid path off, then run
//
//   cd web && npm run build && npx playwright test -c playwright.corpus.config.ts
//
// Required API environment (see docs/terminal/S3.5-ACCEPTANCE.md):
//   APP_MODE=live  OPENAI_API_KEY= (empty)  WEB_ENRICH=0  ALLOW_PUBLIC_INGEST=0
//   WATCHER_ENABLED=0, and DATABASE_URL pointing at the local corpus, ideally
//   with options=-c default_transaction_read_only=on.
// The spec checks /api/runtime (live, healthy) and that POST /api/answers
// refuses with 409 before it does anything else.
import { defineConfig, devices } from "@playwright/test";

const BASE_URL = process.env.CORPUS_BASE_URL ?? "http://127.0.0.1:8532";

export default defineConfig({
  testDir: "e2e-corpus",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 120_000,
  expect: { timeout: 20_000 },
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report-corpus" }]],
  use: { baseURL: BASE_URL, trace: "retain-on-failure" },
  projects: [{ name: "corpus", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } }],
});
