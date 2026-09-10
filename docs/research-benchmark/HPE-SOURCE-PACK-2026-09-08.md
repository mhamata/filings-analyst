# HPE source pack — September 8, 2026

**Dated update, 07:28 UTC:** the initial observations and preview below remain
frozen. The [section-label defect is now repaired and verified](HPE-PARSER-DEFECT-2026-09-08.md)
in `dbdc635`; root replay preserved all 33 nondefective sections and all 12 filing
body/sidecar pairs. The post-repair read-only preview is 1,142 passages and
362,739 tokens, with execution still unauthorized. Indexed HPE prose remains
unavailable. A separately observed submissions-sidecar retrieval-clock update
occurred after the initial snapshot; its body stayed unchanged. This does not
revise the frozen pack's original metadata or financial observations.

**HPE's financial facts are available locally, but its connected filing research remains blocked by missing indexed text and a reproduced annual-report section-label defect.** This pack prepares one issuer for the [full benchmark](BASELINE-INVENTORY-2026-09-08.md); it does not accept the client task, run ingestion, or complete the 20-issuer population. The [machine-readable pack](HPE-SOURCE-PACK-2026-09-08.json) retains exact identities, complete hashes, source locations, period/source trees, checks and the non-authorized preview. The [client question and rubric](HPE-CLIENT-TASK-2026-09-08.md) use the actual three-filing dependency.

## What was verified

At **2026-09-08 06:58:29 UTC**, direct queries against the configured loopback database ran with `default_transaction_read_only=on`. No application schema/bootstrap helper, publisher refresh, ingestion, retry reset, embedding, generation, paid access, client communication or deployment was invoked. The statement engine ran directly against that read-only connection; these are existing service/core checks, not HTTP or browser acceptance.

- Both company and ticker tables resolve **HPE → CIK 1645590**, Hewlett Packard Enterprise Co, fiscal year end October 31. **HPQ → CIK 47217**, HP Inc., is a different issuer. Cached submissions, companyfacts and all 12 selected filings' inline identities corroborate HPE.
- There are **46 registered HPE filings, 23,212 facts, zero stored documents and zero chunks**. All 46 filings are failed: five 10-K, sixteen 10-Q and twenty-five 8-K. Historical quota errors are not a current provider-access check.
- The exact Reader lookup for the latest quarter and annual filing returns “That indexed filing is not available for this company.” A literal `Juniper` query over HPE chunks returns zero. This is absent indexing, not an absence of disclosure in the cached originals.
- Twelve original periodic filings from FY2023 through Q3 FY2026 have matching URL, successful-response metadata, SHA-256 and inline company/form/fiscal identities. Full text/Item inventories were inspected for the three core dependencies below. The other nine sources have hash/identity checks; their complete narrative and table geometry remain unassessed.
- Six central revenue, operating-income and net-income observations match the **exact nondimensional inline-XBRL contexts**, cached companyfacts and current database rows. Native USD, scale, context dates, element IDs and fact IDs are retained. Eleven literal source anchors have normalized-text hashes and exact Unicode offsets. This does not independently verify every statement cell.

“Verified” here means consistency of these retained local inputs, not a new publisher authentication or freshness check. The latest registered filing is not a proof of complete current SEC discovery. Cached source retrieval times, reporting-period ends and SEC filing dates remain separate; original publication clocks are not established.

## Complete dependency for the bounded question

All three are cached and hash/identity checked, failed at 3/3 attempts, and have no indexed documents/passages.

