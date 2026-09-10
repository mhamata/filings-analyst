# PPI source audit — 7 September 2026

The official, publicly linked current PDF supplies four exact Producer Price Index readings and two monthly priors.
The captured release is **July 2026**, USDL **26-1380**; its printed embargo is **Thursday, August 13, 2026, 8:30am ET**.
This audit records the source evidence and bounded contract. It does not declare final parser, package or deployment acceptance.

## Exact readings and comparison vintage

| Exact series | Commodity code | July 2026 | Change and adjustment basis | June 2026 monthly prior |
|---|---|---:|---|---:|
| Final demand | FD 4 | 0.0% | Month over month, seasonally adjusted | −0.1% |
| Final demand | FD 4 | 4.7% | Twelve months, not seasonally adjusted | Not supplied |
| Final demand less foods, energy, and trade services | FD 49116 | 0.4% | Month over month, seasonally adjusted | 0.1% |
| Final demand less foods, energy, and trade services | FD 49116 | 4.7% | Twelve months, not seasonally adjusted | Not supplied |

The page 1 narrative and Table 1 on pages 13–14 corroborate these four readings and both monthly priors.
The June comparisons belong to the retrieved July release snapshot; they are not the originally published June vintage.
No annual prior, original unrevised monthly prior, or earlier estimate of July is supplied by the selected source columns.
The four readings are percentage changes, not index levels, percentage-point differences or annualized monthly rates.

## Source identity and access evidence

