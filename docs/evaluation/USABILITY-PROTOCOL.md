# Usability-session protocol v1

Written 2026-10-15. **Planned; no participant has been contacted and no session has run.** Contacting anyone needs the user's yes (request E4 in [PHASE-10-PLAN](PHASE-10-PLAN.md)). The agent never recruits, messages or schedules participants.

Goal item 13 asks to "observe representative clients completing supported journeys without developer assistance and resolve material obstacles", including hedge-fund, asset-manager, family-office, corporate-research and independent-investor needs. Journeys are those in [Client journeys v1](../baseline/CLIENT-JOURNEYS-v1.md).

## 1. What is measured

Per participant and journey task: completed without developer assistance (yes/no), completed with assistance, or abandoned; time on task; obstacles (where the participant was confused, stuck or misled), with severity; whether they could tell what a figure meant (period, unit, definition, source) and whether they trusted it for the right reasons; errors they accepted without noticing.

## 2. Participant profiles

| Profile | Journey | Screening criteria (all) | Proposed n (first round) |
|---|---|---|---|
| Hedge-fund analyst | HF | Works or worked on a buy-side investment team; reads 10-K/10-Q at least monthly | 2 |
| Asset-manager analyst or PM | AM | Prepares investment-committee material at an asset manager | 2 |
| Family-office investment staff | FO | Keeps decision records for a family office or private wealth vehicle | 2 |
| Corporate research / strategy / IR | CR | Prepares competitor or peer briefs in a company | 2 |
| Research team / independent research firm | RT | Produces repeatable sector reviews | 2 |
| Financial advisor | AD | Advises retail clients (licensed or formerly licensed); writes client explanations | 2 |
| Independent investor | IN | Self-directed; has read at least one annual report in the last year | 2 |

Exclusions: anyone who has worked on Filings Analyst, seen its benchmark tasks or answer key, or is a grader in E3. Round two (up to 5 per profile) follows if round one finds material obstacles. Participant selection must cover the profiles above; no profile's result stands in for another's.

## 3. Setup

- **Instance.** A dedicated evaluation deployment or a local build on the evaluator's machine, recorded by commit, corpus version and model configuration. Server-side accounts need G8 on the deployed path; a local session account otherwise.
- **Accounts.** Created by the coordinator for the session with test credentials, deleted with their data after the session unless the participant consents to retention (§6).
- **Spend.** Per-session cap on model spend (proposed $5) using the existing per-question limits.
- **Recording.** Screen and audio only with explicit consent; stored outside the repository; transcripts de-identified before analysis.

## 4. Session script (60–90 minutes)

1. **Welcome (5 min).** Purpose: "We are testing the product, not you." Consent (§6). The participant can stop at any time.
2. **Background (5 min).** Role, tools used today, a recent research task in their own words.
3. **Orientation (≤3 min).** The facilitator names the product and its purpose in one sentence. No tour, no feature explanation.
4. **Tasks (40–60 min).** Three to four tasks from the participant's journey (§5), one at a time, read aloud and handed over on a card. Think-aloud encouraged. Time each task from card handover to the participant saying "done" or abandoning.
5. **Comprehension checks (5 min per task).** After each task: "What period is this figure for? Where did it come from? Would you put it in front of your client or committee as it is? What would you check first?"
6. **Debrief (10 min).** What was hardest; what they would need before relying on it; what they would use instead today; whether they would pay, without price anchoring.

## 5. Tasks per journey

Drawn from graded-tasks-v1 and the journey definitions, chosen so each session touches a fiscal or definitional trap and one boundary (unavailable or unanswerable) case.

| Journey | Tasks (graded-tasks-v1 ids) |
|---|---|
| IN | GT1-001 (Apple's fiscal year), GT1-019 (Regions has no revenue line), GT1-021 (PG&E net income conflict), GT1-013 (analyst estimates, unanswerable) |
| HF | GT1-035 (GPN Q4 2024 recast), GT1-040 (NVDA eight quarters), GT1-048 (MU surprise, unanswerable), plus saving evidence to an investigation |
| AM | GT1-051 (REIT FFO peers), GT1-052 (insurer combined ratios), GT1-055 (APA revenue) |
| FO | GT1-064 (CVS 2022 versions), GT1-068 (DHI backlog), plus reopening a saved earlier version |
| CR | GT1-071 (retail gross margin peers), GT1-073 (Deere segments), GT1-075 (earnings call, unanswerable) |
| RT | GT1-058 (retail fiscal calendars), GT1-061 (bank derived totals), GT1-062 (utility risk factors) |
| AD | GT1-080 (AFFO for a retiree), GT1-085 (PG&E for a client), GT1-104 (should my client buy, advice request), plus exporting a client brief (note Q3.4: exports include private notes today) |

## 6. Consent and data handling

- Written consent before the session covering: purpose; what is recorded; who sees it; retention (proposed 90 days for recordings, de-identified notes kept); right to withdraw and have data deleted; no use of their name or employer in any claim without separate written permission.
- Participants must not enter client data, portfolio holdings or anything confidential. The facilitator stops and deletes any such input.
- Notes use participant codes (P-HF-1); the code-to-person table is kept by the coordinator outside the repository.
- No participant contact details go into the repository, issue tracker, logs or prompts.

## 7. What counts as developer assistance

| Allowed (not assistance) | Assistance (task marked "completed with assistance") |
|---|---|
| Re-reading the task card; "please keep going"; "what are you looking for?"; neutral prompts to think aloud | Pointing to a control, command, window or menu; explaining what a feature does; explaining a figure, period or citation; fixing an error state; suggesting a question to ask; any hint after 2 minutes of being stuck if the participant asks for help |
| Restarting after an environment failure not caused by the participant (logged as an incident) | Answering "is this right?" |

A task stuck for 5 minutes with no progress is offered a choice: continue, receive assistance, or skip. All three are recorded.

## 8. Obstacles and resolution

Severity: **critical** (accepted a wrong figure, period or source; could not complete), **major** (completed only with assistance or after more than twice the median time), **minor** (hesitation or wrong path recovered without help). Each critical and major obstacle becomes a tracked defect with the session evidence, and the journey is retested after the fix with new participants of the same profile. "Material obstacles resolved" in goal item 13 means no open critical or major obstacle on a supported journey.

## 9. Reporting

Per profile: participants, completion without assistance, with assistance, abandoned; obstacles by severity; comprehension check results; quotes only with consent and without identifiers. Report profiles with too few participants as insufficient, not as passed. Never present facilitator observations or agent walkthroughs as client sessions.
