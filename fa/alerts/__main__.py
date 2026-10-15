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
    commands.add_parser("migrate", help="apply sql/017 and sql/018 to WORK_DATABASE_URL")
    return parser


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
    runs = 0
    with _work_connection(settings.work_database_url) as work:
        while True:
            started = time.monotonic()
            result = evaluator.run_once(work, settings=settings, client=client, corpus_connect=corpus,
                                        thesis_hook=hook, mode="poll" if args.poll else "once")
            runs += 1
            print(json.dumps({"run_id": result.run_id, "filings_seen": result.filings_seen,
                              "events_created": result.events_created, "sec_requests": result.sec_requests,
                              "errors": result.errors[:5]}), flush=True)
            if args.once or stop.is_set() or (args.max_runs and runs >= args.max_runs):
                break
            stop.wait(max(0.0, settings.poll_seconds - (time.monotonic() - started)))
            if stop.is_set():
                break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
