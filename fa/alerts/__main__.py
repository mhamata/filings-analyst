"""``python -m fa.alerts run --once | --poll`` (the alert worker) and ``migrate``.

It needs no web session: rules and events live in ``WORK_DATABASE_URL`` and
the corpus is read from ``DATABASE_URL``. ``--poll`` refuses to start unless
``ALERTS_ENABLED=1``, the same posture as the watcher's ``WATCHER_ENABLED``.
"""
from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
import threading
import time
from datetime import datetime, timezone

import psycopg

from fa.alerts import evaluator
from fa.alerts import settings as alert_settings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m fa.alerts", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="discover new filings and evaluate alert rules")
    mode = run.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true", help="one run, then exit")
    mode.add_argument("--poll", action="store_true", help="run every ALERTS_POLL_SECONDS until stopped")
    run.add_argument("--no-discovery", action="store_true",
                     help="evaluate the ledger only; make no SEC request")
    run.add_argument("--no-corpus", action="store_true",
                     help="skip figure_revised and thesis rules (no corpus connection)")
    run.add_argument("--max-runs", type=int, default=0, help="stop polling after this many runs (0: no limit)")
    commands.add_parser("migrate", help="apply the work migrations (sql/work/) to WORK_DATABASE_URL")
    seed = commands.add_parser(
        "seed-universe", help="measurement only: one research account with a rule on every corpus company")
    seed.add_argument("--kind", choices=("filing", "8k_items"), default="filing")
    seed.add_argument("--forms", default="8-K,10-Q,10-K", help="for --kind filing")
    seed.add_argument("--items", default="2.02,5.02,7.01,8.01", help="for --kind 8k_items")
    return parser


def seed_universe(work, corpus, kind: str, params: dict) -> tuple[str, int]:
    """Create one research account and a rule per corpus company; returns (recovery key, rules).

    For the M4 live measurement on the disposable work database only. The
    per-owner rule quota applies to the API, not to this operator tool. The
    key is returned once so a browser can link the account and open its inbox."""
    import uuid

    from psycopg.types.json import Jsonb

    from fa.alerts.rules import normalize_params
    from fa.user_work import owner_keys

    params = normalize_params(kind, params)
    key = owner_keys.new_recovery_key()
    owner = str(uuid.uuid4())
    work.execute("insert into work_owners (owner_id, key_hash) values (%s, %s)", (owner, owner_keys.key_hash(key)))
    companies = corpus.execute("select ticker, cik from companies order by ticker").fetchall()
    corpus.rollback()
    created = 0
    for ticker, cik in companies:
        ticker = str(ticker).upper()
        if not ticker.replace(".", "").replace("-", "").isalnum() or len(ticker) > 10:
            continue
        rule_id = str(uuid.uuid4())
        work.execute("""insert into alert_rules (rule_id, owner_id, ticker, cik, kind, params)
                        values (%s, %s, %s, %s, %s, %s)""", (rule_id, owner, ticker, int(cik), kind, Jsonb(params)))
        work.execute("""insert into alert_rule_changes (owner_id, rule_id, action, after)
                        values (%s, %s, 'create', %s)""",
                     (owner, rule_id, Jsonb({"kind": kind, "params": params, "status": "active", "seeded": True})))
        created += 1
    work.commit()
    return key, created


def _work_connection(url: str) -> psycopg.Connection:
    return psycopg.connect(url, autocommit=False)


def _corpus_connector(url: str):
    def connect() -> psycopg.Connection:
        connection = psycopg.connect(url, autocommit=False)
        connection.read_only = True
        return connection
    return connect


def _client(settings: alert_settings.AlertSettings):
    from fa.edgar_client import EdgarClient

    return EdgarClient(cache_dir=settings.cache_dir)


def _thesis_hook(work_url: str):
    """Re-grades saved checklists with the phase 7 grader and work store."""
    import functools

    try:
        from fa.alerts import thesis
        from fa.user_work.postgres import PostgresWorkStore
    except ImportError:
        return None
    return functools.partial(thesis.evaluate_thesis_rules, store=PostgresWorkStore(work_url, pooled=False))


log = logging.getLogger("fa.alerts")
# Backoff after a lost database connection: 5 s doubling to 60 s, reset by a good run.
BACKOFF_START_SECONDS = 5.0
BACKOFF_MAX_SECONDS = 60.0


