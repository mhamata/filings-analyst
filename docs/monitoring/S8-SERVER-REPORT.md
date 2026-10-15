# S8 server report: monitoring and alerts (phase 8, server side)

Started 2026-10-15 by the phase 8 server builder on `build/session-3`. Spec: [PHASE-8-SPEC](PHASE-8-SPEC.md). This report states what is planned, implemented, verified and deployed separately. Nothing here was deployed or run against production.

## 1. Findings before building

### Guidance: `guidance_disclosure`, not `guidance_changed`

No cited, period-tagged guidance values exist anywhere in the code or corpus:

| Source checked | What it holds |
|---|---|
| `pr_facts` (sql/001:80, sql/003:35-46) and its extractor `fa/tier2.py` (prompt at 30-50) | Reported results only. The extraction prompt asks for "reported financial facts", restricted to `fa.facts.METRICS`, with the release's own period wording. There is no forward-period or range field. |
| `fa/earnings.py`, `fa/peer_earnings.py` | No mention of guidance. |
| GUID window, `web/src/terminal/windows/GUID.tsx` lines 1-25 | Full-text search for "guidance" in 8-K Exhibit 99 passages. It states that no source extracts guidance ranges, midpoints or outcomes. |
| `api/services/calendar_announcements.py` | A regex for postponed or rescheduled earnings dates, not guidance values. |

Decision, per the spec's scope limit: the rule kind is **`guidance_disclosure`**. It fires on an 8-K or 8-K/A that lists Item 2.02 or 7.01. Every event's body and explanation say the filing "may contain guidance; the guidance itself was not compared". **Open work:** change detection for guidance needs a cited guidance extractor, with a range, midpoint, period and source span. That is a new extraction slice; it is not built here.

### `figure_revised`: corpus facts are stored per accession

`facts` (sql/001:61-77) keeps one row per `(cik, taxonomy, concept, unit, start_date, end_date, accession)`. It is loaded from SEC companyfacts by `fa.facts.load_companyfacts` (called from `fa/ingest.py:452`). Every filing that tagged a value for a period keeps its own row, with `form` and `filed`. A revision is therefore observable directly: a later accession's value for the same concept, unit and period differs from the latest earlier-filed value.

- The facts table has no load timestamp, so the live cursor is `facts.id` (a bigserial assigned at insert). The first run starts at the corpus's current maximum id, so history is never reported as new.
- The S4.9 rule decides which 8-K rows are the issuer's own restatements. `fa.facts.issuer_restatement_ids` admits them, and only admitted 8-K rows are compared, on both sides. Proxy statements and other forms are excluded.
- Concepts compared by default are every us-gaap concept that a metric (`fa.facts.METRICS`) or a statement line (`fa.statements.LINE_ITEMS`, with fallbacks) reads: 125 concepts, so a revision is one the product would show. A rule may name its own list (up to 40). The first version used the metric concepts only, and the M3 replay showed it missed COHR's recast. COHR's recast corrects `DepreciationAndAmortization`, which is a statement line but not a metric.
- Values are compared as exact numerics. No percentage is derived. Both filed values and both accessions are given.

### Live feed format (2 + 1 SEC requests, 2026-10-15 17:32 UTC)

The live format was checked with `EdgarClient`, the `SEC_USER_AGENT` from the main checkout's `.env`, and `CACHE_DIR` set to a scratch directory. Three requests were made in total.

1. `GET /cgi-bin/browse-edgar?action=getcurrent&type=8-K&count=100&output=atom` returned 100 entries: 98 `8-K` and 2 `8-K/A`, so the type filter is a prefix match. All roles were `(Filer)`. A filing with co-registrants appears once per filer (0001193125-26-422595 appears for GM Financial Trust 2026-4 and for AFS SenSub). The 100 entries covered about 20 hours. A sample entry:
   ```xml
   <title>8-K - WESTAMERICA BANCORPORATION (0000311094) (Filer)</title>
   <link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/311094/000117184326006660/0001171843-26-006660-index.htm"/>
   <summary type="html"> &lt;b&gt;Filed:&lt;/b&gt; 2026-10-15 &lt;b&gt;AccNo:&lt;/b&gt; 0001171843-26-006660 &lt;b&gt;Size:&lt;/b&gt; 713 KB
   &lt;br&gt;Item 2.02: Results of Operations and Financial Condition
   &lt;br&gt;Item 9.01: Financial Statements and Exhibits </summary>
   <updated>2026-10-15T13:27:28-04:00</updated>
   <category scheme="https://www.sec.gov/" label="form type" term="8-K"/>
   <id>urn:tag:sec.gov,2008:accession-number=0001171843-26-006660</id>
   ```
2. `type=10-K` returned 19 entries (16 `10-K`, 2 `10-K/A`, 1 `10-KT`) covering 2026-10-09 to 2026-10-15. The feed holds only a few days.
3. `data.sec.gov/submissions/CIK0000311094.json` gave `acceptanceDateTime` `2026-10-15T17:27:28.000Z` for the same accession, with items `2.02,9.01`. The feed's `<updated>` time (13:27:28-04:00) is therefore the SEC acceptance time, and the submissions `Z` value is true UTC.

Design consequences:
- Discovery makes one feed request per form prefix (8-K, 10-Q, 10-K), so 3 requests per 60 s poll for all filers.
- Items are taken only from `Item N.NN` lines in the summary, so the `Size:` text is never read as an item.
- Co-registrant CIKs are merged into `discovered_filings.ciks`.
- The submissions sweep reads `submissions/CIK##########.json` directly with a 60 s TTL. `EdgarClient.submissions` caches for an hour, which would defeat a 15-minute sweep. It records only filings from the last 3 days, so adding a rule never floods the ledger with history.
- A DTD in the response is refused, which keeps entity expansion out because `defusedxml` is not installed.

### Gateway

`rust/fa-gateway/src/cache.rs` caches only an explicit allowlist of 7 GET routes (`CachedRoute::ALL`: quote, filings feed, company filings, calendar, reported earnings, economic releases, economic mentions). `/api/alerts/**` and `/api/status` are not in it, so they are never edge-cached. **The gateway was left unchanged.** `/api/status` sets its own `Cache-Control: public, max-age=30` for browsers and any CDN.