The [official latest-release index](https://www.bls.gov/ppi/news-release/) and [table of contents](https://www.bls.gov/news.release/ppi.toc.htm) identify the current PDF and summary routes.
The successful request used ordinary public access to that linked PDF; no access bypass or constructed archive identifier was required.

| Source | HTTP / size | Retrieval, UTC | SHA-256 of saved response bytes |
|---|---|---|---|
| [Current PDF](https://www.bls.gov/news.release/pdf/ppi.pdf) | 200 / 1,730,434 bytes | 2026-09-07 22:23:18.522116 | `34041c776cd8d463f38e31a2a40640615069b4202833cb2f010f62e4a8c5a70e` |
| [Current HTML summary](https://www.bls.gov/news.release/ppi.nr0.htm) | 403 / 1,323 bytes | 2026-09-07 22:23:18.624524 | `7a4da06469190479454761de233ff6c235a740ece6baaead692ac75ef2bb9d7d` |
| [Observed January archive PDF](https://www.bls.gov/news.release/archives/ppi_02272026.pdf) | 200 / 1,791,380 bytes | 2026-09-07 22:29:15.926946 | `6e3cad5ab151a3768af7f73d3a1b6eb93e5eb3bca62705556ad94fa8dbf0fb82` |

The current PDF contains 34 pages and 251,079 extracted characters. Saved rendered pages 1, 13, 14, 18, 29 and 30 support the independent visual audit of labels, signs, columns and footnotes.
The HTML artifact contains the blocked response, not a release body; it cannot supply a reading or fallback.
An earlier ordinary request to the same current PDF returned 403 at **18:23:06.182279 UTC**, 1,323 bytes, hash `e449083a6bdcfe31aff8e8a531815372eb05f1e48d9d880ce9bb732296f6165a`.
The later successful PDF supersedes that availability conclusion while preserving the earlier failure evidence in `prior-blocker.json`.
A stale search description called the mutable PDF March; the actual captured document explicitly identifies July 2026.

## Dates, column ownership and series meaning

- The printed embargo converts to **2026-08-13T12:30:00Z**. HTTP Last-Modified **Thu, 13 Aug 2026 11:04:53 GMT** is separate server metadata.
- The reference is **July 2026**, `reference_period_basis=reference_month`; exact daily measurement boundaries remain null.
- The September 10 next-release notice belongs to a future release. It cannot replace the current publication date or clock.
- Table 1's broad title mentions seasonal adjustment, but its annual column explicitly identifies **unadjusted** July 2025–July 2026 change. Each column keeps its own basis.
- Relative importance is a weight, not inflation. FD 49104, “less foods and energy” alone, prints **0.2% monthly / 4.2% annual** and cannot replace FD 49116.
- Final demand includes goods, services and construction; it is not a finished-goods or intermediate-input series. Avoid the ambiguous shorthand “core PPI.”
- The foods footnote excludes prepared food and beverages for immediate consumption; trade services measure wholesale and retail margins. Preserve the exact exclusion wording.

## Table 3 corroboration and revision limits

| Seasonally adjusted index | Base | May 2026 | June 2026 | July 2026 | Printed June / July changes corroborated |
|---|---|---:|---:|---:|---|
| FD 4 | November 2009 = 100 | 156.783 | 156.607 | 156.563 | −0.1% / 0.0% |
| FD 49116 | August 2013 = 100, printed `08/13` | 142.256 | 142.410 | 142.909 | 0.1% / 0.4% |

Table 3 on pages 29–30 supplies only seasonally adjusted levels. Use their rounding intervals for consistency checks, then retain Table 1's printed percentages.
The headline's rounded 0.0% does not require identical underlying June and July levels. Different series bases must not be compared or mistaken for reference months.
Table 3 cannot establish unadjusted annual comparisons; charts are not exact numeric inputs.
Table 1 footnote 2 on page 18 permits respondent revisions for four months and seasonal revisions for up to five years. April–July carry preliminary markers.
These markers qualify the data vintage; they do not establish a separate preliminary-release timestamp or an earlier July estimate.
The narrative refers to Table A, but the captured current PDF has no Table A block. Do not require an obsolete table label or borrow a similarly named archive table.

The January archive is a separate **38-page** source used to assess year rollover and additional qualifications, not a substitute latest release.
Its shutdown notice says January price requests were delayed, with a normal response rate and no methodological modification; the separately rescheduled February release does not date January's results.
Its seasonal-reanalysis notice distinguishes **Tables E/F**, calculated from data through December 2025, from the main January tables' later revision vintage.
Former/recalculated 2025 changes in those supplemental tables must not become current-snapshot priors or be merged into July.

## Bounded application contract

1. Family `ppi`, four unique percent readings with exact series identities, monthly `mom`/SA and annual `yoy`/NSA; only the two supported monthly `prior_period` values are populated.
2. `monthly_release`, `official_release`, `release_snapshot`, aware printed publication and retrieval timestamps, the fixed current PDF URL, and a matching required `source_sha256` preserve identity. Preliminary/revision qualifications remain visible notes.
3. Bind complete table headers, row codes and labels, repeated month/year headers, units and footnotes. Ambiguous, duplicate, contradictory or unsupported latest source content must be unavailable, not an older or synthetic substitution.
4. The shared PDF reader permits only fixed source URLs, HTTP 200 PDF content and no redirects. Current bounds are 2,000,000 bytes, 45 pages, 400,000 extracted characters and an 18-second isolated worker timeout.
5. Network reads use 3-second connect/6-second read timeouts with a 10-second streamed-download elapsed check. The current and January saved PDFs fit those bounds; this does not promise every future release layout will fit.
6. This slice reads one mutable current PDF. Its link may later show another release; the view's timestamp and hash identify the captured bytes. It does not provide a historical PPI feed, consensus, inferred annual priors or broad commodity coverage.

## Reproduction evidence

Local artifacts are in **`/tmp/ppi-stage23-20260907/`**; temporary-file retention is not guaranteed.
`AUDIT.md` and `independent-observations.json` record the independent literal/visual findings before parser implementation.
`manifest.json`, `january-manifest.json` and `prior-blocker.json` preserve exact access results and hashes; saved current PDF, blocked HTML and January PDF hashes were rechecked against these manifests.
`plain-pages.json`, `plain.txt`, `bounded-current.json`, `bounded-january2026.json` and the numbered page PNGs preserve extracted and rendered evidence.
Final parser, aggregate test, browser and package acceptance belongs to the separately maintained stage handoff.
