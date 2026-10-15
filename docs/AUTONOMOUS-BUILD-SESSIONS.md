# Autonomous build sessions

Written 2026-10-14 at the user's request. This file governs how fresh Claude sessions carry the build from phase 0 to phase 11 of [the build phases](BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md).

## The user's instruction (2026-10-14)

> Each session should work to complete 3 phases before creating a handoff for the next session. The agent is free to work autonomously to complete all sessions. Context can be removed for each session.

Clarified the same day:

> Ignore the context window restriction and make the agent complete at least 3 phases in the same session before writing a handoff for the next session.

The user gave a standing authorization: build, test, commit and push on `codex/full-workspace` without asking at each step. It covers the whole session chain below. It does **not** cover the gates listed under "Still needs the user's yes", which AGENTS.md and the global safety rules keep.

This file overrides the "ask first" and "confirm with the user" notes in earlier briefs, including the phase-1 brief:
- Record the decision in the handoff and proceed.
- Installing the official Rust toolchain (rustup or Homebrew), creating working branches, and adding development dependencies are covered.
- Exceptions: the gates below, and any calculation rule that `docs/DECISIONS-v1.2.md` leaves genuinely ambiguous. For an ambiguous rule, record the question in `PENDING-APPROVALS.md` and take the more conservative reading.

## Session map

| Session | Phases | Ends with |
|---|---|---|
| 1 | 0 Baseline and guardrails · 1 Rust calculation core · 2 Rust gateway | `docs/handoffs/SESSION-2-HANDOFF.md` |
| 2 | 3 Terminal UI in the real app · 4 Coverage and sources · 5 Rust parsing, diff and search | `docs/handoffs/SESSION-3-HANDOFF.md` |
| 3 | 6 Tauri desktop and web release · 7 Research workflows · 8 Monitoring and alerts | `docs/handoffs/SESSION-4-HANDOFF.md` |
| 4 | 9 Collaboration and permissions · 10 Evaluation, pricing and launch · 11 Native UI (conditional) | `docs/handoffs/FINAL-REPORT.md` |

## Where to work (sessions open in a fresh git worktree)

The app may create the worktree from `main`, which lacks this branch's work. So the first commands of every session are:

```bash
git fetch origin
git switch -c build/session-<n> origin/codex/full-workspace
```

- Work on `build/session-<n>`.
- After each verified slice, publish with a fast-forward push: `git push origin HEAD:codex/full-workspace` (never force). Also push `build/session-<n>`.
- If the fast-forward is rejected, fetch and rebase onto `origin/codex/full-workspace` (no history rewrites of pushed commits). Retry, or record the conflict as a gate.
- The uncommitted doc changes in the main checkout are not in the worktree. Leave them alone.

## Protocol for every session

1. **Start.**
   - Load the `token-conservation` skill.
   - Read this file, then the previous session's handoff (Session 1 reads the phase-1 brief in the build phases file).
   - Read `AGENTS.md`. Read `docs/DECISIONS-v1.2.md` before touching calculations, persistence or access.
   - Do not re-read old transcripts.
2. **Per phase.**
   - Write the client outcome and acceptance evidence first.
   - Build in small conventional commits ending with the Co-Authored-By line.
   - Push after each verified slice.
   - Record the slice in `docs/goal-progress.json` with status planned, implemented, verified or deployed, then regenerate the checklist.
   - A phase counts as complete only when its exit evidence in the build phases table exists.
   - Implemented with a passing subset is not complete.
3. **Workers.**
   - Heavy reading and implementation go to subagents, always with an explicit `model` and `effort` (`sonnet`/`medium` for scouting, `opus`/`high` for building and review), with one shared brief.
   - The main loop reviews the high-risk hunks itself: money math, auth, data safety, migrations and prompts.
4. **Stuck.**
   - After two attempts on the same issue without new evidence, record what was tried, the cause and the next experiment, then move to the next independent item (AGENTS.md).
   - Correctness defects stay open with their restrictions.
5. **Gates.**
   - When a phase reaches a gate under "Still needs the user's yes", prepare everything up to it.
   - Write the exact request in `docs/handoffs/PENDING-APPROVALS.md`.
   - Send a push notification if available, then continue with the next independent work.
   - The phase is then "complete except gate N", stated plainly.
6. **No context cap (user override, 2026-10-14).**
   - Do not stop or hand off because of context size. For these build sessions, the user explicitly overrides the 300k cap in CLAUDE.md and in the token-conservation skill (Rule 5).
   - A session hands off only after at least its three phases are complete, or complete except a gate or an external dependency.
   - Long sessions get auto-summarized by the harness. After every slice, update `docs/handoffs/SESSION-<n>-PROGRESS.md` with what is done, its evidence and the next step, so a summary loses nothing. Re-read that file after any summary.
   - Keep the main loop lean anyway: heavy reading goes to subagents, which return paths, not file dumps.
7. **End.**
   - Write the next handoff using the template below, then commit and push.
   - Create a one-click chip for the next session (`spawn_task`), using the starting prompt at the bottom of this file with the session number filled in.
   - Then clear this session (`clear_session` with `self`) if the user has allowed it.

## Still needs the user's yes (not covered by the standing authorization)

- **Production changes.** Deploying to production (`fly deploy`, image-tag changes, machine size) or changing Supabase production schema or data.
- **Spending.** Any new paid spend: data providers (estimates, prices), new cloud resources, paid model runs beyond existing budgets, purchases such as a competitor account.
- **Contacting people.** Sending messages or invites to real people, including client outreach for usability sessions.
- **Accounts and access.** Creating accounts or credentials, granting OAuth or provider access, and code-signing certificates.
- **Destructive changes.** Deleting data, force-pushing, rewriting history, or merging to `main`.
- **Other people's work.** Changing or committing the uncommitted doc changes in this branch that were not made by these sessions.

## External dependencies (cannot be completed autonomously)

- **Phase 4:** approved estimates/consensus and price provider access.
- **Phase 6:** Apple and Windows code-signing identities.
- **Phase 10:** representative clients for usability sessions, independent evaluation, and an actual competitor account.

The agent prepares these and marks them blocked. Their absence never turns an untested requirement into a completed one.

## Handoff template (`docs/handoffs/SESSION-<n>-HANDOFF.md`)

1. Phases this session owned, each marked complete, complete except a gate, partial or not started, with evidence links: test logs, reports, commits.
2. What changed (commits, newest first) and what was deployed (expected: nothing without approval).
3. Open defects and their restrictions.
4. Pending approvals (link to `PENDING-APPROVALS.md`).
5. Exact next step for the next session, plus any facts it must not rediscover (file paths, commands, decisions).
6. The goal-progress timestamp the checklist shows.

## Starting prompt (fill in `<n>`)

> Session <n> of the autonomous build. Load the token-conservation skill, then read docs/AUTONOMOUS-BUILD-SESSIONS.md and follow it. Your phases are listed for Session <n> in its session map. Start from docs/handoffs/SESSION-<n>-HANDOFF.md (Session 1: the "Rust phase 1" section of docs/BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md). Work autonomously within the standing authorization and stop only at the listed gates.
