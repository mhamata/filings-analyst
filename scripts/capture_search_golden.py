"""Postgres lexical-search truth for the tantivy shadow index (slice 5.9, R8).

Read-only against the local corpus database (every connection is opened with
``default_transaction_read_only=on``). Modes:

    export     chunks of the 20 benchmark issuers as JSONL (the index input)
               plus a random sample of stored ``tsv`` values (analyzer check)
    fixture    small analyzer and tsquery fixture from Postgres itself
               -> tests/golden/search/analyzer-v1.json (Rust unit tests)
    capture    the query set run through the app's own LexicalFilingRetriever
               -> tests/golden/search/postgres-lexical-v1.json
    check      re-run fixture and capture in memory and compare them with the
               committed goldens (score-tie order ignored); writes nothing
    time-pg    warm latency of the same retriever over the captured queries
    evaluate   recall@10 / MRR / filter equality of a fa-search result file

Scope: only the 20 benchmark issuers (CORPUS_TICKERS of
scripts/capture_calc_golden.py). Every query carries a CIK filter inside that
set, so Postgres and the index see the same candidate chunks.

    python scripts/capture_search_golden.py export --out DIR
    python scripts/capture_search_golden.py fixture
    python scripts/capture_search_golden.py capture
    python scripts/capture_search_golden.py check
    python scripts/capture_search_golden.py time-pg --out DIR/pg-latency.json
    python scripts/capture_search_golden.py evaluate --results DIR/tantivy.jsonl \
        --chunks DIR/chunks.jsonl --pg-latency DIR/pg-latency.json --out DIR/eval.json
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# Read-only for every libpq connection this process opens, including the
# app's own pool used by LexicalFilingRetriever.
os.environ["PGOPTIONS"] = (os.environ.get("PGOPTIONS", "") + " -c default_transaction_read_only=on").strip()

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

GOLDEN = ROOT / "tests/golden/search/postgres-lexical-v1.json"
FIXTURE = ROOT / "tests/golden/search/analyzer-v1.json"
EVAL_FIXTURES = ROOT / "eval/analysis_fixtures.jsonl"
FORMAT = "fa-search-golden-v1"
K = 30

# The 20 benchmark issuers (scripts/capture_calc_golden.py CORPUS_TICKERS).
CORPUS_TICKERS = ("AAPL", "AMZN", "F", "GOLD", "GOOGL", "GS", "HOOD", "META", "MSFT", "MU",
                  "NVDA", "TSLA", "LULU", "HPE", "LOW", "HD", "JNJ", "JPM", "XOM", "DHI")

# Each query: (class, query text, tickers or None for all 20, forms, sections).
# Date-range queries add (from, to): Postgres gets the accessions the app would
# resolve for that window; the index gets a native filing_date range.
QUERIES: list[tuple] = [
    # company-specific terms, ticker scoped
    ("company_term", "iPhone", ["AAPL"], None, None),
    ("company_term", "App Store commissions", ["AAPL"], None, None),
    ("company_term", "Vision Pro", ["AAPL"], None, None),
    ("company_term", "Digital Markets Act", ["AAPL"], ["10-K"], None),
    ("company_term", "AWS", ["AMZN"], None, None),
    ("company_term", "Project Kuiper", ["AMZN"], None, None),
    ("company_term", "fulfillment network", ["AMZN"], ["10-K"], None),
    ("company_term", "Ford Pro", ["F"], None, None),
    ("company_term", "Model e", ["F"], ["10-Q"], None),
    ("company_term", "F-150 Lightning", ["F"], None, None),
    ("company_term", "Pueblo Viejo", ["GOLD"], None, None),
    ("company_term", "Loulo-Gounkoto", ["GOLD"], None, None),
    ("company_term", "all-in sustaining costs", ["GOLD"], None, None),
    ("company_term", "Waymo", ["GOOGL"], None, None),
    ("company_term", "traffic acquisition costs", ["GOOGL"], ["10-Q"], None),
    ("company_term", "YouTube Shorts", ["GOOGL"], None, None),
    ("company_term", "Marcus", ["GS"], None, None),
    ("company_term", "Asset & Wealth Management", ["GS"], ["10-K"], None),
    ("company_term", "Robinhood Gold", ["HOOD"], None, None),
    ("company_term", "payment for order flow", ["HOOD"], None, None),
    ("company_term", "Bitstamp", ["HOOD"], None, None),
    ("company_term", "Reality Labs", ["META"], ["10-Q"], None),
    ("company_term", "Family of Apps", ["META"], None, None),
    ("company_term", "Llama", ["META"], None, None),
    ("company_term", "Activision Blizzard", ["MSFT"], None, None),
    ("company_term", "Copilot", ["MSFT"], None, None),
    ("company_term", "HBM", ["MU"], None, None),
    ("company_term", "NAND", ["MU"], ["10-K"], None),
    ("company_term", "Blackwell", ["NVDA"], None, None),
    ("company_term", "CUDA", ["NVDA"], None, None),
    ("company_term", "Cybertruck", ["TSLA"], None, None),
    ("company_term", "Megapack", ["TSLA"], None, None),
    ("company_term", "China Mainland", ["LULU"], None, None),
    ("company_term", "GreenLake", ["HPE"], None, None),
    ("company_term", "Pro customers", ["LOW"], None, None),
    ("company_term", "SRS Distribution", ["HD"], None, None),
    ("company_term", "talc", ["JNJ"], None, None),
    ("company_term", "First Republic", ["JPM"], None, None),
    ("company_term", "Guyana", ["XOM"], None, None),
    ("company_term", "Forestar", ["DHI"], None, None),
    # risk factor and MD&A phrases, section scoped
    ("risk_mdna", "supply chain disruption", None, None, ["1A", "PII-1A"]),
    ("risk_mdna", "foreign currency exchange rates", None, ["10-K"], ["7A"]),
    ("risk_mdna", "goodwill impairment", None, None, ["7", "PI-2"]),
    ("risk_mdna", "cybersecurity incident", None, None, ["1C"]),
    ("risk_mdna", "interest rate risk", None, None, ["7A"]),
    ("risk_mdna", "liquidity and capital resources", ["AAPL"], None, ["7", "PI-2"]),
    ("risk_mdna", "critical accounting estimates", None, ["10-K"], ["7"]),
    ("risk_mdna", "material weakness internal control", None, None, ["9A"]),
    ("risk_mdna", "climate change regulation", ["XOM"], None, ["1A"]),
    ("risk_mdna", "export controls China", ["NVDA", "MU"], None, ["1A", "PII-1A"]),
    ("risk_mdna", "labor shortages", ["HD", "LOW"], None, ["1A"]),
    ("risk_mdna", "inflationary pressures", ["LULU", "HD", "LOW"], None, ["7", "PI-2"]),
    ("risk_mdna", "competition", None, None, ["1"]),
    ("risk_mdna", "key personnel retention", None, None, ["1A"]),
    ("risk_mdna", "litigation", ["JNJ"], None, ["3", "PII-1"]),
    ("risk_mdna", "regulatory capital requirements", ["GS", "JPM"], None, ["1A"]),
    ("risk_mdna", "allowance for credit losses", ["GS", "JPM"], None, ["7", "PI-2"]),
    ("risk_mdna", "tariffs", None, None, ["1A", "PII-1A"]),
    ("risk_mdna", "artificial intelligence", None, None, ["1A", "PII-1A"]),
    ("risk_mdna", "share repurchase", None, None, ["5", "PII-2"]),
    ("risk_mdna", "dividends", None, ["10-K"], ["5"]),
    ("risk_mdna", "unrecognized tax benefits", None, None, ["8", "PI-1"]),
    ("risk_mdna", "operating lease liabilities", None, None, ["8", "PI-1"]),
    ("risk_mdna", "segment information", None, None, ["8", "PI-1"]),
    ("risk_mdna", "risk factors have not materially changed", None, ["10-Q"], ["PII-1A"]),
    # numbers, tickers, form names and dotted tokens
    ("numeric", "$1.5 billion", None, None, None),
    ("numeric", "10-K", None, ["8-K"], None),
    ("numeric", "Q2 2026", None, None, None),
    ("numeric", "NVDA", None, None, None),
    ("numeric", "401(k)", None, None, None),
    ("numeric", "3.5%", None, None, None),
    ("numeric", "June 27, 2026", ["AAPL"], None, None),
    ("numeric", "Item 1A", None, ["10-Q"], None),
    ("numeric", "Item 2.02", None, ["8-K"], None),
    ("numeric", "COVID-19", None, None, None),
    ("numeric", "2025", ["GOOGL"], ["10-K"], None),
    ("numeric", "CET1 ratio 15.7%", ["GS", "JPM"], None, None),
    ("numeric", "1,000", None, None, None),
    ("numeric", "0.25", None, None, None),
    ("numeric", "12/31/2025", None, None, None),
    ("numeric", "U.S. GAAP", None, ["8-K"], None),
    ("numeric", "non-GAAP", None, ["8-K"], None),
    ("numeric", "5G", None, None, None),
    ("numeric", "fiscal 2027", ["NVDA"], None, None),
    ("numeric", "www.sec.gov", None, None, None),
    ("numeric", "investor.apple.com", ["AAPL"], None, None),
    ("numeric", "Form 10-K/A", None, None, None),
    # quoted phrases, OR and negation (websearch_to_tsquery syntax)
    ("quoted", '"share repurchase program"', None, None, None),
    ("quoted", '"net interest income"', ["JPM"], None, None),
    ("quoted", '"free cash flow"', None, None, None),
    ("quoted", '"forward-looking statements"', None, ["8-K"], None),
    ("quoted", '"artificial intelligence" risks', None, None, None),
    ("quoted", '"supply chain" -china', None, None, ["1A", "PII-1A"]),
    ("quoted", '"data center" or cloud', ["NVDA", "MSFT"], None, None),
    ("quoted", '"cost of revenue"', None, None, None),
    ("quoted", '"results of operations" inflation', None, None, ["7", "PI-2"]),
    ("quoted", '"Item 1A"', None, ["10-K"], None),
    ("quoted", "tariffs or duties -china", None, None, None),
    ("quoted", '"year-over-year" increase', ["AAPL"], None, None),
    ("quoted", '"Reality Labs" or metaverse', ["META"], None, None),
    ("quoted", '"Full Self-Driving" regulatory', ["TSLA"], None, None),
    ("quoted", '"the"', None, None, None),
    ("quoted", '"in the ordinary course of business"', None, None, ["3", "PII-1"]),
    ("quoted", '"material adverse effect" pandemic', None, None, ["1A"]),
    ("quoted", "-revenue", ["GOLD"], None, ["1C"]),
    ("quoted", '"interest rate" or "exchange rate" -swap', None, None, ["7A"]),
    ("quoted", '"goodwill"', None, ["10-K"], None),
    # natural-language questions (usually thin AND, so the OR top-up runs)
    ("natural", "What are the main risks to the company's supply chain and manufacturing operations?", None, None, None),
    ("natural", "How did the company's gross margin change compared to the prior year and why?", ["AAPL"], None, None),
    ("natural", "What does management say about competition from new entrants in electric vehicles?", ["TSLA"], None, None),
    ("natural", "How much did the company spend on share repurchases during the fiscal year?", ["MSFT"], None, None),
    ("natural", "What legal proceedings relating to talc are disclosed?", ["JNJ"], None, None),
    ("natural", "Which factors drove the increase in net interest income this quarter?", ["JPM"], None, None),
    ("natural", "What is the company's exposure to China and export restrictions on advanced chips?", ["NVDA"], None, None),
    ("natural", "How does the company describe its capital allocation priorities and dividend policy?", ["XOM"], None, None),
    ("natural", "What are the drivers of home sales gross margin and incentives?", ["DHI"], None, None),
    ("natural", "What did the company say about consumer demand and markdowns in the Americas?", ["LULU"], None, None),
    ("natural", "How does the company manage cybersecurity risk and who oversees it?", None, None, ["1C"]),
    ("natural", "What happened with the Juniper Networks acquisition and its regulatory review?", ["HPE"], None, None),
    ("natural", "Describe the risks associated with cryptocurrency trading revenue", ["HOOD"], None, None),
    ("natural", "How are mine closure and rehabilitation obligations estimated?", ["GOLD"], None, None),
    ("natural", "What were the main drivers of Google Cloud revenue growth?", ["GOOGL"], None, None),
    # filing-date windows
    ("date_range", "Services net sales", ["AAPL"], ["10-Q"], None, "2025-01-01", "2025-12-31"),
    ("date_range", "Azure", ["MSFT"], None, None, "2024-07-01", "2025-06-30"),
    ("date_range", "data center", ["NVDA"], ["10-Q"], None, "2025-01-01", "2026-12-31"),
    ("date_range", "deliveries", ["TSLA"], None, None, "2023-01-01", "2023-12-31"),
    ("date_range", "credit card net charge-offs", ["JPM"], ["10-K"], None, "2022-01-01", "2024-12-31"),
    ("date_range", "Reality Labs operating loss", ["META"], None, None, "2024-01-01", "2024-12-31"),
    ("date_range", "AWS segment sales", ["AMZN"], ["8-K"], None, "2025-01-01", "2026-09-30"),
    ("date_range", "Pioneer", ["XOM"], ["10-Q"], None, "2024-01-01", "2025-12-31"),
    ("date_range", "Marcus", ["GS"], None, None, "2021-01-01", "2023-12-31"),
    ("date_range", "SRS", ["HD"], ["10-K"], None, "2024-01-01", "2026-12-31"),
    ("date_range", "Ford Pro EBIT", ["F"], ["10-Q"], None, "2024-01-01", "2024-12-31"),
    ("date_range", "HBM", ["MU"], None, None, "2025-01-01", "2026-12-31"),
    ("date_range", "tariffs", None, None, None, "2025-04-01", "2025-06-30"),
    ("date_range", "recession", None, None, None, "2022-01-01", "2022-12-31"),
    ("date_range", "housing turnover", ["LOW", "HD"], None, None, "2023-01-01", "2025-12-31"),
]

# Analyzer fixture strings (parser token classes seen in filings).
FIXTURE_TEXTS = [
    "Apple's year-over-year 10-K COVID-19 U.S. e.g. $1,234.5 million 3.5% 2024-2025 -5 H200 Q2 1A",
    "www.apple.com investor.apple.com/news x@y.com 8.3.0 1.5e7 café naïve — “quoted” well-known,",
    "non-GAAP Item 7A. 0.25 (12) A.I. co-CEO 3rd S&P 500 AT&T Inc.’s 401(k) 5G 2026-07-26",
    "10-K/A 12-month K-12 non-U.S. mid-2026 H-1B x86-64 U.S.-based end-to-end 1-for-10 and/or",
    "1.2x $10B Q2'26 COVID-19-related 2%-3% approximately 1,000 fiscal 2025. www.sec.gov.",
    "https://www.sec.gov/x.htm iPhone® Ph.D. i.e., U.S.A. e-commerce Wi-Fi re- -- A-1 S-1",
    "abc_def foo/bar/baz v1.2 1.2.3.4 3.5. .5 -1.5 2025.In apple.com x--y a-b-c-d AI-driven",
    "café-bar naïve-ish 1st-quarter self-help fiscal-2026 US$5 €10 5× 10,000,000 C$1.2 #1",
    "100%-owned 3-D B2B 1080p COVID‑19 pre–tax o'brien rock’n’roll Lowe’s it’s F-150 Model 3/Y",
    "1/2 12/31/2025 a.b.c.d.e U.S.$ second-quarter Bedrock Managed Agents generously",
]
FIXTURE_QUERIES = [
    'year-over-year "cost of revenue" or tariffs -china', "Apple's tariffs impact business",
    '"the of"', "or tariffs", "a or b c", "tariffs -", "-tariffs", "tariffs or -china",
    "second-quarter 2026 cash capital expenditures", "Item 1A: risk (factors)",
    '"well-known risk"', "x:y", "it's", "net sales increased June 27, 2026",
    "NVDA commitments and capacity obligations 2026-07-26", '"of the cost"',
    'a "b c" or d e', "1,234 $5.5", "U.S.-based", "-a -b c", 'cats or dogs or "the mice"',
]


def connect():
    import psycopg
    from fa.config import settings
    return psycopg.connect(settings.database_url, autocommit=True,
                           options="-c default_transaction_read_only=on")


def issuer_ciks(conn) -> dict[str, int]:
    rows = conn.execute("select ticker, cik from companies where ticker = any(%s)",
                        [list(CORPUS_TICKERS)]).fetchall()
    found = {ticker: int(cik) for ticker, cik in rows}
    missing = set(CORPUS_TICKERS) - set(found)
    if missing:
        raise SystemExit(f"benchmark issuers missing from companies: {sorted(missing)}")
    return found


# ------------------------------------------------------------------ export --

def cmd_export(args) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    conn = connect()
    ciks = list(issuer_ciks(conn).values())
    count = 0
    with (out / "chunks.jsonl").open("w", encoding="utf-8") as handle:
        cursor = conn.cursor()
        cursor.execute("""select id, document_id, accession, cik, form, filing_date, report_date,
                                 section_label, ordinal, header, content
                          from chunks where cik = any(%s) order by id""", [ciks])
        for row in cursor:
            (chunk_id, document_id, accession, cik, form, filing_date, report_date,
             section_label, ordinal, header, content) = row
            handle.write(json.dumps({
                "id": chunk_id, "document_id": document_id, "accession": accession,
                "cik": cik, "form": form, "filing_date": filing_date.isoformat(),
                "report_date": report_date.isoformat() if report_date else None,
                "section_label": section_label, "ordinal": ordinal,
                "header": header, "content": content,
            }, ensure_ascii=False) + "\n")
            count += 1
    # Stored tsv of a random sample: what the analyzer must reproduce.
    sample = conn.execute("""select id, tsv::text from chunks where cik = any(%s)
                             order by md5(id::text) limit %s""", [ciks, args.tsv_sample]).fetchall()
    with (out / "tsv-sample.jsonl").open("w", encoding="utf-8") as handle:
        for chunk_id, tsv in sample:
            handle.write(json.dumps({"id": chunk_id, "tsv": tsv}, ensure_ascii=False) + "\n")
    print(json.dumps({"chunks": count, "tsv_sample": len(sample), "out": str(out)}))
    return 0


# ----------------------------------------------------------------- fixture --

def fixture_payload(conn) -> dict:
    ciks = list(issuer_ciks(conn).values())
    texts = list(FIXTURE_TEXTS)
    # Real chunk openings (header plus the start of the content), as stored.
    rows = conn.execute("""select left(coalesce(header,'') || ' ' || content, 360)
                           from chunks where cik = any(%s)
                           order by md5('fixture' || id::text) limit 40""", [ciks]).fetchall()
    texts.extend(row[0] for row in rows)
    cases = []
    for text in texts:
        tsv = conn.execute("select to_tsvector('english', %s)::text", [text]).fetchone()[0]
        cases.append({"text": text, "tsvector": tsv})
    queries = []
    for query in FIXTURE_QUERIES + [q[1] for q in QUERIES]:
        web, plain, ored = conn.execute(
            "select websearch_to_tsquery('english', %s)::text, plainto_tsquery('english', %s)::text, "
            "replace(plainto_tsquery('english', %s)::text, '&', '|')::tsquery::text",
            [query, query, query]).fetchone()
        queries.append({"query": query, "websearch": web, "plainto": plain, "or": ored})
    payload = {"format": "fa-search-analyzer-v1",
               "postgres": conn.execute("show server_version").fetchone()[0],
               "config": "english", "generated_by": "scripts/capture_search_golden.py fixture",
               "tsvector_cases": cases, "tsquery_cases": queries}
    return payload


def cmd_fixture(args) -> int:
    payload = fixture_payload(connect())
    cases, queries = payload["tsvector_cases"], payload["tsquery_cases"]
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"tsvector_cases": len(cases), "tsquery_cases": len(queries), "out": str(FIXTURE)}))
    return 0


# ----------------------------------------------------------------- capture --

class _CountingConnection:
    """Wraps the app's pooled connection to see how many rows each statement
    returned, so the AND count and the OR top-up flag are recorded without
    changing the retriever."""

    def __init__(self, inner, log: list):
        self._inner, self._log = inner, log

    def execute(self, sql, params=None):
        cursor = self._inner.execute(sql, params)
        log = self._log

        class _Cursor:
            def fetchall(self_inner):
                rows = cursor.fetchall()
                log.append(("or" if "plainto_tsquery" in sql else "and", len(rows)))
                return rows
        return _Cursor()

    def close(self):
        self._inner.close()


def build_query_set(conn) -> list[dict]:
    from fa import graph

    ticker_cik = issuer_ciks(conn)
    all_ciks = sorted(ticker_cik.values())
    queries: list[dict] = []
    for index, spec in enumerate(QUERIES, start=1):
        klass, text, tickers, forms, sections = spec[:5]
        ciks = sorted(ticker_cik[t] for t in tickers) if tickers else all_ciks
        pg = {"ciks": ciks, "forms": forms, "accessions": None, "section_labels": sections}
        index_filters = dict(pg)
        if klass == "date_range":
            start, end = spec[5], spec[6]
            sql = ("select distinct accession from chunks where cik = any(%s) "
                   "and filing_date between %s and %s")
            params: list = [ciks, start, end]
            if forms:
                sql += " and form = any(%s)"
                params.append(forms)
            pg["accessions"] = sorted(r[0] for r in conn.execute(sql + " order by 1", params).fetchall())
            index_filters = {"ciks": ciks, "forms": forms, "accessions": None,
                             "section_labels": sections,
                             "filing_date_from": start, "filing_date_to": end}
        queries.append({"id": f"q{index:03d}", "class": klass, "query": text,
                        "pg_filters": pg, "index_filters": index_filters})
    # The eval/ narrative questions, on the production retrieval path: the
    # analyzer's search queries plus the question, scoped (sections, forms,
    # resolved filings) and broad (no sections), as eval/retrieval_eval.py does.
    fixtures = [json.loads(line) for line in EVAL_FIXTURES.read_text().splitlines() if line.strip()]
    seen: set[tuple] = set()
    for row_index, record in enumerate(fixtures, start=1):
        analysis, question = record["analysis"], record["question"]
        ciks = sorted(int(c) for c in (analysis.get("ciks") or []))
        if not ciks or not set(ciks) <= set(all_ciks):
            continue
        forms = analysis.get("forms") or None
        sections = analysis.get("target_sections") or None
        resolution = graph._resolve_filing_accessions(analysis)
        accessions = sorted(resolution) if resolution is not None else None
        if resolution is not None and not accessions:
            continue
        texts = list(dict.fromkeys((analysis.get("search_queries") or [])[:2] + [question]))
        for scope in (("scoped", sections), ("broad", None)):
            if scope[0] == "scoped" and not sections:
                continue
            for text_index, text in enumerate(texts):
                key = (text, tuple(ciks), tuple(forms or ()), tuple(accessions or ()) if accessions is not None else None,
                       tuple(scope[1] or ()))
                if key in seen:
                    continue
                seen.add(key)
                filters = {"ciks": ciks, "forms": forms, "accessions": accessions,
                           "section_labels": scope[1]}
                queries.append({"id": f"e{row_index:02d}-{scope[0][0]}{text_index}",
                                "class": f"eval_{scope[0]}", "query": text,
                                "pg_filters": filters, "index_filters": dict(filters),
                                "eval_question": question})
    return queries


def run_pg(query: dict) -> tuple[list, list]:
    from fa import db, retrievers

    filters = query["pg_filters"]
    log: list = []
    original = retrievers.db.connect
    retrievers.db.connect = lambda: _CountingConnection(original(), log)
    try:
        retriever = retrievers.LexicalFilingRetriever(
            k=K, ciks=filters["ciks"], forms=filters["forms"],
            accessions=filters["accessions"], section_labels=filters["section_labels"])
        documents = retriever.invoke(query["query"])
    finally:
        retrievers.db.connect = original
    del db
    return documents, log


def capture_payload(conn) -> dict:
    queries = build_query_set(conn)
    for query in queries:
        documents, log = run_pg(query)
        and_rows = next((n for leg, n in log if leg == "and"), 0)
        query["and_count"] = and_rows
        query["topped_up"] = any(leg == "or" for leg, _ in log)
        query["results"] = [[d.metadata["chunk_id"], round(float(d.metadata["score"]), 9)]
                            for d in documents]
        f = query["pg_filters"]
        where, params = _where(f)
        text = query["query"]
        query["pg_websearch"], query["pg_or"] = conn.execute(
            "select websearch_to_tsquery('english', %s)::text, "
            "replace(plainto_tsquery('english', %s)::text, '&', '|')::tsquery::text",
            [text, text]).fetchone()
        query["pg_and_total"] = conn.execute(
            f"select count(*) from chunks where {where} and tsv @@ websearch_to_tsquery('english', %s)",
            [*params, text]).fetchone()[0]
        query["pg_or_total"] = (conn.execute(
            f"select count(*) from chunks where {where} and "
            "tsv @@ replace(plainto_tsquery('english', %s)::text, '&', '|')::tsquery",
            [*params, text]).fetchone()[0] if query["topped_up"] else None)
    classes: dict[str, int] = {}
    for query in queries:
        classes[query["class"]] = classes.get(query["class"], 0) + 1
    ticker_cik = issuer_ciks(conn)
    payload = {
        "format": FORMAT,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "generated_by": "scripts/capture_search_golden.py capture",
        "postgres": conn.execute("show server_version").fetchone()[0],
        "retriever": "fa.retrievers.LexicalFilingRetriever (k=30, AND then OR top-up below 5 hits)",
        "scope": {"tickers": dict(sorted(ticker_cik.items())),
                  "chunks": conn.execute("select count(*) from chunks where cik = any(%s)",
                                         [list(ticker_cik.values())]).fetchone()[0]},
        "notes": ("results are [chunk_id, ts_rank_cd score] in the order the retriever returned them; "
                  "the first min(and_count, 30) come from the AND query, the rest from the OR top-up. "
                  "Postgres breaks score ties arbitrarily (order by score desc, no tie-breaker)."),
        "classes": classes,
        "queries": queries,
    }
    return payload


def cmd_capture(args) -> int:
    payload = capture_payload(connect())
    queries, classes = payload["queries"], payload["classes"]
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), indent=None)
                      .replace('{"id"', '\n{"id"') + "\n", encoding="utf-8")
    print(json.dumps({"queries": len(queries), "classes": classes, "out": str(GOLDEN)}))
    return 0


def _where(filters: dict) -> tuple[str, list]:
    from fa.retrievers import _filter_clause
    return _filter_clause(filters["ciks"], filters["forms"], filters["accessions"],
                          filters["section_labels"])


# ----------------------------------------------------------------- time-pg --

def cmd_time_pg(args) -> int:
    payload = json.loads(GOLDEN.read_text())
    queries = payload["queries"]
    for query in queries:  # warm-up pass: cache, pool, plans
        run_pg(query)
    timings: dict[str, list[float]] = {q["id"]: [] for q in queries}
    for _ in range(args.repeat):
        for query in queries:
            start = time.perf_counter()
            run_pg(query)
            timings[query["id"]].append((time.perf_counter() - start) * 1000.0)
    Path(args.out).write_text(json.dumps({"repeat": args.repeat, "ms": timings}) + "\n")
    medians = [statistics.median(v) for v in timings.values()]
    print(json.dumps({"queries": len(medians), "p50_ms": round(_pct(medians, 50), 2),
                      "p95_ms": round(_pct(medians, 95), 2)}))
    return 0


def _pct(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return float("nan")
    rank = max(0, math.ceil(pct / 100.0 * len(ordered)) - 1)
    return ordered[rank]


# ---------------------------------------------------------------- evaluate --

def _same(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-6 * max(abs(a), abs(b), 1e-12)


def cmd_evaluate(args) -> int:
    golden = json.loads(GOLDEN.read_text())
    results = {json.loads(line)["id"]: json.loads(line)
               for line in Path(args.results).read_text().splitlines() if line.strip()}
    meta: dict[int, dict] = {}
    with open(args.chunks, encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            meta[row["id"]] = {k: row[k] for k in ("cik", "form", "accession", "section_label", "filing_date")}
    conn = connect()
    per_query = []
    for query in golden["queries"]:
        result = results.get(query["id"])
        if result is None:
            raise SystemExit(f"missing tantivy result for {query['id']}")
        pg_ids = [r[0] for r in query["results"]]
        pg_scores = {r[0]: r[1] for r in query["results"]}
        and_n = min(query["and_count"], K)
        pg_leg = {cid: ("and" if i < and_n else "or") for i, cid in enumerate(pg_ids)}
        t_ids = [h["chunk_id"] for h in result["hits"]]
        t_leg = {h["chunk_id"]: h["leg"] for h in result["hits"]}
        # Filter equality: every index hit must satisfy the Postgres filters,
        # checked against the exported chunk rows, not the index.
        violations = [cid for cid in t_ids if not _passes(meta.get(cid), query)]
        # Postgres scores of the index's top 10 (for tie-aware matching).
        extra = [cid for cid in t_ids[:10] if cid not in pg_scores]
        pg_extra = _pg_scores(conn, query["query"], extra) if extra else {}
        p10, t10 = pg_ids[:10], t_ids[:10]
        strict = len(set(p10) & set(t10))
        # Tie-aware: an index hit outside P10 counts when Postgres gives it the
        # same score (same leg) as a P10 item the index did not return.
        unmatched = [cid for cid in p10 if cid not in t10]
        tied = 0
        for cid in t10:
            if cid in p10:
                continue
            leg = t_leg.get(cid, "and")
            # A hit Postgres ranked 11-30 has its captured score; one outside
            # the Postgres list was scored afresh above.
            if cid in pg_scores and pg_leg[cid] == leg:
                score = pg_scores[cid]
            else:
                score = pg_extra.get(cid, {}).get(leg)
            if score is None:
                continue
            for other in unmatched:
                if pg_leg[other] == leg and _same(pg_scores[other], score):
                    unmatched.remove(other)
                    tied += 1
                    break
        recall = strict / len(p10) if p10 else None
        recall_tie = (strict + tied) / len(p10) if p10 else None
        rr = 0.0
        rr_tie = 0.0
        if pg_ids:
            top = pg_ids[0]
            if top in t_ids:
                rr = 1.0 / (t_ids.index(top) + 1)
            top_score, top_leg = pg_scores[top], pg_leg[top]
            for rank, cid in enumerate(t_ids, start=1):
                score = pg_scores.get(cid) if pg_leg.get(cid) == top_leg else None
                if score is None and cid in pg_extra:
                    score = pg_extra[cid].get(top_leg)
                if score is not None and _same(score, top_score):
                    rr_tie = 1.0 / rank
                    break
        recall30 = (len(set(pg_ids) & set(t_ids)) / len(pg_ids)) if pg_ids else None
        # Score agreement on shared ids (same leg): the ts_rank_cd port check.
        score_pairs = [(pg_scores[h["chunk_id"]], h["score"]) for h in result["hits"]
                       if h["chunk_id"] in pg_scores and pg_leg[h["chunk_id"]] == h["leg"]]
        score_equal = sum(1 for a, b in score_pairs if _same(a, b))
        per_query.append({
            "id": query["id"], "class": query["class"], "query": query["query"],
            "pg_n": len(pg_ids), "t_n": len(t_ids),
            "recall10": recall, "recall10_tie": recall_tie, "rr": rr if pg_ids else None,
            "rr_tie": rr_tie if pg_ids else None, "recall30": recall30,
            "both_empty": not pg_ids and not t_ids,
            "pg_topped_up": query["topped_up"], "t_topped_up": result["topped_up"],
            "pg_and_total": query["pg_and_total"], "t_and_total": result["and_total"],
            "pg_or_total": query["pg_or_total"], "t_or_total": result.get("or_total"),
            "filter_violations": violations,
            "score_pairs": len(score_pairs), "score_equal": score_equal,
            "latency_ms": result.get("latency_ms"),
        })
    summary = _summarize(per_query)
    if args.pg_latency:
        timing = json.loads(Path(args.pg_latency).read_text())["ms"]
        medians = [statistics.median(v) for v in timing.values()]
        summary["pg_latency_ms"] = {"p50": round(_pct(medians, 50), 3), "p95": round(_pct(medians, 95), 3),
                                    "max": round(max(medians), 3), "n": len(medians)}
    t_lat = [q["latency_ms"] for q in per_query if q["latency_ms"] is not None]
    if t_lat:
        summary["tantivy_latency_ms"] = {"p50": round(_pct(t_lat, 50), 3), "p95": round(_pct(t_lat, 95), 3),
                                         "max": round(max(t_lat), 3), "n": len(t_lat)}
    worst = sorted((q for q in per_query if q["recall10"] is not None),
                   key=lambda q: (q["recall10_tie"], q["recall10"], q["rr_tie"]))[:args.worst]
    out = {"summary": summary, "worst": worst, "per_query": per_query}
    Path(args.out).write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(summary, indent=1))
    return 0


def _passes(row: dict | None, query: dict) -> bool:
    if row is None:
        return False
    f = query["pg_filters"]
    if f["ciks"] and row["cik"] not in f["ciks"]:
        return False
    if f["forms"] and row["form"] not in f["forms"]:
        return False
    if f["accessions"] is not None and row["accession"] not in f["accessions"]:
        return False
    if f["section_labels"] and row["section_label"] not in f["section_labels"]:
        return False
    return True


def _pg_scores(conn, text: str, ids: list[int]) -> dict[int, dict]:
    rows = conn.execute(
        """select id,
                  case when tsv @@ websearch_to_tsquery('english', %s)
                       then ts_rank_cd(tsv, websearch_to_tsquery('english', %s), 1) end,
                  case when tsv @@ replace(plainto_tsquery('english', %s)::text, '&', '|')::tsquery
                       then ts_rank_cd(tsv, replace(plainto_tsquery('english', %s)::text, '&', '|')::tsquery, 1) end
           from chunks where id = any(%s)""", [text, text, text, text, ids]).fetchall()
    return {cid: {"and": a, "or": o} for cid, a, o in rows}


def _summarize(per_query: list[dict]) -> dict:
    def block(rows: list[dict]) -> dict:
        scored = [r for r in rows if r["recall10"] is not None]
        mean = lambda key: round(statistics.mean(r[key] for r in scored), 4) if scored else None
        return {
            "queries": len(rows), "with_pg_results": len(scored),
            "both_empty": sum(1 for r in rows if r["both_empty"]),
            "recall@10": mean("recall10"), "recall@10_tie_aware": mean("recall10_tie"),
            "mrr": mean("rr"), "mrr_tie_aware": mean("rr_tie"), "recall@30": mean("recall30"),
            "topup_flag_equal": sum(1 for r in rows if r["pg_topped_up"] == r["t_topped_up"]),
            "and_total_equal": sum(1 for r in rows if r["pg_and_total"] == r["t_and_total"]),
            "or_total_equal": sum(1 for r in rows if r["pg_or_total"] is not None
                                  and r["pg_or_total"] == r["t_or_total"]),
            "or_total_compared": sum(1 for r in rows if r["pg_or_total"] is not None),
            "filter_violations": sum(len(r["filter_violations"]) for r in rows),
            "score_pairs": sum(r["score_pairs"] for r in rows),
            "score_equal": sum(r["score_equal"] for r in rows),
        }
    classes = sorted({r["class"] for r in per_query})
    return {"overall": block(per_query),
            "lexical_set": block([r for r in per_query if not r["class"].startswith("eval_")]),
            "eval_set": block([r for r in per_query if r["class"].startswith("eval_")]),
            "by_class": {c: block([r for r in per_query if r["class"] == c]) for c in classes}}


# ------------------------------------------------------------------- check --

def _tie_groups(results: list) -> list[tuple[float, set]]:
    """Consecutive runs of equal score, as (score, ids)."""
    groups: list[tuple[float, set]] = []
    for chunk_id, score in results:
        if groups and _same(groups[-1][0], score):
            groups[-1][1].add(chunk_id)
        else:
            groups.append((score, {chunk_id}))
    return groups


def _same_results(old: list, new: list, k: int) -> bool:
    """Equal up to Postgres' arbitrary order inside a score tie: the same
    score sequence and the same ids per tie group, except the group cut by
    the k limit, where only its size can be compared."""
    if len(old) != len(new):
        return False
    a, b = _tie_groups(old), _tie_groups(new)
    if len(a) != len(b):
        return False
    for index, ((sa, ia), (sb, ib)) in enumerate(zip(a, b)):
        if not _same(sa, sb) or len(ia) != len(ib):
            return False
        cut = index == len(a) - 1 and len(old) == k
        if not cut and ia != ib:
            return False
    return True


def cmd_check(args) -> int:
    """Re-captures both goldens from the database and compares them with the
    committed files without writing anything. Exit 1 on any difference."""
    conn = connect()
    problems: list[str] = []
    fixture_old = json.loads(FIXTURE.read_text())
    fixture_new = fixture_payload(conn)
    for key in ("tsvector_cases", "tsquery_cases"):
        if fixture_old[key] != fixture_new[key]:
            changed = sum(1 for x, y in zip(fixture_old[key], fixture_new[key]) if x != y)
            problems.append(f"analyzer {key}: {changed} cases differ "
                            f"({len(fixture_old[key])} committed, {len(fixture_new[key])} now)")
    golden_old = json.loads(GOLDEN.read_text())
    golden_new = capture_payload(conn)
    old_by_id = {q["id"]: q for q in golden_old["queries"]}
    new_by_id = {q["id"]: q for q in golden_new["queries"]}
    if set(old_by_id) != set(new_by_id):
        problems.append(f"query ids differ: only committed {sorted(set(old_by_id) - set(new_by_id))[:10]}, "
                        f"only now {sorted(set(new_by_id) - set(old_by_id))[:10]}")
    if golden_old["scope"] != golden_new["scope"]:
        problems.append(f"scope differs: {golden_old['scope']['chunks']} -> {golden_new['scope']['chunks']} chunks")
    fields = ("query", "class", "pg_filters", "index_filters", "and_count", "topped_up",
              "pg_websearch", "pg_or", "pg_and_total", "pg_or_total")
    for qid in sorted(set(old_by_id) & set(new_by_id)):
        old, new = old_by_id[qid], new_by_id[qid]
        for field in fields:
            if old.get(field) != new.get(field):
                problems.append(f"{qid} {field}: {old.get(field)!r} -> {new.get(field)!r}")
        if not _same_results(old["results"], new["results"], K):
            problems.append(f"{qid} results differ beyond score ties")
    for line in problems[:args.limit]:
        print(line)
    print(json.dumps({"analyzer_cases": len(fixture_old["tsvector_cases"]) + len(fixture_old["tsquery_cases"]),
                      "queries": len(old_by_id), "problems": len(problems),
                      "status": "ok" if not problems else "differs"}))
    return 0 if not problems else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("export")
    p.add_argument("--out", required=True)
    p.add_argument("--tsv-sample", type=int, default=5000)
    sub.add_parser("fixture")
    sub.add_parser("capture")
    p = sub.add_parser("check", help="re-capture both goldens in memory and compare; writes nothing")
    p.add_argument("--limit", type=int, default=40, help="differences to print")
    p = sub.add_parser("time-pg")
    p.add_argument("--out", required=True)
    p.add_argument("--repeat", type=int, default=3)
    p = sub.add_parser("evaluate")
    p.add_argument("--results", required=True)
    p.add_argument("--chunks", required=True)
    p.add_argument("--pg-latency")
    p.add_argument("--out", required=True)
    p.add_argument("--worst", type=int, default=10)
    args = parser.parse_args(argv)
    random.seed(0)
    return {"export": cmd_export, "fixture": cmd_fixture, "capture": cmd_capture,
            "time-pg": cmd_time_pg, "evaluate": cmd_evaluate, "check": cmd_check}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
