# Source-backed earnings meaning defects — September 8, 2026

**The four findings below are now repaired and verified locally in checkpoint 38.**
The [earnings verification record](EARNINGS-MEANING-VERIFICATION-2026-09-08.md)
records the final source, browser, version and export evidence, plus the separate
peer-attribution issue that remains open. The observations below preserve the
original diagnosis after coverage commit `8313043`; they describe that earlier
state. No investment conclusion, client grade or deployment is claimed.

| Case | Actual retained behavior | Source-supported acceptance need |
|---|---|---|
| Ford year-over-year net income | Current consolidated `ProfitLoss` USD 2,551m is compared with prior parent `NetIncomeLoss` USD 471m, producing 441.613588%. | Preserve and name earnings scope on both inputs. The original prior consolidated amount is USD 473m, with an explicit 471m parent + 2m noncontrolling bridge. A comparable consolidated calculation would be 439.323467%. Any selector repair must retain complete source identity and reject unsupported scope alignment. |
| Gold.com cash conversion | Consolidated quarterly CFO USD 235,000 divided by parent earnings USD 59,487,000 yields 0.003950442953922706×, with no scope qualification in the ratio definition/formula. | Make the denominator's actual basis visible and qualify or withhold unsupported interpretation. Original consolidated earnings are USD 64,037,000; do not silently replace the established net-income measure or infer common-stockholder earnings. |
| Gold.com loss-to-profit headline | Generic “Net income”, $0.1B and +796.1% obscure parent earnings moving from −USD 8.546m to +USD 59.487m. EPS likewise moves from −0.36 to +2.09. | Preserve source attribution and explicitly explain loss-to-profit movement and its prior base. Correct absolute-negative-base arithmetic does not by itself make the ordinary growth label understandable. |
| Small nonzero values | Financials displays Gold.com's cash ratio as 0.00×, while Company Metrics preserves 0.00395×. The headline rounds USD 59.487m to $0.1B. | Retain useful magnitude and distinguish a small nonzero amount from zero, consistently across views and retained evidence. |

## Exact evidence and observation limits

Ford's independently parsed source diagnostic retains ten exact inline occurrences, their nondimensional context XML, table headers, element identifiers, native USD units and source hashes. The current source is Q1 2026 accession `0000037996-26-000086`; the selected prior parent input is in Q2 2025 accession `0000037996-25-000147`. Both originals print the prior consolidated 473m. [Diagnostic](/tmp/goal-stage37-gold-independent/ford-scope-diagnostic.json) and [independent review](/tmp/goal-stage37-gold-independent/REVIEW.md).

Gold.com is CIK 1591588; its annual source retains the A-Mark name. The [frozen source pack](GOLD-SOURCE-PACK-2026-09-08.md) and [prospective institutional task](GOLD-CLIENT-TASK-2026-09-08.md) are unchanged. Independent preparation passed 279 checks, including all nine source hashes, three core literal identities, 36 inline observations, 14 exact source anchors and 21 Decimal calculation nodes. This verifies the bounded source preparation, not the complete historical research task.

The actual Gold.com adapter diagnostic at **08:32:29.952534 UTC** used 35 SELECT queries in one loopback, repeatable-read snapshot. No HTTP/provider call, ingestion, bootstrap, database write or source change occurred. Six current/prior comparisons and all 33 populated historical value/duration/unit/source-graph comparisons agree with the frozen pack. Eleven operating-income cells remain unavailable. Historical business comparability is still unassessed.

The current CFO graph retains both nine-month 153.030m and six-month 152.795m inputs; the prior graph retains 85.381m and −17.458m. Their differences are 0.235m and 102.839m. The original income statement separately prints consolidated, noncontrolling and parent amounts. Parent earnings are not established as a common-stockholder numerator; the EPS note retains its two-class and participating-security definitions.

Actual frontend formatting functions were evaluated on those adapter results. **No Gold.com browser journey or model answer was run.** [Adapter and formatting diagnosis](/tmp/goal-stage37-gold-product-audit/REPORT.md), [exact comparison evidence](/tmp/goal-stage37-gold-product-audit/comparison-evidence.json), and [planned browser journey](/tmp/goal-stage37-gold-product-audit/browser-diagnosis.md).

## Original implementation acceptance scope

Read current financial decisions and trace the earnings selector, source scope and formula consumers before changing behavior. Preserve existing supported facts and original inputs. Implement explicit scope and loss-to-profit handling with source-backed acceptance cases, then exercise the repaired Gold.com/Ford financials, source inspection, saved investigation and export journey on desktop and phone. Unavailable or incompatible comparisons must not become zero or cause every supported observation to be discarded.

Keep the complete eight-quarter/three-annual task, independent usefulness grade, actual client participation, manual timing, 100-task benchmark and competitive evaluation open. HPE's separately prepared recovery still awaits the exact capped approval; it does not prevent this local correctness work.
