# Production cutover check — October 15, 2026 (UTC)

**Result: the React + FastAPI cutover is live in production.** Checked read-only at 2026-10-15T01:46Z by Session 1 of the autonomous build. Nothing was deployed or changed.

Client outcome: a client opening https://filings-analyst.fly.dev/ gets the React workspace over the FastAPI answer API (decision 10 in [DECISIONS-v1.2](../DECISIONS-v1.2.md)), not the deleted Streamlit shell. Later phases (the Rust gateway in particular) start from this verified state.

## Evidence

| Check | Observed | Meaning |
|---|---|---|
| `GET /` | 200 `text/html`, Vite React `index.html` (`<html lang="en" data-theme="dark">`, title "Filings Analyst") | Homepage is the React workspace |
| `GET /api/health/live` | 200 `{"status":"ok"}` in 0.14 s | FastAPI process is up |
| `GET /api/health/ready` | 200 `ready: true`, code `ready_with_warnings` (database available, migrations current, corpus present; warnings: filing ingestion failures and skipped filings) | Corpus and schema ready; the ingestion warnings are a coverage issue tracked under goal item 3, not a cutover failure |
| `GET /openapi.json` | 200 | FastAPI schema served |
| `GET /_stcore/health` (old Streamlit health path) | 200 `text/html`, 858 bytes, the same React index | SPA fallback; no Streamlit server answers |
| `fly status -a filings-analyst` | Image `filings-analyst:community-pass-20260911-465fa7b`; `app` machine 8ee33da7309308 v68 started, 1/1 checks passing; second `app` machine v67 stopped; both `watcher` machines stopped (`WATCHER_ENABLED=0`) | One app machine serves traffic |
| `fly releases` | v68 complete 2026-10-03 22:10Z; v67 2026-09-09 00:57Z (the recorded cutover release) | Cutover release followed by one later release |
| Image commit | `465fa7b` ("add a community-only second search to the web background card") is an ancestor of `codex/full-workspace` @ 43b8238 | Production code is contained in this branch's history; the branch has later, undeployed commits (including the TTM window repair 61a0e39) |

## Not established by this check

- The cutover measurements in [PRODUCTION.md](../PRODUCTION.md) ("Cutover to the React workspace") are still "to be recorded": idle RSS, start-to-healthy time, time to first `status` event, the three-turn HOOD smoke, and a day of green health checks. Measuring RSS needs `fly ssh`, which issues an SSH credential, so it is left for the user or a gated step.
- Production is behind this branch. Behaviour verified only locally (for example the TTM trailing-window repair) is **not deployed**.
- No answer was generated: that would spend model budget.