| Source | Period ended; filed | Required use | SHA-256 |
| --- | --- | --- | --- |
| [Q3 10-Q, `0001645590-26-000080`](https://www.sec.gov/Archives/edgar/data/1645590/000164559026000080/hpe-20260731.htm) | July 31, 2026; September 3, 2026 | Financial statements, MD&A, segment realignment, acquisition timing and explicit risk-source references | `b7b3c51586a132ea9a80a1e0240395eeb64c9584cbd4b0f6b4f376380a7d0bb7` |
| [FY2025 10-K, `0001645590-25-000130`](https://www.sec.gov/Archives/edgar/data/1645590/000164559025000130/hpe-20251031.htm) | October 31, 2025; December 18, 2025 | Annual observations and acquisition/integration risk context | `8188b88b16d1e2194f5b7ab174ae193d878847f776c23517947850eef7a3a04e` |
| [Q2 10-Q, `0001645590-26-000055`](https://www.sec.gov/Archives/edgar/data/1645590/000164559026000055/hpe-20260430.htm) | April 30, 2026; June 2, 2026 | Explicitly incorporated modified cybersecurity risk; six-month operating-cash-flow input | `176f77580fafbfb13cb62f1e15fa0bcf24d7d5b59a59fbd36b4f256386daf7ad` |

The originals were cached September 4 at 07:40:19, 07:40:33 and 07:40:24 UTC respectively; full precision is in JSON. The Q3 risk section expressly refers to **both** the annual and Q2 risks. A two-source answer must disclose that missing third dependency, rather than imply complete risk review. Q2 identifies modified cybersecurity wording; a change in wording alone does not prove a new underlying business incident or increased probability.

Relevant normalized section ranges are Q3 MD&A `[123204,212731)`, Q3 risks `[214729,215238)`, Q2 risks `[213954,225875)`, and annual risks `[89086,228891)`. These are zero-based Unicode code points in the hashed `html_to_text` output, not original HTML byte positions or indexed passage IDs. Full originals remain separately addressable by the URLs and cache hashes above.

## Eight quarterly slots and three annual slots

Amounts below are **USD millions** from the current statement engine. R/O/N are revenue, operating income and net income attributable to HPE; the machine-readable record retains each exact source, duration, filed date and all derivation inputs. Negative values remain losses. CFO is operating cash flow.

| Slot; exact duration | R / O / N | CFO | Observation boundary |
| --- | ---: | ---: | --- |
| Q4 FY2024; Aug 1–Oct 31, 2024 | 8,458 / 693 / 1,366 | 2,030 | Annual-derived Q4; direct revenue observation absent from selected facts |
| Q1 FY2025; Nov 1, 2024–Jan 31, 2025 | 7,854 / 433 / 627 | -390 | Filed quarter; CFO filed quarter |
| Q2 FY2025; Feb 1–Apr 30, 2025 | 7,627 / -1,109 / -1,050 | -461 | Filed quarter; CFO derived from YTD inputs |
| Q3 FY2025; May 1–Jul 31, 2025 | 9,136 / 247 / 305 | 1,305 | Filed quarter; CFO derived from YTD inputs |
| Q4 FY2025; Aug 1–Oct 31, 2025 | 9,679 / -8 / 175 | 2,465 | Annual-derived Q4; direct revenue observation absent from selected facts |
| Q1 FY2026; Nov 1, 2025–Jan 31, 2026 | 9,301 / 470 / 452 | 1,178 | Filed quarter; CFO filed quarter |
| Q2 FY2026; Feb 1–Apr 30, 2026 | 10,678 / 747 / 624 | 1,410 | Filed quarter; CFO derived from YTD inputs |
| Q3 FY2026; May 1–Jul 31, 2026 | 12,213 / 1,393 / 1,540 | 1,641 | Filed quarter; CFO derived from YTD inputs and independently printed in Q3 MD&A |
| FY2023; Nov 1, 2022–Oct 31, 2023 | 29,135 / 2,089 / 2,025 | 4,428 | Filed annual comparison; original FY2023 report also cached |
| FY2024; Nov 1, 2023–Oct 31, 2024 | 30,127 / 2,190 / 2,579 | 4,341 | Filed annual comparison; original FY2024 report also cached |
| FY2025; Nov 1, 2024–Oct 31, 2025 | 34,296 / -437 / 57 | 2,919 | Filed annual |

This is **six directly filed quarterly revenue/operating-income observations plus two derived Q4s**, not eight directly observed quarters. Q4 originals in earnings exhibits remain unassessed. The complete 44 selected metric/period combinations are populated, but the wider three-statement inventory contains **524 non-null and 290 null cells** across 814 slots. Null includes inapplicable or untagged generic line items; it is not zero or proof that the issuer lacks the disclosure. For example, the builder's Gross profit line is untagged although Q3 MD&A prints gross profit. No missing-value fill was performed.

Canonical values often come from later comparative filings. Q4 FY2024 revenue uses FY2024 annual revenue from the FY2025 10-K minus the three quarterly comparisons carried by FY2025 10-Qs. Q4 FY2025 similarly uses later FY2026 quarterly comparisons. All eleven accessions used by the current statement source trees are within the 12-file cache inventory. This is a **current-vintage** view, not an as-known-at-each-historical-quarter backtest. Full historical definition/revision comparability remains unassessed; fiscal labels alone do not establish it.

## Proven parser defect and recovery boundary

The [minimal reproduction](HPE-PARSER-DEFECT-2026-09-08.md) shows the current annual parser assigning the table-of-contents tail and Forward-Looking Statements to Item 16. This is a material source-location defect, not an inaccessible publisher. The original is intact; no source or section was deleted. Root has queued a bounded parser repair before indexing.

The refreshed latest-two preview contains 257 + 627 passages and 278,839 embedding input tokens. Including the required Q2 dependency yields **1,146 passages / 364,494 tokens**: Q3 257/84,095; Q2 262/85,655; annual 627/194,744. The [three-source preview](/tmp/goal-stage35-hpe-source-pack/three-source-read-only-preview.json), also embedded in the pack, is `read_only:true` and `execution_authorized:false`. These are local parser/tokenizer counts, not dispatched work, cost estimates or permission to ingest. The changed parser will require a fresh reviewed preview; old manifests must not execute this scope.

**Next action:** repair and verify the incorrect annual section selection while preserving all original text and exact MD&A/risk identities. Then refresh the three-source preview and review its actual access, budget and execution authorization before any recovery. Only after appropriate recovery should the client question run through Search → exact Reader → supported analysis → saved investigation → export on desktop and phone, including a missing-Q2 failure. Report task usefulness and time separately from deterministic checks.

The five existing HPE candidates `PROPOSED-HPE-01` through `05` remain unexecuted; the institutional task is narrowed in the companion rubric without replacing the larger historical requirement. HPE–MSFT comparability, original earnings releases, both calendar journeys, reviewed advisor deliverables, independent grades and manual timing remain unassessed here. The full 100-task/20-issuer and individual/institutional/advisor standards remain open.

## Reproduction and preservation

Read-only inspection: `/tmp/goal-stage35-hpe-source-pack/inspect_hpe.py`; assembly: `assemble_pack.py`; parser reproduction: `reproduce_item16.py`. Their outputs retain the DB snapshot, all built statement/source trees, text/section inventories, previews and code hashes. Fourteen source bodies/metadata pairs (12 filings plus submissions and companyfacts) passed a final unchanged-byte check. The first audit invocation requested `cashflow` rather than the engine's `cash_flow` key; it produced only income and balance. That audit-script typo was corrected before this final three-statement inventory. No product behavior changed.
