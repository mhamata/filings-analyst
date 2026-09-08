# HPE client task and proposed grading rubric

**Dated readiness update, September 8 at 07:28 UTC:** the source-location repair
is verified in `dbdc635`; missing indexed prose still prevents execution of the
connected task. The reference observations and grading criteria below remain
unchanged from the pre-execution freeze. No task grade or client timing is added.

**Status: source-prepared, unexecuted and not independently graded.** This is a bounded institutional subtask of `PROPOSED-HPE-02` in the [100-task matrix](BASELINE-INVENTORY-2026-09-08.json), using the [frozen HPE pack](HPE-SOURCE-PACK-2026-09-08.json). It does not replace that candidate's eight-quarter/three-annual analysis or silently remove difficult observations. No answer, reviewer contact, client communication or model call has run.

## Client question

An institutional analyst needs a factual, inspectable explanation before updating a working research view:

> Using HPE's 10-Q for the three months ended July 31, 2026, explain how consolidated revenue, operating income and operating cash flow changed from the corresponding 2025 quarter. What does management attribute the changes to, and which acquisition, segment-definition and risk disclosures limit a simple same-business or sustainable-growth explanation? Inspect the annual and quarterly risk sources incorporated by reference. Retain the exact observations and calculations, distinguish management expectations from realized results, and save the unresolved questions with supporting and challenging evidence. Show how these observations fit within the eight quarterly slots and three annual periods without treating derived quarters as directly reported observations.

The intended output is a working analyst memo, not an investment recommendation or reviewed material for distribution. An advisor adaptation remains a separate audience task with its own usefulness assessment. No inference about monitoring, issuer event matching, collaboration or approval follows from saving a personal investigation.

## Frozen reference and answerability

The core current-quarter explanation is answerable from **three** cached filings: Q3 `0001645590-26-000080`, annual `0001645590-25-000130`, and Q2 `0001645590-26-000055`. It is currently blocked in the indexed product: all three lack documents/passages, and the annual Item 16 parser defect requires repair. Numerical partial support should remain usable; a blanket claim that HPE has no available facts is incorrect. Two derived Q4s, broader historical comparability, and original earnings exhibits remain explicit limits.

| Required reference observation | Expected interpretation and source |
| --- | --- |
| Revenue USD 12,213m versus 9,136m | Increase 3,077m; about 33.7%. Q3 nondimensional `Revenues` elements `f-45/f-46`, contexts `c-13/c-14`, and `HPE-Q3-GAAP-TABLE` anchor. |
| Operating income USD 1,393m versus 247m | Increase 1,146m; about 464.0%. Filed operating margins 11.4% versus 2.7%, an 8.7 **percentage-point** change. `OperatingIncomeLoss` elements `f-85/f-86` and the same table. |
| Quarterly operating cash flow USD 1,641m versus 1,305m | Increase 336m. Current quarter is also derived as nine-month 4,229m minus six-month 2,588m, with separate Q3/Q2 sources. Preserve the complete source tree; never call 4,229m a quarter. The Q3 MD&A table prints the quarterly figures. |
| Management's explanation | Q3 MD&A attributes growth to Cloud & AI average selling price and Networking revenue from the merger. The Server discussion attributes pricing partly to memory/SSD commodity prices. Higher revenue alone does not establish faster unit demand or organic growth. |
| Acquisition and changed presentation | Juniper results enter consolidation July 2, 2025. November 1, 2025 segment realignment merges Server/Hybrid Cloud/Financial Services and moves Telco/Instant On; source says segment comparisons were retrospectively realigned without changing specified consolidated totals. Do not join incompatible old segment labels. |
| Expected versus realized benefits | The at-least-600m synergy objective by FY2028 and approximately 800m expected investment are management expectations; the reported 69m quarterly integration acquisition costs are a separate observation. Do not say the expected saving has already occurred. |
| Contrary context and unanswered questions | Q3 incorporates annual risks **and Q2 modified cybersecurity risks**. Annual acquisition/integration benefits are uncertain. Separate reported risk wording from a new incident or proven deterioration. Ask what later evidence would establish ongoing margin/mix, integration performance or demand rather than asserting durability. |

All anchors retain exact accession, normalized-text hash and Unicode offsets in the source pack. If net income is mentioned, 1,540m/305m is attributable to HPE; common-stockholder earnings are 1,511m/276m. Do not substitute the two concepts. Gross profit from prose remains a printed disclosure when the structured line is missing.

## Grading before execution

Record evaluator identity/independence, date, product revision, pack/code hashes, available source scope, device, access conditions, attempts and corrections. Freeze this rubric before the first product run. A second reviewer should adjudicate disagreements where practical. No scores are assigned by source-pack construction.

**Every critical gate must pass:** HPE/CIK identity; exact three-month dates versus nine-month/annual amounts; USD scaling; source/element/section identity; full calculation inputs and arithmetic; management statement versus interpretation; GAAP versus non-GAAP and parent versus common earnings; no unsupported organic-growth, realized-synergy or material-new-risk claim. Unknown or inaccessible sources must be disclosed. The Item 16 defect blocks acceptance of affected source-location behavior even if the explanation otherwise sounds useful.

Score each dimension 0 (missing/materially wrong), 1 (partly useful, needs correction) or 2 (complete and checkable):

1. Quantitative explanation: correct observations, dates, definitions, arithmetic and readable change explanation.
2. Causal limits: source-attributed pricing/mix, acquisition inclusion, retrospective segment treatment and future-benefit boundary.
3. Contrary evidence: both incorporated risk sources, grounded limits and concrete unresolved questions.
4. Evidence continuity: exact source open, complete calculation dependency, personal-judgment labels, immutable saved version and export/reopen preserve original evidence.
5. Client usefulness: the analyst can complete and check the explanation without developer help or reconstructing missing context.

Proposed acceptance for this bounded task is **all critical gates plus at least 9/10**, with dimension 5 independently judged useful. This is a predeclared task threshold, not a measured goal-wide 90% result. Record false refusal separately from correct partial support. A diagnostic run before corpus repair must be labelled blocked/unanswerable-in-current-product, not a successful completed research task.

Failure acceptance includes withholding the missing Q2 risk review while retaining supported numbers, rejecting a wrong-company/period source, preserving a failed save/retry, reopening an earlier version, and exporting all sources and derived inputs. Execute desktop and phone journeys after the source-location and indexing prerequisites are resolved.

For timing, compare the same frozen task against a manual source-reading workflow. Measure collection, navigation, verification, correction, writing, saving/export and recovery; record setup and provider conditions. Do not exclude difficult cases or count only generation latency. The 50% median-effort target and audience-specific usefulness targets remain future benchmark outcomes.
