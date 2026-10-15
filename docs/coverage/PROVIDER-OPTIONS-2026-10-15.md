# Provider options: consensus estimates and prices (S4.5 / C5)

Written 2026-10-15 by a research worker. **This is research, not a recommendation to sign or buy anything.** No account was created, no trial requested, nobody contacted. **Every price below must be re-checked on the vendor page before purchase**, and every license must be read in the signed contract, not on a marketing page. Status of everything here: **planned research input**, not a verified or deployed capability.

Citation style: `[Sn]` resolves to a URL in "Sources" at the end. "Fetched" means the page was loaded on 2026-10-15 and read through a summarising fetch tool (so exact wording and figures need human re-reading). "Search only" means the figure came from a search-engine summary and the page itself could not be read. "Not published" means I found no public figure.

## 1. Current state in the repo

- Market data is "delayed, display-only context" [S1]. It comes from yfinance, an "unofficial Yahoo Finance client", with 2-minute quote caching [S2].
- Nothing in that path carries a commercial display licence that I could verify. I did not research Yahoo's terms, so that is **unverified**. Ask counsel before paying clients see these quotes.
- There is no consensus-estimates source at all today. Phase 4 needs one for: consensus EPS and revenue by quarter and fiscal year, high/low/count dispersion, revisions over time, a frozen pre-announcement snapshot (earnings surprise), NTM multiples; nice to have: guidance, options-implied move, call transcripts [S3].

## 2. Candidates: what they offer

Needs key: **C** consensus EPS/revenue (quarter and FY); **D** dispersion (high/low/count); **R** revisions over time; **S** point-in-time snapshot (usable as the frozen pre-announcement snapshot); **G** guidance; **O** options-implied move; **T** transcripts; **EOD** adjusted daily prices; **ID** intraday prices.

| # | Provider | Offers (of the needs) | Coverage and history depth | Point-in-time revisions | Delivery |
|---|---|---|---|---|---|
| 1 | LSEG I/B/E/S | C, R, S; D likely but page does not list mean/high/low/count; G "context" claimed in a search snippet only [S4]. No prices | 22,000+ companies, 90+ markets, 18,000+ analysts; US from 1976 [S4] | Yes per page: "point-in-time tracking enables revision analysis" [S4] | Excel, API, web service, SFTP, FTP, cloud, bulk, Snowflake, desktop [S4] |
| 2 | FactSet Estimates + PIT Consensus | C, D (consensus "mean/high/low" not verified), R, S, surprise; Estimates API lists Consensus, Detail, Ratings, Surprise, Segments. No prices | API: 19,000+ companies, 90+ countries, since 1999 (search only) [S5]; PIT Consensus: 800+ contributors, from Dec 2009 [S6] | Yes: daily PIT consensus "relative to the local midnight", 3 intraday updates a day [S6] | REST API and SDKs (search only) [S5]; Open:FactSet Marketplace [S6] |
| 3 | S&P Capital IQ Pro / Visible Alpha | C, D, R likely; deep line-item and KPI consensus (avg 156 line items per company) (search only) [S7]. No prices | 7,300+ companies, 200+ contributors, 170+ industries (search only) [S7] | **Not verified** | Web platform, Excel add-in, API, feeds, cloud (search only) [S7]. Visible Alpha joined Capital IQ Pro 2025-03-25 [S7] |
| 4 | Zacks (direct data) | C, D (mean, high, low, std dev, broker count), R (broker-level prior vs new estimate), surprises, sales estimates. No prices | 16,000+ active and inactive US/Canada equities; consensus from 1978 (annual) and 1982 (quarterly); sales estimates from Jan 2000 [S8] | Revisions: yes, broker-level history; PIT replay by observation date is plausible but **not verified** [S8] | Raw history files and updates; XML/JSON API (search only) [S8] |
| 5 | Intrinio (Zacks EPS inside) | C EPS only (revenue consensus not verified; EBITDA consensus product exists [S9]), revisions, surprises; **EOD and real-time prices on every plan** | EPS estimates 20+ years, "over 5,000 US and Canadian listed companies" [S10][S11]; EOD prices 50+ years, split/dividend adjusted [S12] | Revision tracking claimed [S11]; true PIT snapshots **not verified** | REST API and SDKs [S10] |
| 6 | Financial Modeling Prep (FMP) | "Analyst forecasts", transcripts (premium), 1-minute intraday, EOD (search only) [S13]. Dispersion, revisions, PIT **not verified** | Not verified | **Not verified** | REST API, bulk on higher tiers (search only) [S13] |
| 7 | Massive (formerly Polygon.io) + Benzinga | Prices: EOD, ID. Benzinga endpoints: earnings (EPS and revenue actuals, estimates, surprise), corporate guidance with min/max, consensus *ratings* [S14]. No EPS/revenue consensus dispersion or PIT found | US stocks, 100% ticker coverage; plan history 2/5/10/20+ years [S15]; Benzinga: 9,000+ US tickers, 13+ years of ratings history [S14] | **Not verified** | REST, WebSocket, flat files (search only) [S16] |
| 8 | EODHD (EOD Historical Data) | EOD, ID (intraday from 2004), fundamentals and "analyst estimates" flags on the two higher plans [S17]. Dispersion, revisions not verified | 30+ years prices; US fundamentals from 1985 [S17] | **Not verified** | REST API [S17] |
| 9 | Finnhub | Prices and "Estimates" advertised [S18]; contents of estimates not verified | Not verified | **Not verified** | REST, WebSocket [S18] |
| 10 | Tiingo | EOD "Composite" and IEX intraday; fundamentals add-on; **no estimates found** [S19] | 30+ years history; fundamentals 15+ years on Power [S19] | n/a | REST, WebSocket [S19] |
| 11 | Databento | Prices only: OHLCV 1s/1m/1h/1d and tick data; **no estimates** [S20] | Standard: 16+ years L0, 1 year L1; Plus and Unlimited: 16+ years L1 [S20] | n/a | Live and historical API, files [S20] |
| 12 | Quartr | T (live transcripts, call audio, filings, slides), 65 markets [S21]. Estimates not offered on that page | ~13,000 companies, 65 markets (search only) [S21]; S&P 500 completeness **not verified** | n/a | API [S21] |