def _print_result(result) -> None:
    print(json.dumps({"run_id": result.run_id, "filings_seen": result.filings_seen,
                      "events_created": result.events_created, "sec_requests": result.sec_requests,
                      "errors": result.errors[:5]}), flush=True)


def _close(connection) -> None:
    if connection is None:
        return
    try:
        connection.close()
    except Exception:
        pass


def poll_loop(settings, *, client, corpus, hook, stop: threading.Event, max_runs: int = 0,
              connect=None) -> int:
    """Run until stopped. A lost database connection fails only that run.

    The failure is logged, both connections are closed (the corpus connection
    is opened per run), the loop backs off and reconnects, and the failed run
    is recorded in alert_runs once a connection is back. The cursors make the
    next run create exactly the skipped events. Returns the number of runs."""
    connect = connect or (lambda: _work_connection(settings.work_database_url))
    work = None
    pending: list[dict] = []
    backoff = BACKOFF_START_SECONDS
    runs = 0
    try:
        while not stop.is_set():
            started = time.monotonic()
            run_id = None
            try:
                if work is None or evaluator.connection_lost(work):
                    _close(work)
                    work = connect()
                while pending:
                    evaluator.record_failed_run(work, pending[0])
                    pending.pop(0)
                result = evaluator.run_once(work, settings=settings, client=client, corpus_connect=corpus,
                                            thesis_hook=hook, mode="poll")
                _print_result(result)
                backoff = BACKOFF_START_SECONDS
                delay = max(0.0, settings.poll_seconds - (time.monotonic() - started))
            except evaluator.CONNECTION_ERRORS as error:
                run_id = getattr(error, "alert_run_id", None)
                failure = {"run_id": run_id, "error": type(error).__name__, "message": str(error)[:300],
                           "failed_at": datetime.now(timezone.utc).isoformat(), "mode": "poll"}
                if len(pending) < 100:
                    pending.append(failure)
                log.warning("alert run %s failed on a lost database connection (%s); retrying in %.0f s",
                            run_id, type(error).__name__, backoff)
                _close(work)
                work = None
                delay = backoff
                backoff = min(backoff * 2, BACKOFF_MAX_SECONDS)
            runs += 1
            if max_runs and runs >= max_runs:
                break
            stop.wait(delay)
    finally:
        if pending and work is not None and not evaluator.connection_lost(work):
            try:
                for failure in pending:
                    evaluator.record_failed_run(work, failure)
            except Exception:
                log.warning("failed alert runs were logged but not recorded: %s", pending)
        _close(work)
    return runs


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = alert_settings.load()
    if not settings.work_database_url:
        print("WORK_DATABASE_URL (or DATABASE_URL) is not set", file=sys.stderr)
        return 2
    if args.command == "migrate":
        from fa.alerts.schema import apply_alert_schema

        with _work_connection(settings.work_database_url) as work:
            applied = apply_alert_schema(work)
        print("Applied migrations: " + ", ".join(applied) if applied else "Alert schema is current")
        return 0
    if args.command == "seed-universe":
        if not settings.corpus_database_url:
            print("DATABASE_URL (the corpus) is not set", file=sys.stderr)
            return 2
        params = ({"forms": [f.strip() for f in args.forms.split(",") if f.strip()]} if args.kind == "filing"
                  else {"items": [i.strip() for i in args.items.split(",") if i.strip()]})
        with _work_connection(settings.work_database_url) as work, \
                _corpus_connector(settings.corpus_database_url)() as corpus:
            key, created = seed_universe(work, corpus, args.kind, params)
        print(json.dumps({"rules": created, "kind": args.kind, "params": params, "recovery_key": key}))
        return 0
    if args.poll and not settings.enabled:
        print("ALERTS_ENABLED is not 1; the alert worker does not poll", file=sys.stderr)
        return 3
    client = None if args.no_discovery else _client(settings)
    corpus = None if args.no_corpus or not settings.corpus_database_url else _corpus_connector(
        settings.corpus_database_url)
    hook = None if corpus is None else _thesis_hook(settings.work_database_url)
    stop = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    mode = "poll" if args.poll else "once"
    if args.once:
        with _work_connection(settings.work_database_url) as work:
            result = evaluator.run_once(work, settings=settings, client=client, corpus_connect=corpus,
                                        thesis_hook=hook, mode=mode)
            _print_result(result)
        return 0
    poll_loop(settings, client=client, corpus=corpus, hook=hook, stop=stop, max_runs=args.max_runs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
