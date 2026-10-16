// Live-data evidence for the market windows (Markets chain M1-M4), outside
// the CI suite. Serves the built app in APP_MODE=live on :8541 with a
// database URL that points nowhere (no database is read or written) and the
// app's own configured SEC_USER_AGENT, then screenshots the Macro page.
//
//   cd web && npm run build && npx playwright test -c playwright.live-shot.config.ts
//
// SEC_USER_AGENT comes from the environment, else from LIVE_SHOT_ENV_FILE
// (default ../.env); it is never printed. Screenshots go to LIVE_SHOT_OUT
// (default ../docs/handoffs/markets-m1).
import { existsSync, readFileSync } from "node:fs";

import { defineConfig, devices } from "@playwright/test";

const envFile = process.env.LIVE_SHOT_ENV_FILE ?? "../.env";
const fromFile = existsSync(envFile) ? /^SEC_USER_AGENT=(.*)$/m.exec(readFileSync(envFile, "utf8"))?.[1] : undefined;
const agent = (process.env.SEC_USER_AGENT ?? fromFile ?? "").replace(/^["']|["']$/g, "");
const python = process.env.PYTHON ?? `${process.cwd()}/../.venv/bin/python`;

export default defineConfig({
  testDir: "e2e-live-shot", workers: 1, timeout: 120_000, reporter: [["line"]],
  use: { baseURL: "http://127.0.0.1:8541" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } }],
  webServer: {
    command: `"${python}" -m uvicorn api.main:app --host 127.0.0.1 --port 8541`,
    cwd: "..",
    env: { APP_MODE: "live", WEB_ENRICH: "0", ALLOW_PUBLIC_INGEST: "0", WATCHER_ENABLED: "0",
      SEC_USER_AGENT: agent, DATABASE_URL: "postgresql://127.0.0.1:1/unavailable" },
    url: "http://127.0.0.1:8541/api/health/live", reuseExistingServer: false, timeout: 60_000, stdout: "ignore", stderr: "ignore",
  },
});
