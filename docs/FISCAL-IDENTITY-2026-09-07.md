# Source-backed issuer fiscal identities

The successful authorized LULU retry exposed a year-label defect: the app named
the quarter ending August 2, 2026 as Q2 2027, although LULU reports Q2 FY2026.
The annual period ending February 1, 2026 was likewise shown as FY2026 instead
of FY2025. The correction is read-time code and future ingestion behavior; no
stored filing, fact, document, chunk, vector or historical recovery artifact
was rewritten during this correction.

## Exact source evidence

Recovered filing `0001397187-26-000127`, document 11767, is LULU's 10-Q filed
September 3, 2026, reporting August 2, 2026. Its verified cached inline DEI has
year focus 2026, period focus Q2 and the same report end. Its MD&A explicitly
describes fiscal 2026 ending January 31, 2027 and fiscal 2025 ending February 1,
2026. [Original filing](https://www.sec.gov/Archives/edgar/data/1397187/000139718726000127/lulu-20260802.htm).
The exact recovered source SHA-256, verified in the immutable pilot result,
remains `d82ac26825a36d3ad843baa47cfa2b2b68a46fcaeb5e8669dfe17f411645ec6d`.

## Implemented contract

- `fa/fiscal_identity.py` resolves an issuer's exact report ends from consistent
  SEC own-period metadata. Facts must match the filing's accession, CIK and
  report end. Its form and fiscal focus must be compatible. Comparative facts'
  containing-filing `fy`/`fp` are never used as the comparative period's identity.
- A bounded distinct query reads at most 2,001 candidate rows per selected
  issuer. Missing, malformed, conflicting, repeated-name or over-cap identities
  are withheld. There is no ticker-specific year adjustment or extrapolation
  from an issuer's current fiscal closing month.
- Live statements, calculations, citations, Console trends and Calendar
  financial context share that identity. Missing identity produces an exact
  date label. Dates, period keys, financial arithmetic and filed source
  selection remain separate from fiscal naming.
- Explicit fiscal questions are scoped deterministically even if the analyzer
  omits the year. Final fact selection and verification preserve the requested
  quarter/year and recheck exact ends after calendar-frame selection. Dates
  cannot excuse contradictory FY names. Historical single-company fiscal
  reports are bounded to the requested source-backed period.
- Dated Changes questions retain scoped retrieval instead of substituting the
  latest filing pair. Historical peer reports retain scoped prose retrieval;
  the latest-quarter peer report format is not relabeled as a historical report.
  Multi-year cross-company numeric comparisons explicitly require one fiscal
  period at a time. Multiple named issuer quarters preserve each requested
  quarter when selecting individual facts.
- Table columns preserve their own dates and duration basis. An explicit printed
  Q/FY header can prove its printed label without inventing an exact date.
  Comparative years, instant dates and six/nine-month columns cannot borrow a
  neighboring column's date or become single-quarter facts.
- Retrieved legacy embedding headers are corrected in memory from verified
  identity, or stripped of an unverified FY suffix. Original header provenance
  and exact quoted body/span remain intact; stored vectors are unchanged.
- Future headers use matching, unambiguous inline DEI from the exact supplied
  source HTML, bound to issuer, report end, document type and context. Ingest,
  recovery planner and executor share the helper and strict source decoding.
  A fiscal-header implementation hash invalidates stale recovery previews.

Legacy geometric helpers remain for synthetic fixtures and offline callers
that explicitly omit identity maps. Actual live entry points provide maps,
including an explicit empty map when nothing is proved.

## Real corpus and screen verification

Implementation commits: `9609acf` (shared identities and statements/Console/
Calendar), `de1430f` (question verification and source table columns), and
`df0b9f2` (future source-bound ingestion headers). Final validation passed
**3,101 backend tests**, with 11 integration-marked tests excluded, all 165
golden-ID checks, Python compilation and dependency checks. Independent reviews
covered source binding, comparative dates, contradictory labels and final
comparison selection. The new exact fiscal tests use supplied fixtures and
fake providers; they do not generate paid model answers.

Read-only checks on September 7, 2026 established:

| Issuer | Latest exact end | Source-backed name | Identity anchors |
|---|---|---|---|
| LULU | 2026-08-02 | Q2 FY2026 | 21 |
| NVDA | 2026-07-26 | Q2 FY2027 | 20 |
| AAPL | 2026-06-27 | Q3 FY2026 | 20 |
| MSFT | 2026-06-30 | FY2026 / derived Q4 FY2026 | 20 |

The isolated identity queries completed in 36–85 ms locally. Full live Financials
reads plus identity checks took 147–325 ms in the recorded run; these are local
observations, not latency guarantees. The four issuers retain populated TTM
calculations (11, 13, 15 and 14 respectively).

All **581 LULU statement cells**, including their complete numeric, date,
source, formula and derivation fields, compare equal to the pre-correction API
snapshot. Period display labels are corrected. Direct deterministic fact lookup
returns **2,415,631,000 USD** for Q2 FY2026, ending August 2, 2026, from accession
`0001397187-26-000127`; the wrong Q2 FY2027 lookup returns no fact. No generated
answer or paid acceptance query was used.

The real :8533 screen displays Q2 2026, Q1 2026 and Q4 2025 in Financials.
Clicking the latest Revenue cell opens evidence for the recovered accession,
May 4–August 2, 2026. The question counter remains zero. Demo :8532 and the
prototype :8590 were preserved. Local detailed evidence is retained at
`/tmp/fiscal-live-verification.json` and the corresponding LULU API snapshots.

## Limits and follow-through

Where fiscal identity is absent or conflicting, filed date-based values remain
available but some fiscal-label-dependent TTM, YoY, streak or annual-spine
outputs can be unavailable. This is deliberate withholding, not estimated
identity. Unsupported printed date transforms also retain date-only headers.

No migration, broad recovery, reembedding, Tier 2 extraction, model generation,
production deployment or additional paid provider call was run for this fix.
The earlier successful single-filing retry and its original failed attempt
remain separate immutable records. A future recovery run needs a fresh manifest
and preview because its contextual header contract has changed.

The full-workspace goal remains active. The next coverage slice is the bounded
official Employment Situation source audit recorded in the prior handoff, plus
remaining prototype acceptance work. The previous Docker image and full UI/
browser suite results predate these server changes; do not present them as
current packaged verification.