Also checked and set aside: **Alpha Vantage** lists real-time US market and options data "for personal use" and tells commercial applications to contact them [S22], so it is not a display-rights candidate. **Nasdaq Data Link** carries a Zacks estimates database, but its page did not load (JavaScript), so it is **unverified** and omitted.

## 3. Candidates: licensing, published prices, limits (all seen 2026-10-15)

| # | Provider | Display or redistribution to third-party paying users | Published price (seen 2026-10-15) | Notable limits and conditions |
|---|---|---|---|---|
| 1 | LSEG I/B/E/S | Not published; "talk to us" [S4] | **Not published / sales quote** [S4] | Contract only |
| 2 | FactSet | Not published [S5][S6] | **Not published / sales quote** | Contract only |
| 3 | S&P CIQ Pro / Visible Alpha | Not published [S7] | **Not published / sales quote** | Contract only |
| 4 | Zacks | Not published; page lists a contact for licensing [S8] | **Not published / sales quote** [S8] | Contract only |
| 5 | Intrinio | Startup and Enterprise: display in your app allowed; Individual: "No redistribution or display"; self-service plans bar resale or raw-data redistribution [S12][S23] | Individual $150/mo; Startup $333/mo for 6 months, $666/mo for the next 6, then $999/mo, quarterly billing, "Commercial Use and Display Rights"; Enterprise $1,250+/mo; EPS Estimates and Surprises are Enterprise-only, price not published separately [S12]. Extra history is a separate one-time payment [S11] | Exchange-controlled data may need extra agreements, approvals, usage reporting, fees [S23]. Attribution, caching, termination not covered on the licensing page [S23]. Page says estimates are on a GAAP basis (via summary): verify against street-adjusted EPS [S11] |
| 6 | FMP | "Display or redistribution... requires a specific data display and license agreement" (search only) [S13] | Free $0 (250 calls/day); Starter $22, Premium $59, Ultimate $149 per month, billed annually (search only) [S13]. Build and Enterprise: not published. Official pricing page returned 403 | 300 / 750 / 3,000 calls per minute on Starter / Premium / Ultimate (search only) [S13] |
| 7 | Massive + Benzinga | Individual plans marked non-pro only; Business "No Exchange Fees or Approvals", but redistribution and display terms not published [S15][S24] | Basic $0 (EOD, 2 yrs, 5 calls/min); Starter $29 (15-min delayed, 5 yrs); Developer $79 (15-min delayed, 10 yrs); Advanced $199 (real-time, 20+ yrs); **Business $2,499/mo**; Nasdaq Basic add-on $1,999/mo with extra exchange fees; Enterprise custom [S15][S24]. Benzinga data needs "partnership access", price not shown [S14] | Rebrand from Polygon.io effective 2025-10-30 [S25]. Starter to Advanced are not for business display |
| 8 | EODHD | No commercial display or redistribution terms found on the pricing page [S17] | Historian $19.99, Active Trader $29.99, Equity Analyst $59.99, All-in-One $99.99 per month [S17] | 100,000 calls/day, 1,000 requests/min; estimates only on two top plans [S17] |
| 9 | Finnhub | Free plan personal and non-commercial; paid plan needed once monetised or redistributing (third-party site) [S26] | Official page showed no prices [S18]. Third-party calculator: All-In-One $3,500/mo billed annually [S26]. Search snippets disagreed ($50 starter, $1,000 all-in-one), so **unverified** | 60 calls/min free; 900 market-data and 300 fundamentals calls/min on All-In-One [S26] |
| 10 | Tiingo | Power and $50 Internal Commercial plans are internal use only, no display or sharing; redistribution via sales [S19] | Starter $0; Power $30/mo or $300/yr; Internal Commercial $50/mo or $499/yr; redistribution not published [S19] | Power: 10,000 requests/hour, 100,000/day, 40 GB/month [S19] |
| 11 | Databento | "Most datasets can be redistributed internally or externally after 24 hours"; Plus lists "External distribution" and "Delayed distribution" [S20] | Standard $199/mo; Plus $1,750/mo, annual contract; Unlimited $4,500/mo, annual contract [S20]. An older blog post cites $825/mo for an exchange subset with "unlimited commercial use and distribution"; plan names differ from the pricing page, so **re-verify** [S27] | Exchange fees and display-versus-non-display rules not specified on the page [S20] |
| 12 | Quartr | Not published [S21] | **Not published / sales quote** [S21] | Enterprise and bundle options only [S21] |

