# Michigan sentiment source audit — 7 September 2026

The official Surveys of Consumers homepage supports one current snapshot of three index levels and their printed comparisons.
The captured heading is **Final Results for August 2026**. The page does not state this release's publication date or time.
The application preserves that uncertainty and identifies the mutable source by its retrieval timestamp and SHA-256 hash.
This audit establishes the source contract; overall release, packaging and deployment status belongs to the stage handoff.

## Exact printed values

| Printed series | August 2026 final | July 2026 | August 2025 | Published monthly change | Published annual change |
|---|---:|---:|---:|---:|---:|
| Index of Consumer Sentiment | 51.7 | 55.2 | 58.2 | −6.3% | −11.2% |
| Current Economic Conditions | 51.9 | 54.8 | 61.7 | −5.3% | −15.9% |
| Index of Consumer Expectations | 51.5 | 55.4 | 55.9 | −7.0% | −7.9% |

Levels are **index points**; the last two columns are percentage changes, not index-point differences.
The prior-month and prior-year columns belong to this same current snapshot and may contain revisions.
They do not establish unrevised original releases, a historical series, or an earlier estimate of August 2026.
The narrative's comparison with an early-month reading supplies no exact preliminary value; `prior_estimate` remains null.
Nearby inflation expectations of 4.0% and 3.3% are different measures and are excluded from these three indices.

## Publication, reference month and vintage

- The homepage was retrieved at **2026-09-07T21:53:55.610094Z**, HTTP 200, 7,135 bytes.
- HTTP Last-Modified was **Mon, 07 Sep 2026 13:58:02 GMT**. It remains server-update metadata, not publication evidence.
- The **September 11, 2026, 10am ET** notice belongs to the next preliminary September release. It cannot date or time August's final results.
- The official release-date history lists August 14 preliminary and August 28 final. Those are scheduled dates; they do not authenticate an actual publication timestamp. Its August 6 update stamp is also separate metadata.
- The narrative describes interviews completed July 28–August 24. The reference month is **August 2026**, with null exact measurement boundaries; the application does not invent an August 1–31 observation interval.
- The official public archive listed July as its latest final report. The FAQ explains the delayed public archive update; missing August links do not authorize guessed document IDs or an older-page substitution.
- Official revision notes describe historical aggregate-weight corrections and table updates. Comparisons therefore retain their current-snapshot vintage, with no invented preliminary-to-final change.

## Official source evidence

These ordinary public reads used normal backend headers without redirect following or access bypass. Main reads occurred at 21:53:55–56 UTC; supplemental reads at 21:57:46–47 UTC.

