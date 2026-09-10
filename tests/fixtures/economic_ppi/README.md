# Official PPI PDF text fixtures

These are full plain-text page extractions from ordinary, publicly accessible BLS PDFs. They are source fixtures, not synthetic economic readings. Tests mutate copies to verify that conflicting or unsupported evidence is withheld.

| Fixture | Official source | PDF SHA-256 | Pages |
|---|---|---|---:|
| july_2026_pages.json | https://www.bls.gov/news.release/pdf/ppi.pdf | 34041c776cd8d463f38e31a2a40640615069b4202833cb2f010f62e4a8c5a70e | 34 |
| january_2026_pages.json | https://www.bls.gov/news.release/archives/ppi_02272026.pdf | 6e3cad5ab151a3768af7f73d3a1b6eb93e5eb3bca62705556ad94fa8dbf0fb82 | 38 |

Both were downloaded on September 7, 2026 and extracted with the existing isolated pypdf worker. The hashes identify the original PDF bytes, not these JSON serializations. The July source's HTML summary was blocked; no HTML bypass was used. Root and an independent reviewer checked the selected table/heading geometry against the actual rendered PDFs.

July is the latest mutable-PDF snapshot captured for this stage. January is a dated offline rollover regression only; the live adapter does not fetch archives or present January as the latest release. Its separate Tables E/F compare former and recalculated seasonal factors using another vintage; those values never substitute for the current main-table priors.

The January shutdown and seasonal-reanalysis sections are preserved in full. The parser supports the observed monthly header/row geometry and known complete headline clauses; materially changed or qualified source structures remain unavailable pending review. No numbers are inferred from charts, the next release notice, HTTP Last-Modified, relative-importance weights or another index basket.