## 4. Which candidates fit which tier

Assessment against the stated needs, using only what is verified above. Gaps are named, not smoothed over.

| Tier | Prices (EOD, intraday, adjusted history) | Consensus estimates | Verdict on fit |
|---|---|---|---|
| **Prototype / demo**: cheapest legitimate display rights | **Intrinio Startup** (#5) is the only plan with a published price *and* explicit display language, and it includes adjusted EOD history and real-time pricing [S12]. Massive Starter to Advanced and Tiingo Power are individual or internal-use only [S15][S19] | **No candidate has both a published price and confirmed third-party display for consensus.** Cheapest routes need quotes: Intrinio Enterprise (from $1,250+/mo; whether the estimates feed is included or extra is not published) [S12], FMP display agreement [S13], Massive Business at $2,499 plus Benzinga for earnings and guidance [S13][S14][S24] | Prices can be licensed cheaply. Estimates cannot be priced from public pages; the prototype either waits for a quote or ships filing-derived figures only, clearly labelled |
| **Professional launch** | Intrinio Startup or Enterprise; Massive Business; Databento Plus or Unlimited for redistributable history (confirm terms) | Intrinio Enterprise (Zacks EPS, 20+ years) [S11]; Zacks direct (consensus plus broker revisions plus sales estimates) [S8]; FMP Enterprise (unverified depth) | Zacks-based routes cover C, D, R and surprises. PIT replay, revenue consensus and GAAP-versus-adjusted EPS basis must be proven in a sample before commitment |
| **Institutional** | Databento Unlimited or an exchange-licensed vendor; contract-only | LSEG I/B/E/S (US from 1976, point-in-time) [S4]; FactSet Estimates + PIT Consensus (from Dec 2009) [S5][S6]; S&P Capital IQ Pro / Visible Alpha (line-item depth) [S7] | Only these three advertise point-in-time history of a kind hedge funds recognise. All are sales quotes with enterprise terms; redistribution to our end clients is the clause most likely to be expensive or refused |
| **Transcripts (any tier)** | n/a | Quartr [S21] | Sales quote only. Our corpus already holds 8-K and filing text; transcripts are not in the 10-K/10-Q/8-K set |
| **Options-implied move** | Not verified for any candidate in this research | n/a | Needs a separate options-data check (Massive options plans and Databento options were not examined) |

## 5. The approval request (for a human to decide)

**Not a recommendation to sign.** These are decisions I am asking you to make; nothing proceeds without a clear yes. Costs are published figures only; "quote" means no public figure exists.

| Decision | Option | Monthly cost (published) | What it unlocks in the product | Status |
|---|---|---|---|---|
| **D1: no-spend step** | Authorise a named person to request written quotes and draft contract terms from Zacks, Intrinio (Enterprise with Zacks EPS), Massive (Business plus Benzinga), FMP (display agreement) | $0 | Real price for the estimates path; decides whether C5 can close | Needs your yes |
| **D2: prices only** | Intrinio **Startup** [S12] | $333 for 6 months, then $666 for 6 months, then $999, billed quarterly | Replaces unofficial Yahoo quotes with licensed adjusted history and quotes for paying clients; feeds NTM-multiple price inputs. Does **not** unlock consensus, surprise, revisions | Needs your yes and a contract read |
| **D3: estimates, professional** | Intrinio **Enterprise** (Zacks EPS Estimates) or Zacks direct | Intrinio Enterprise from $1,250+ (estimates feed priced separately or included: not published); Zacks direct: quote | Consensus EPS, revisions, surprise history; the frozen pre-announcement snapshot (if PIT proves out); NTM multiples with D2 prices; calendar and earnings surprise views | Blocked until D1 quotes arrive |
| **D4: alternative** | Massive **Business** [S24] plus Benzinga [S14] | $2,499 plus Benzinga add-on quote | Prices with no exchange fees, plus earnings actuals vs estimates and company guidance; does not give dispersion or revisions on the evidence found | Needs your yes |
| **D5: institutional** | LSEG I/B/E/S, FactSet PIT Consensus, S&P/Visible Alpha | Quote | Hedge-fund-grade PIT revision history and surprise | Not before D1 to D3 results |

**Contract checklist (every item, per provider, in writing):**
1. **Redistribution and display** to third-party paying users (hedge funds, advisors, individuals); professional versus non-professional user classes; any per-user or exchange fees [S23].
2. **Caching and storage**: may we store history and the frozen pre-announcement snapshot in our own database, for how long, and what happens to it at termination.
3. **Derived-data rights**: computed surprise, NTM multiples, charts, exports, and use inside LLM prompts and generated answers (the product's answer pipeline is filing-grounded; market data is display-only today [S1]).
4. **Attribution**: required wording, placement, and any delay disclosure.
5. **Termination**: notice, fee lock-in and escalators (Intrinio's price steps up after 6 and 12 months [S12]; Databento Plus and Unlimited need annual contracts [S20]), data deletion duties, survival of derived data.
6. **Point-in-time proof**: a sample showing the consensus as of the day before an earnings date, matching a known past event.
7. **Basis of EPS**: GAAP versus adjusted, and revenue consensus availability, quarter and FY, for a 20-company sample (the `eval/benchmark_tasks_v1.jsonl` issuers).
8. **Coverage and symbology**: all ~500 S&P members, share-class tickers, fiscal-period mapping to our proven fiscal identity.

## 6. Not verified (open items)

- Official FMP page (HTTP 403) and Finnhub page (prices not rendered): figures are search-engine or third-party and may be wrong [S13][S26].
- FactSet Estimates API page, S&P Visible Alpha marketplace page, Quartr coverage numbers: fetch returned only a title or no figures; details come from search summaries [S5][S7][S21].
- Whether any candidate other than FactSet and LSEG offers true point-in-time revisions; revenue consensus at Intrinio, FMP, EODHD, Finnhub.
- Intrinio "GAAP basis" statement for EPS estimates came through a summarising fetch; re-read the page [S11].
- EODHD, FMP, Finnhub display terms; Massive Business redistribution terms; Databento display fees; options-implied-move data at any vendor.
- Yahoo/yfinance terms for the current quote source (not researched).

## Sources

- [S1] repo `docs/DECISIONS-v1.2.md`, line 207 ("Market data remains delayed, display-only context")
- [S2] repo `api/services/market.py`, module docstring
- [S3] repo `docs/coverage/PHASE-4-SPEC.md`, C5 and S4.5
- [S4] https://www.lseg.com/en/data-catalogue/company-data/ibes-estimates/broker-estimates
- [S5] https://developer.factset.com/api-catalog/factset-estimates-api (search summary only)
- [S6] https://insight.factset.com/resources/at-a-glance-factset-estimates-point-in-time-consensus
- [S7] https://press.spglobal.com/2025-03-25-S-P-Global-Market-Intelligence-Launches-Visible-Alpha-on-S-P-Capital-IQ-Pro-Platform and https://marketplace.spglobal.com/en/datasets/visible-alpha-estimates-(1714423281) (search summaries only)
- [S8] https://www.zackspro.com/historical.asp
- [S9] https://intrinio.com/products/ebitda-consensus-estimates (title seen in search only)
- [S10] https://docs.intrinio.com/documentation/python/get_zacks_eps_estimates_v2
- [S11] https://intrinio.com/products/eps-estimates
- [S12] https://intrinio.com/pricing
- [S13] https://site.financialmodelingprep.com/de/pricing-plans (search summary; direct fetch of the English page returned 403)
- [S14] https://www.massive.com/blog/build-a-real-time-financial-news-and-analyst-intelligence-dashboard-with-massive-benzinga
- [S15] https://massive.com/pricing
- [S16] https://apis.io/providers/polygon/ (search summary only)
- [S17] https://eodhd.com/pricing
- [S18] https://finnhub.io/pricing
- [S19] https://www.tiingo.com/about/pricing
- [S20] https://databento.com/pricing
- [S21] https://quartr.com/pricing/api
- [S22] https://www.alphavantage.co/premium/
- [S23] https://help.intrinio.com/licensing-data-usage-requirements
- [S24] https://massive.com/business
- [S25] https://fisd.net/polygon-io-is-now-massive (search summary; another result said the rebrand completed in early 2026, so the date is only approximate)
- [S26] https://apicostcalc.com/finnhub.html (third-party site, not the vendor)
- [S27] https://databento.com/blog/us-stocks (undated blog)