| Source | HTTP | Saved artifact | SHA-256 of response bytes |
|---|---:|---|---|
| [Current homepage](https://www.sca.isr.umich.edu/) | 200 | `current.html` | `56709bb32bf123a076e21766942a6b7c7c9c7ddcb43d1c792a2c491a4c0432c4` |
| [Official table index](https://www.sca.isr.umich.edu/tables.html) | 200 | `tables.html` | `d17c715c197b2e7757ecf8df8e25b55bc04c4e63d8f4314a781186ab61069d5c` |
| [Public data index](https://data.sca.isr.umich.edu/) | 200 | `data-index.html` | `0afc508c4ea3e9a21637b89ab01456ae079493941167c5a8f24d5898ed7739e3` |
| [Current sentiment table PDF](https://www.sca.isr.umich.edu/files/tbcics.pdf) | 200 | `current-index-table.pdf` | `b3959fa5e73038fcca7204da38c0e840b10695d79d95d0ef8a2a29ad5a11b4bb` |
| [Official calculation method](https://data.sca.isr.umich.edu/fetchdoc.php?docid=75432) | 200 | `index-method.pdf` | `8c82dc66db20d770c5d583e8324accc24d8a378a8dd2985fb86d3c4fea0f230f` |
| [Release-date history](https://data.sca.isr.umich.edu/fetchdoc.php?docid=75443) | 200 | `release-history.pdf` | `954a67f429b06236ff64e47f67489de9bc283a90957d6874aca2dd080d47d42a` |
| [Revision notes](https://data.sca.isr.umich.edu/fetchdoc.php?docid=80741) | 200 | `revisions.pdf` | `18dd48f063cf63dd431f54a7b4baf3625f176037bd455d39516f604e38c1e8c6` |
| [Official FAQ](https://data.sca.isr.umich.edu/faq.php) | 200 | `faq.html` | `79805973666650c6f246095cd0ca865425ecdab3c095aa7e3bab3c89a089c721` |
| [Current University news story](https://isr.umich.edu/news-events/news-releases/less-buying-power-elevated-inflation-push-down-consumer-views/) | **403** | `current-news.html` | `8563a1093461d73287cf2a11d412b686dfa2706f9b046941c3d5e737e601d091` |

The current table PDF corroborates sentiment's three dates and levels, but does not establish stage or publication time.
The calculation-method PDF describes a **1966 base period**, a sentiment divisor of **6.7558**, and a **2.0** sample-design adjustment.
It does not state the more specific “1966 Q1 = 100”; neither that base nor a seasonal-adjustment designation is added to the homepage readings.
The news artifact contains the ordinary HTTP 403 response, not the article. It is not used to supply a date, clock, value or fallback source.
Supplemental documents support this audit; the production current-page adapter does not fetch them or merge their vintages into the homepage.

## Implemented contract and source bounds

1. Family `michigan_sentiment`, unit `index_points`, basis `index_level`, and explicit `final` or `preliminary` stage. Seasonal adjustment is `unspecified`.
2. Current values, `prior_period`, `prior_year`, `percent_change_from_prior_period` and `percent_change_from_prior_year` stay separate. Missing earlier estimates are not reconstructed.
3. `publication_basis=official_page_snapshot`, `vintage=page_snapshot`, `publication_precision=unknown`, `published_at=null`, and `published_date=null`. Retrieval must be timezone aware; `source_sha256` is required and must match the captured bytes.
4. The shared precision contract permits either an aware timestamp, a date without a time, or neither when unknown. Existing release families retain timestamp requirements. Date-only display preserves the printed calendar day without an Eastern-time day shift.
5. One exact supported page structure, results heading and front table: five rows, six cells per row, explicit month/year header ownership, and three unique series. The prior month must be adjacent, including January rollover; the prior-year month must match. Future results months are rejected.
6. Hidden, withdrawn, duplicate, nested, spanned, ambiguous or qualifying source content is rejected rather than silently skipped. Unsupported page-shape changes produce unavailable readings, not an older or synthetic fallback.
7. One-decimal index and percentage values are retained literally. Printed changes must overlap the interval possible from rounded levels ±0.05; the implementation does not replace them with extra-precision arithmetic. A zero prior level cannot support a percentage calculation.
8. The reader uses only the fixed homepage URL, requires HTTP 200 HTML and strict UTF-8, follows no redirects, and caps the body at 128,000 bytes. It uses 3-second connect/8-second read timeouts and an 8-second elapsed check between streamed chunks; parsing caps the document at 2,000 elements.
9. The source service caches healthy snapshots for 15 minutes and unavailable results for one minute. It returns only the current page; this is not historical or preliminary-to-final coverage, an inflation-expectations feed, or a recurring-date inference.

Production boundaries are `api/services/economic_michigan.py`, `api/economic_release_schemas.py`, the economic-release service/router, and `web/src/features/economic-releases/`.
The calendar shortcut opens these independently identified readings; the future schedule remains separate and retains its own source date/time.
No company corpus mutation, model call, provider purchase or deployment is required by this source adapter.

## Reproduction artifacts

Local evidence lives under **`/tmp/michigan-sentiment-stage22-20260907/`**; temporary-file retention is not guaranteed.
`AUDIT.md` and `observations.json` retain the independent source findings, literal rows, narrative and rounding intervals.
`manifest.json` and `linked-manifest.json` record exact request URLs, statuses, clocks, lengths and hashes; `artifact-hashes.json` covers saved proof files.
The main source files and supplemental PDFs are named above. Per-page text and `current-index-table-page1.png`, `index-method-page1.png`, and `release-history-page9.png` preserve the visual checks.
`independent_probes.py`, `independent-probes-result.json` and `independent-commentary-probes-result.json` retain the source-shape adversarial evidence.
The initial artifact extraction error was repaired from already saved bytes, with no repeated HTTP fetch; the manifest records that distinction.
Final aggregate test, browser and package results are intentionally left to the separately maintained stage handoff.
