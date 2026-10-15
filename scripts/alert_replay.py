"""M3 replay: feed corpus filings through alert discovery and evaluation as if live.

    python scripts/alert_replay.py --out docs/monitoring/s8.3-replay.json

Three parts (docs/monitoring/PHASE-8-SPEC.md, acceptance M3):

(a) Known events. Every 8-K, 10-Q and 10-K (with amendments) in the corpus
    ``filings`` table for N issuers over a window is recorded in
    ``discovered_filings`` day by day, with ``discovered_at`` one minute after
    SEC acceptance, and evaluated after each day. Each issuer has a
    ``filing``, an ``8k_items`` (2.02) and a ``guidance_disclosure`` rule.
    The expected events are computed independently from the corpus rows.
    Missed, unexpected and duplicate events are counted. A second pass over the
    same window must create 0 events. One rule is paused at the midpoint, and
    its later events must not appear.
(b) Revisions. ``figure_revised`` rules on KMB, COHR, D, GE and CVS (the S4.9
    recasts) plus a control set. Every accession filed in the revision window
    is evaluated through ``evaluator.revision_drafts``, the code the live cursor
    path uses.
(c) Missed-run recovery. The (a) replay is repeated with the evaluator stopped
    for the middle third of the window (discovery continues) and with a crash
    after the first batch of a run. After the restart, the event set must
    equal the expected set, and the restart must create exactly the skipped events.

The work database must be the disposable ``filings_analyst_test``. Each part
runs in its own new schema there (sql/017 and sql/018 are applied inside it),
which is dropped afterwards unless ``--keep``. The corpus (``DATABASE_URL``)
is only read. No SEC request is made.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time
import uuid
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote, urlparse

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import psycopg  # noqa: E402
from psycopg.types.json import Jsonb  # noqa: E402

from fa.alerts import discovery, evaluator  # noqa: E402
from fa.alerts.discovery import Discovered  # noqa: E402
from fa.alerts.items import parse_items  # noqa: E402
from fa.alerts.rules import Rule, default_revision_concepts, normalize_params  # noqa: E402

SQL_DIR = PROJECT_ROOT / "sql" / "work"
FORMS = ("8-K", "8-K/A", "10-Q", "10-Q/A", "10-K", "10-K/A")
RECAST_ISSUERS = ("KMB", "COHR", "D", "GE", "CVS")
CONTROL_ISSUERS = ("AAPL", "MSFT", "JNJ", "PG", "KO", "HD", "PEP", "WMT")
# The S4.9 recast filings in the statement window (docs/coverage/S4.9-REPORT.md),
# confirmed as admitted 8-K restatements by fa.facts.issuer_restatement_ids.
KNOWN_RECASTS = {
    "KMB": ["0001628280-25-055209"],
    "COHR": ["0000820318-25-000024"],
    "D": ["0000950170-23-061206", "0000950170-23-061221", "0000950170-23-061229"],
    "GE": ["0000040545-23-000137"],
    "CVS": ["0000064803-23-000021"],
}


# ------------------------------------------------------------------ setup --

def require_disposable(url: str) -> str:
    if not url:
        raise SystemExit("Set TEST_DATABASE_URL or WORK_DATABASE_URL to the disposable work database")
    if urlparse(url).path.removeprefix("/") != "filings_analyst_test":
        raise SystemExit("The replay writes only to the disposable database filings_analyst_test")
    return url


def new_schema(base: str) -> tuple[str, str]:
    schema = f"s8_replay_{secrets.token_hex(5)}"
    separator = "&" if "?" in base else "?"
    url = f"{base}{separator}options={quote(f'-csearch_path={schema}')}"
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(f"create schema {schema}")
    with psycopg.connect(url) as connection:
        connection.execute((SQL_DIR / "017_user_work.sql").read_text(encoding="utf-8"))
        connection.execute((SQL_DIR / "018_alerts.sql").read_text(encoding="utf-8"))
        connection.commit()
    return schema, url


def drop_schema(base: str, schema: str) -> None:
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(f"drop schema if exists {schema} cascade")


def corpus_connection(url: str) -> psycopg.Connection:
    connection = psycopg.connect(url)
    connection.read_only = True
    return connection


def new_owner(work) -> str:
    owner = str(uuid.uuid4())
    work.execute("insert into work_owners (owner_id, key_hash) values (%s, %s)", (owner, secrets.token_bytes(32)))
    return owner


def add_rule(work, owner: str, ticker: str, cik: int, kind: str, params: dict, effective_from: datetime) -> str:
    rule_id = str(uuid.uuid4())
    normalized = normalize_params(kind, params)
    work.execute(
        """insert into alert_rules (rule_id, owner_id, ticker, cik, kind, params, effective_from)
           values (%s, %s, %s, %s, %s, %s, %s)""",
        (rule_id, owner, ticker, cik, kind, Jsonb(normalized), effective_from))
    work.execute(
        """insert into alert_rule_changes (owner_id, rule_id, action, after)
           values (%s, %s, 'create', %s)""",
        (owner, rule_id, Jsonb({"kind": kind, "params": normalized, "status": "active"})))
    return rule_id


# --------------------------------------------------------------- part (a) --

def choose_issuers(corpus, start: date, end: date, count: int) -> list[tuple[str, int]]:
    return [(t, int(c)) for t, c, _ in corpus.execute(
        """select c.ticker, c.cik, count(*) from filings f join companies c using (cik)
           where f.filing_date between %s and %s and f.form = any(%s) and f.acceptance_datetime is not null
           group by c.ticker, c.cik order by count(*) desc, c.ticker limit %s""",
        (start, end, list(FORMS), count)).fetchall()]


def corpus_filings(corpus, ciks: list[int], start: date, end: date) -> list[dict]:
    rows = corpus.execute(
        """select f.accession, f.cik, c.ticker, f.form, f.items, f.acceptance_datetime, f.filing_date, f.primary_doc
           from filings f join companies c using (cik)
           where f.cik = any(%s) and f.filing_date between %s and %s and f.form = any(%s)
           order by f.acceptance_datetime, f.accession""", (ciks, start, end, list(FORMS))).fetchall()
    return [dict(accession=r[0], cik=int(r[1]), ticker=r[2], form=r[3], items=r[4] or "", accepted_at=r[5],
                 filing_date=r[6], primary_doc=r[7]) for r in rows]


def expected_events(filings: list[dict], rules: dict[tuple[str, str], str]) -> set[tuple[str, str]]:
    """(rule_id, accession) pairs computed from the corpus rows, independently of fa.alerts.rules."""
    expected: set[tuple[str, str]] = set()
    for f in filings:
        base = f["form"].removesuffix("/A")
        items = {part.strip() for part in f["items"].split(",") if part.strip()}
        expected.add((rules[(f["ticker"], "filing")], f["accession"]))
        if base == "8-K" and "2.02" in items:
            expected.add((rules[(f["ticker"], "8k_items")], f["accession"]))
        if base == "8-K" and items & {"2.02", "7.01"}:
            expected.add((rules[(f["ticker"], "guidance_disclosure")], f["accession"]))
    return expected


def as_discovered(f: dict) -> Discovered:
    return Discovered(accession=f["accession"], cik=f["cik"], form=f["form"], accepted_at=f["accepted_at"],
                      items=tuple(parse_items(f["items"])) if f["form"].startswith("8-K") else (),
                      ciks=(f["cik"],), filing_date=f["filing_date"])


def got_events(work) -> list[tuple[str, str]]:
    return [(r, a) for r, a in work.execute("select rule_id::text, accession from alert_events").fetchall()]


def setup_known_rules(work, issuers: list[tuple[str, int]], start: date) -> dict[tuple[str, str], str]:
    owner = new_owner(work)
    effective = datetime.combine(start, datetime.min.time(), tzinfo=timezone.utc)
    rules: dict[tuple[str, str], str] = {}
    for ticker, cik in issuers:
        rules[(ticker, "filing")] = add_rule(work, owner, ticker, cik, "filing",
                                             {"forms": ["8-K", "10-Q", "10-K"]}, effective)
        rules[(ticker, "8k_items")] = add_rule(work, owner, ticker, cik, "8k_items", {"items": ["2.02"]}, effective)
        rules[(ticker, "guidance_disclosure")] = add_rule(work, owner, ticker, cik, "guidance_disclosure", {},
                                                         effective)
    work.commit()
    return rules


def days(start: date, end: date):
    current = start
    while current <= end:
        yield current
        current += timedelta(days=1)


def record_day(work, filings: list[dict], day: date) -> int:
    todays = [f for f in filings if f["accepted_at"].astimezone(timezone.utc).date() == day]
    for f in todays:
        discovery.record_discovered(work, [as_discovered(f)], discovery.SOURCE_SUBMISSIONS,
                                    discovered_at=f["accepted_at"] + timedelta(minutes=1))
    work.commit()
    return len(todays)


def pause(work, rule_id: str) -> datetime:
    row = work.execute(
        """update alert_rules set status = 'paused', version = version + 1, updated_at = now()
           where rule_id = %s returning owner_id::text, updated_at""", (rule_id,)).fetchone()
    work.execute("""insert into alert_rule_changes (owner_id, rule_id, action, before, after)
                    values (%s, %s, 'pause', %s, %s)""",
                 (row[0], rule_id, Jsonb({"status": "active"}), Jsonb({"status": "paused"})))
    work.commit()
    return row[1]


def part_a(base: str, corpus, start: date, end: date, issuer_count: int, keep: bool) -> dict:
    issuers = choose_issuers(corpus, start, end, issuer_count)
    filings = corpus_filings(corpus, [cik for _, cik in issuers], start, end)
    corpus.rollback()
    schema, url = new_schema(base)
    try:
        with psycopg.connect(url) as work:
            rules = setup_known_rules(work, issuers, start)
            expected = expected_events(filings, rules)
            midpoint = start + (end - start) / 2
            # Pause the filing rule of the first issuer with filings on both sides of the midpoint.
            paused_ticker = next(
                (ticker for ticker, _ in issuers
                 if {f["accepted_at"].astimezone(timezone.utc).date() < midpoint
                     for f in filings if f["ticker"] == ticker} == {True, False}), issuers[0][0])
            paused_rule = rules[(paused_ticker, "filing")]
            paused_after: set[tuple[str, str]] = set()
            for day in days(start, end):
                if day == midpoint:
                    pause(work, paused_rule)
                    paused_after = {(paused_rule, f["accession"]) for f in filings
                                    if f["ticker"] == paused_ticker
                                    and f["accepted_at"].astimezone(timezone.utc).date() >= midpoint}
                record_day(work, filings, day)
                evaluator.evaluate_discovered(work)
            expected_now = expected - paused_after
            got = got_events(work)
            got_set = set(got)
            duplicates = sum(count - 1 for count in Counter(got).values() if count > 1)
            second_created = second_pass(work, filings)
            result = {
                "window": [start.isoformat(), end.isoformat()],
                "issuers": [ticker for ticker, _ in issuers],
                "filings": len(filings),
                "filings_by_form": dict(Counter(f["form"] for f in filings)),
                "rules": len(rules),
                "expected_events": len(expected_now),
                "events_created": len(got),
                "missed": len(expected_now - got_set),
                "unexpected": len(got_set - expected_now),
                "duplicates": duplicates,
                "second_pass_events_created": second_created,
                "paused_rule": {"ticker": paused_ticker, "paused_on": midpoint.isoformat(),
                                "expected_before_pause": len({e for e in expected if e[0] == paused_rule}
                                                             - paused_after),
                                "events_after_pause": len(paused_after & got_set),
                                "events_before_pause": len({e for e in got_set if e[0] == paused_rule})},
                "events_by_kind": dict(Counter(k for (k,) in work.execute(
                    "select kind from alert_events").fetchall())),
                "sample_event": sample_event(work),
            }
    finally:
        if not keep:
            drop_schema(base, schema)
    return result


def second_pass(work, filings: list[dict]) -> int:
    """Re-record every filing, rewind the cursor and evaluate again."""
    before = work.execute("select count(*) from alert_events").fetchone()[0]
    for f in filings:
        discovery.record_discovered(work, [as_discovered(f)], discovery.SOURCE_FEED)
    work.execute("update alert_cursors set position = 0 where name = 'discovered_seq'")
    work.commit()
    evaluator.evaluate_discovered(work)
    return work.execute("select count(*) from alert_events").fetchone()[0] - before


def sample_event(work) -> dict | None:
    row = work.execute(
        """select title, body, explanation from alert_events where kind = '8k_items'
           order by accepted_at desc limit 1""").fetchone()
    return {"title": row[0], "body": row[1], "explanation": row[2]} if row else None


# --------------------------------------------------------------- part (c) --

def part_c(base: str, corpus, start: date, end: date, issuer_count: int, keep: bool) -> dict:
    issuers = choose_issuers(corpus, start, end, issuer_count)
    filings = corpus_filings(corpus, [cik for _, cik in issuers], start, end)
    corpus.rollback()
    schema, url = new_schema(base)
    third = (end - start) / 3
    down_from, down_to = start + third, start + 2 * third
    try:
        with psycopg.connect(url) as work:
            rules = setup_known_rules(work, issuers, start)
            expected = expected_events(filings, rules)
            during_downtime: set[tuple[str, str]] = set()
            restart_created = crash_first = 0
            for day in days(start, end):
                record_day(work, filings, day)
                if down_from <= day < down_to:
                    continue  # the evaluator is stopped; discovery continues
                if day == down_to:
                    accs = {f["accession"] for f in filings
                            if down_from <= f["accepted_at"].astimezone(timezone.utc).date() < down_to}
                    during_downtime = {e for e in expected if e[1] in accs}
                    before = len(got_events(work))
                    # The restarted evaluator crashes after its first small batch, then restarts again.
                    evaluator.evaluate_discovered(work, batch_size=5, stop_after_batches=1)
                    crash_first = len(got_events(work)) - before
                    evaluator.evaluate_discovered(work, batch_size=5)
                    restart_created = len(got_events(work)) - before
                    continue
                evaluator.evaluate_discovered(work)
            got = got_events(work)
            got_set = set(got)
            today_accs = {f["accession"] for f in filings if f["accepted_at"].astimezone(timezone.utc).date() == down_to}
            expected_restart = during_downtime | {e for e in expected if e[1] in today_accs}
            result = {
                "downtime": [down_from.isoformat(), (down_to - timedelta(days=1)).isoformat()],
                "restart_day": down_to.isoformat(),
                "expected_events": len(expected),
                "events_created": len(got),
                "missed": len(expected - got_set),
                "unexpected": len(got_set - expected),
                "duplicates": sum(count - 1 for count in Counter(got).values() if count > 1),
                "skipped_during_downtime": len(during_downtime),
                "restart_expected": len(expected_restart),
                "restart_created": restart_created,
                "created_by_first_batch_before_crash": crash_first,
            }
    finally:
        if not keep:
            drop_schema(base, schema)
    return result


# --------------------------------------------------------------- part (b) --

def part_b(base: str, corpus, since: date, until: date, keep: bool) -> dict:
    tickers = RECAST_ISSUERS + CONTROL_ISSUERS
    ciks = {t: int(c) for t, c in corpus.execute(
        "select ticker, cik from companies where ticker = any(%s)", (list(tickers),)).fetchall()}
    concepts = list(default_revision_concepts())
    schema, url = new_schema(base)
    effective = datetime(2000, 1, 1, tzinfo=timezone.utc)
    report: dict = {"window": [since.isoformat(), until.isoformat()], "concepts": len(concepts), "issuers": {}}
    try:
        with psycopg.connect(url) as work:
            owner = new_owner(work)
            for ticker in tickers:
                if ticker not in ciks:
                    report["issuers"][ticker] = {"error": "not in corpus"}
                    continue
                cik = ciks[ticker]
                rule_id = add_rule(work, owner, ticker, cik, "figure_revised", {}, effective)
                work.commit()
                rule = Rule(rule_id=rule_id, owner_id=owner, ticker=ticker, cik=cik, kind="figure_revised",
                            params={}, effective_from=effective)
                started = time.perf_counter()
                raw = corpus.execute(
                    f"""select cik, {evaluator._FACT_COLUMNS} from facts
                        where cik = %s and taxonomy = 'us-gaap' and concept = any(%s) and form = any(%s)
                          and filed between %s and %s and accession is not null""",
                    (cik, concepts, list(evaluator._REVISION_FORMS), since, until)).fetchall()
                rows = [(int(r[0]), evaluator._fact(r[1:])) for r in raw]
                drafts = evaluator.revision_drafts(corpus, [rule], rows, checked_at=datetime.now(timezone.utc))
                corpus.rollback()
                created = evaluator.insert_events(work, drafts, None)
                work.commit()
                report["issuers"][ticker] = issuer_summary(ticker, rows, drafts, created,
                                                           time.perf_counter() - started)
    finally:
        if not keep:
            drop_schema(base, schema)
    recasts = {t: report["issuers"][t].get("known_recasts") for t in RECAST_ISSUERS if t in report["issuers"]}
    report["recasts_fired"] = all(all(v["fired"] for v in found.values()) for found in recasts.values() if found)
    return report


def _ratio_flags(revision: dict) -> list[str]:
    previous, revised = Decimal(revision["previous"]["value"]), Decimal(revision["revised"]["value"])
    flags = []
    if previous and revised and (previous < 0) != (revised < 0):
        flags.append("sign_change")
    if previous and revised:
        ratio = abs(revised / previous)
        if ratio >= 100 or ratio <= Decimal("0.01"):
            flags.append("scale_100x")
    return flags


def issuer_summary(ticker: str, rows, drafts, created: int, seconds: float) -> dict:
    accessions = {row.accession for _, row in rows}
    by_form = Counter(d.form for d in drafts)
    revisions = [rev for d in drafts for rev in d.explanation["matched"]["revisions"]]
    flags = Counter(flag for rev in revisions for flag in _ratio_flags(rev))
    summary = {
        "accessions_evaluated": len(accessions),
        "fact_rows": len(rows),
        "events": created,
        "events_by_form": dict(by_form),
        "revised_figures": sum(d.explanation["matched"]["revision_count"] for d in drafts),
        "suspect_flags": dict(flags),
        "seconds": round(seconds, 2),
        "samples": [{"accession": d.accession, "form": d.form, "title": d.title,
                     "first": d.explanation["matched"]["revisions"][0]} for d in drafts[:4]],
    }
    if ticker in KNOWN_RECASTS:
        by_accession = {d.accession: d for d in drafts}
        summary["known_recasts"] = {}
        for accession in KNOWN_RECASTS[ticker]:
            draft = by_accession.get(accession)
            summary["known_recasts"][accession] = {
                "fired": draft is not None,
                "revised_figures": draft.explanation["matched"]["revision_count"] if draft else 0,
                "example": draft.explanation["matched"]["revisions"][0] if draft else None,
            }
    return summary


# ------------------------------------------------------------------- main --

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 6, 11))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026, 9, 8))
    parser.add_argument("--issuers", type=int, default=20)
    parser.add_argument("--revisions-since", type=date.fromisoformat, default=date(2023, 1, 1))
    parser.add_argument("--revisions-until", type=date.fromisoformat, default=date(2026, 9, 8))
    parser.add_argument("--parts", default="a,b,c")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--keep", action="store_true", help="keep the replay schemas for inspection")
    args = parser.parse_args(argv)
    base = require_disposable(os.environ.get("TEST_DATABASE_URL") or os.environ.get("WORK_DATABASE_URL", ""))
    corpus_url = os.environ.get("DATABASE_URL", "")
    if not corpus_url:
        raise SystemExit("DATABASE_URL (the read-only corpus) is not set")
    parts = {p.strip() for p in args.parts.split(",")}
    started = datetime.now(timezone.utc)
    result: dict = {"generated_at": started.isoformat(), "parts": {}}
    with corpus_connection(corpus_url) as corpus:
        if "a" in parts:
            result["parts"]["a_known_events"] = part_a(base, corpus, args.start, args.end, args.issuers, args.keep)
        if "c" in parts:
            result["parts"]["c_missed_run_recovery"] = part_c(base, corpus, args.start, args.end, args.issuers,
                                                              args.keep)
        if "b" in parts:
            result["parts"]["b_revisions"] = part_b(base, corpus, args.revisions_since, args.revisions_until,
                                                    args.keep)
    result["seconds"] = round((datetime.now(timezone.utc) - started).total_seconds(), 1)
    text = json.dumps(result, indent=2, default=str)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
