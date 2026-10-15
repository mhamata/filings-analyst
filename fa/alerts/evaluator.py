"""Alert runs: discovery, then evaluation after stored cursors (D8.3).

* Discovery-kind rules (``filing``, ``8k_items``, ``guidance_disclosure``)
  read ``discovered_filings`` after the ``discovered_seq`` cursor.
* ``figure_revised`` reads corpus ``facts`` rows after the ``facts_id``
  cursor, read-only, from ``DATABASE_URL``.
* ``thesis_check_changed`` is evaluated by an optional hook that phase 7's
  grader supplies (``thesis_hook``); without one its rules wait.

Events are inserted with ``ON CONFLICT (rule_id, dedupe_key) DO NOTHING`` and
only while the rule is still active at insert time. The cursor advances in
the same transaction as the events it covers, so a rerun creates nothing and
a restarted evaluator creates exactly the events it skipped.
"""
from __future__ import annotations

import json
import logging
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from fa.alerts import discovery
from fa.alerts.rules import (EventDraft, FactRow, FilingRow, Rule, default_revision_concepts,
                             filing_event, find_revisions, match_filing, revision_event)
from fa.alerts.settings import AlertSettings

log = logging.getLogger(__name__)

DISCOVERY_KINDS = ("filing", "8k_items", "guidance_disclosure")
BATCH_SIZE = 2000
# A first run starts the facts cursor at the corpus's current end, so the
# evaluator never reports a company's whole history as new.
MAX_FACT_ROWS_PER_RUN = 500_000
_REVISION_FORMS = ("10-K", "10-K/A", "10-KT", "10-KT/A", "10-Q", "10-Q/A", "10-QT", "10-QT/A",
                   "20-F", "20-F/A", "40-F", "40-F/A", "8-K", "8-K/A")


# A lost database connection (server restart, AdminShutdown, network) ends the
# run: the poller reconnects and the cursors make the next run exact.
CONNECTION_ERRORS = (psycopg.OperationalError, psycopg.InterfaceError)


def connection_lost(connection) -> bool:
    """Whether the connection can no longer be used (closed or broken)."""
    return bool(getattr(connection, "closed", False) or getattr(connection, "broken", False))


def _reraise_if_lost(error: BaseException, work) -> None:
    if isinstance(error, CONNECTION_ERRORS) and connection_lost(work):
        raise error


def record_failed_run(work, failure: dict) -> None:
    """Record a run that ended on a lost connection, once a connection is back.

    The run's row (started before the loss) keeps ``finished_at`` null and
    gets the error appended; a failure before any row existed gets its own
    row. Failed runs therefore never count as finished for the run-age SLO,
    and /api/status counts them."""
    entry = Jsonb([{"stage": "connection", "error": failure.get("error"), "message": failure.get("message"),
                    "failed_at": failure.get("failed_at")}])
    run_id = failure.get("run_id")
    updated = None
    if run_id is not None:
        updated = work.execute(
            """update alert_runs set errors = errors || %s where run_id = %s and finished_at is null
               returning run_id""", (entry, run_id)).fetchone()
    if updated is None:
        work.execute("insert into alert_runs (mode, errors) values (%s, %s)", (failure.get("mode", "poll"), entry))
    work.commit()


@dataclass
class RunResult:
    run_id: int | None = None
    filings_seen: int = 0
    events_created: int = 0
    sec_requests: int = 0
    revisions_checked: int = 0
    errors: list[dict] = field(default_factory=list)
    cursor: dict[str, Any] = field(default_factory=dict)


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ----------------------------------------------------------------- cursors --

def _cursor(connection, name: str, *, lock: bool = True) -> tuple[int | None, datetime | None]:
    connection.execute(
        "insert into alert_cursors (name, position) values (%s, null) on conflict (name) do nothing", (name,))
    row = connection.execute(
        "select position, position_at from alert_cursors where name = %s" + (" for update" if lock else ""),
        (name,)).fetchone()
    return (row[0], row[1]) if row else (None, None)


def _advance(connection, name: str, position: int | None, position_at: datetime | None = None) -> None:
    connection.execute(
        """update alert_cursors set position = %s, position_at = coalesce(%s, position_at), updated_at = now()
           where name = %s""", (position, position_at, name))


def cursors(connection) -> dict[str, Any]:
    rows = connection.execute("select name, position, position_at from alert_cursors order by name").fetchall()
    return {name: {"position": position, "position_at": at.isoformat() if at else None}
            for name, position, at in rows}


# ------------------------------------------------------------------- rules --

def active_rules(connection, kinds: Sequence[str]) -> list[Rule]:
    rows = connection.execute(
        """select rule_id::text, owner_id::text, ticker, cik, kind, params, effective_from, status, space_id::text
           from alert_rules where status = 'active' and kind = any(%s)
           order by created_at, rule_id""", (list(kinds),)).fetchall()
    return [Rule(rule_id=r[0], owner_id=r[1], ticker=r[2], cik=int(r[3]), kind=r[4], params=r[5] or {},
                 effective_from=r[6], status=r[7], space_id=r[8]) for r in rows]


def active_ciks(connection) -> list[int]:
    return [int(row[0]) for row in connection.execute(
        "select distinct cik from alert_rules where status = 'active' order by cik").fetchall()]


# The single insert point. A personal rule writes one row for its owner. A
# space rule (PHASE-9-SPEC D9.5) fans out in this same statement to one row
# per member whose membership is active at insert time, so a revoked member
# never receives a new event. Uniqueness is per (rule, owner, dedupe key).
_INSERT_EVENT = """
insert into alert_events
    (owner_id, rule_id, space_id, member_id, dedupe_key, kind, ticker, accession, form, items, accepted_at,
     discovered_at, title, body, explanation, source_url, run_id)
select coalesce(m.owner_id, r.owner_id), r.rule_id, r.space_id, m.member_id, %(dedupe_key)s, r.kind, r.ticker,
       %(accession)s, %(form)s, %(items)s, %(accepted_at)s, %(discovered_at)s, %(title)s, %(body)s,
       %(explanation)s, %(source_url)s, %(run_id)s
from alert_rules r
left join space_members m
  on r.space_id is not null and m.space_id = r.space_id and m.status = 'active' and m.owner_id is not null
where r.rule_id = %(rule_id)s and r.status = 'active'
  and (r.space_id is null or m.member_id is not null)
on conflict (rule_id, owner_id, dedupe_key) do nothing
returning event_id
"""


# S9 F5: what a concurrent account deletion can do to one insert. The deletion locks the owner row and then
# the space rows; the insert's foreign-key checks lock them in the other order, so either side can be the
# deadlock victim, or the owner can be gone by the time its key is checked. Each insert runs under a savepoint
# and is retried: once the deletion commits, the fan-out reaches only members who are still active, and
# ON CONFLICT keeps a retry from duplicating rows. The account deletion retries its side too.
_RETRYABLE_INSERT = (psycopg.errors.DeadlockDetected, psycopg.errors.SerializationFailure,
                     psycopg.errors.ForeignKeyViolation)
INSERT_ATTEMPTS = 5


def _insert_one(cursor, params: dict) -> int:
    for attempt in range(1, INSERT_ATTEMPTS + 1):
        cursor.execute("savepoint fa_alert_event")
        try:
            cursor.execute(_INSERT_EVENT, params)
            created = len(cursor.fetchall())
        except _RETRYABLE_INSERT as error:
            cursor.execute("rollback to savepoint fa_alert_event")
            if attempt == INSERT_ATTEMPTS:
                raise
            log.info("alert event insert retried after %s (attempt %d)", type(error).__name__, attempt)
            time.sleep(0.05 * attempt)
            continue
        cursor.execute("release savepoint fa_alert_event")
        return created
    return 0


def insert_events(connection, drafts: Iterable[EventDraft], run_id: int | None) -> int:
    """Insert drafts; returns how many were new. The caller commits."""
    created = 0
    with connection.cursor() as cursor:
        for draft in drafts:
            created += _insert_one(cursor, {
                "rule_id": draft.rule.rule_id, "dedupe_key": draft.dedupe_key, "accession": draft.accession,
                "form": draft.form, "items": list(draft.items), "accepted_at": draft.accepted_at,
                "discovered_at": draft.discovered_at, "title": draft.title, "body": draft.body,
                "explanation": Jsonb(draft.explanation), "source_url": draft.source_url, "run_id": run_id})
    return created


# ------------------------------------------------------ discovered filings --

def _filing_row(row) -> FilingRow:
    return FilingRow(seq=row[0], accession=row[1], cik=int(row[2]), ciks=tuple(int(c) for c in row[3] or ()),
                     form=row[4], items=tuple(row[5] or ()), accepted_at=row[6], discovered_at=row[7],
                     sources=tuple(row[8] or ()), primary_url=row[9], company_name=row[10])


def evaluate_discovered(connection, *, run_id: int | None = None, checked_at: datetime | None = None,
                        batch_size: int = BATCH_SIZE, stop_after_batches: int | None = None) -> tuple[int, int]:
    """Evaluate discovery-kind rules on filings after the cursor.

    Returns (filings seen, events created). Each batch is one transaction:
    events, then the cursor. ``stop_after_batches`` simulates a crash for tests."""
    seen = created = batches = 0
    while stop_after_batches is None or batches < stop_after_batches:
        position, _ = _cursor(connection, "discovered_seq")
        rows = connection.execute(
            """select seq, accession, cik, ciks, form, items, accepted_at, discovered_at, sources,
                      primary_url, company_name
               from discovered_filings where seq > %s order by seq limit %s""",
            (position or 0, batch_size)).fetchall()
        if not rows:
            connection.commit()
            break
        rules_by_cik: dict[int, list[Rule]] = defaultdict(list)
        for rule in active_rules(connection, DISCOVERY_KINDS):
            rules_by_cik[rule.cik].append(rule)
        stamp = checked_at or _now()
        drafts: list[EventDraft] = []
        for row in rows:
            filing = _filing_row(row)
            for cik in filing.filers():
                for rule in rules_by_cik.get(cik, ()):
                    matched = match_filing(rule, filing)
                    if matched is not None:
                        drafts.append(filing_event(rule, filing, matched, checked_at=stamp))
        created += insert_events(connection, drafts, run_id)
        _advance(connection, "discovered_seq", rows[-1][0])
        connection.commit()
        seen += len(rows)
        batches += 1
    return seen, created


# --------------------------------------------------------------- revisions --

def _fact(row) -> FactRow:
    return FactRow(fact_id=row[0], taxonomy=row[1], concept=row[2], unit=row[3], val=row[4],
                   start_date=row[5], end_date=row[6], accession=row[7], form=row[8], filed=row[9])


_FACT_COLUMNS = "id, taxonomy, concept, unit, val, start_date, end_date, accession, form, filed"


def _admitted_8k_ids(corpus, cik: int) -> frozenset[int]:
    from fa import facts

    return facts.issuer_restatement_ids(corpus, [cik])


def revisions_for_accession(corpus, cik: int, accession: str, new_rows: Sequence[FactRow],
                            concepts: Sequence[str], admitted: frozenset[int] | None = None):
    """Revisions an accession's fact rows make, against earlier filings.

    8-K rows count only when ``fa.facts`` admits them as the issuer's own
    restatement (S4.9), on both sides of the comparison."""
    wanted = set(concepts)
    rows = [row for row in new_rows if row.concept in wanted and row.accession == accession and row.filed]
    if not rows:
        return []
    if any(row.form.upper().startswith("8-K") for row in rows) and admitted is None:
        admitted = _admitted_8k_ids(corpus, cik)
    keys = sorted({(row.concept, row.unit, row.end_date) for row in rows})
    latest_filed = max(row.filed for row in rows)
    prior = [_fact(r) for r in corpus.execute(
        f"""select {", ".join("p." + c.strip() for c in _FACT_COLUMNS.split(","))}
            from unnest(%s::text[], %s::text[], %s::date[]) as k(concept, unit, end_date)
            join facts p on p.cik = %s and p.taxonomy = 'us-gaap' and p.concept = k.concept
                        and p.unit = k.unit and p.end_date = k.end_date
            where p.accession is distinct from %s and p.filed <= %s and p.form = any(%s)""",
        ([k[0] for k in keys], [k[1] for k in keys], [k[2] for k in keys], cik, accession, latest_filed,
         list(_REVISION_FORMS))).fetchall()]
    if any(row.form.upper().startswith("8-K") for row in prior) and admitted is None:
        admitted = _admitted_8k_ids(corpus, cik)

    def keep(row: FactRow) -> bool:
        return not row.form.upper().startswith("8-K") or (admitted is not None and row.fact_id in admitted)

    return find_revisions([row for row in rows if keep(row)], [row for row in prior if keep(row)])


def _rule_concepts(rule: Rule, default: Sequence[str]) -> tuple[str, ...]:
    return tuple(rule.params.get("concepts") or default)


def revision_drafts(corpus, rules: Sequence[Rule], new_rows: Sequence[tuple[int, FactRow]], *,
                    checked_at: datetime, accepted: dict[str, datetime] | None = None) -> list[EventDraft]:
    """Events for figure_revised rules from new corpus rows, grouped by filing.

    ``new_rows`` pairs each fact row with its issuer CIK."""
    default = default_revision_concepts()
    by_filing: dict[tuple[int, str], list[FactRow]] = defaultdict(list)
    for cik, row in new_rows:
        by_filing[(cik, row.accession)].append(row)
    rules_by_cik: dict[int, list[Rule]] = defaultdict(list)
    for rule in rules:
        rules_by_cik[rule.cik].append(rule)
    drafts: list[EventDraft] = []
    for (cik, accession), rows in sorted(by_filing.items()):
        cik_rules = rules_by_cik.get(cik)
        if not cik_rules:
            continue
        union = sorted({c for rule in cik_rules for c in _rule_concepts(rule, default)})
        found = revisions_for_accession(corpus, cik, accession, rows, union)
        if not found:
            continue
        filed = max(row.filed for row in rows)
        form = rows[0].form
        for rule in cik_rules:
            concepts = set(_rule_concepts(rule, default))
            mine = [rev for rev in found if rev.concept in concepts]
            if not mine or filed < rule.effective_from.date():
                continue
            drafts.append(revision_event(rule, accession, form, filed, mine, checked_at=checked_at,
                                         accepted_at=(accepted or {}).get(accession),
                                         concepts_checked=len(concepts)))
    return drafts


def _accepted_times(work, corpus, accessions: Sequence[str]) -> dict[str, datetime]:
    if not accessions:
        return {}
    found = {a: t for a, t in work.execute(
        "select accession, accepted_at from discovered_filings where accession = any(%s) and accepted_at is not null",
        (list(accessions),)).fetchall()}
    missing = [a for a in accessions if a not in found]
    if missing:
        found.update({a: t for a, t in corpus.execute(
            """select accession, acceptance_datetime from filings
               where accession = any(%s) and acceptance_datetime is not null""", (missing,)).fetchall()})
    return found


def evaluate_revisions(work, corpus, *, run_id: int | None = None,
                       checked_at: datetime | None = None) -> tuple[int, int]:
    """figure_revised over corpus facts after the facts_id cursor.

    Returns (fact rows read, events created)."""
    rules = active_rules(work, ("figure_revised",))
    position, _ = _cursor(work, "facts_id")
    corpus_end = corpus.execute("select coalesce(max(id), 0) from facts").fetchone()[0]
    corpus.rollback()
    if position is None:
        # First run: start at the corpus's current end.
        _advance(work, "facts_id", int(corpus_end))
        work.commit()
        return 0, 0
    if not rules or corpus_end <= position:
        _advance(work, "facts_id", max(int(corpus_end), int(position)))
        work.commit()
        return 0, 0
    upper = min(int(corpus_end), int(position) + MAX_FACT_ROWS_PER_RUN)
    ciks = sorted({rule.cik for rule in rules})
    concepts = sorted({c for rule in rules for c in _rule_concepts(rule, default_revision_concepts())})
    raw = corpus.execute(
        f"""select cik, {_FACT_COLUMNS} from facts
            where id > %s and id <= %s and cik = any(%s) and taxonomy = 'us-gaap'
              and concept = any(%s) and form = any(%s) and accession is not null and filed is not null""",
        (position, upper, ciks, concepts, list(_REVISION_FORMS))).fetchall()
    new_rows = [(int(r[0]), _fact(r[1:])) for r in raw]
    accessions = sorted({row.accession for _, row in new_rows})
    accepted = _accepted_times(work, corpus, accessions)
    drafts = revision_drafts(corpus, rules, new_rows, checked_at=checked_at or _now(), accepted=accepted)
    corpus.rollback()
    created = insert_events(work, drafts, run_id)
    _advance(work, "facts_id", upper)
    work.commit()
    return len(new_rows), created


# --------------------------------------------------------------------- runs --

ThesisHook = Callable[[Any, Any, int | None, datetime], int]


def _start_run(work, mode: str) -> int:
    run_id = work.execute("insert into alert_runs (mode) values (%s) returning run_id", (mode,)).fetchone()[0]
    work.commit()
    return int(run_id)


def _finish_run(work, result: RunResult, evaluation_ms: int) -> None:
    owner_rules = {owner: count for owner, count in work.execute(
        # A space rule's share is attributed to its space ("space:<id>"), not to one member.
        """select coalesce(owner_id::text, 'space:' || space_id::text), count(*) from alert_rules
           where status = 'active' group by 1""").fetchall()}
    result.cursor = cursors(work)
    work.execute(
        """update alert_runs set finished_at = now(), cursor = %s, filings_seen = %s, events_created = %s,
                  sec_requests = %s, evaluation_ms = %s, owner_rules = %s, errors = %s
           where run_id = %s""",
        (Jsonb(result.cursor), result.filings_seen, result.events_created, result.sec_requests, evaluation_ms,
         Jsonb(owner_rules), Jsonb(result.errors[:50]), result.run_id))
    work.commit()


def _submissions_due(work, every_seconds: int, now: datetime) -> bool:
    _, swept_at = _cursor(work, "submissions_swept", lock=False)
    work.commit()
    return swept_at is None or (now - swept_at).total_seconds() >= every_seconds


def discover(work, client, settings: AlertSettings, *, now: datetime | None = None,
             result: RunResult | None = None) -> RunResult:
    """Poll the feed and, when due, sweep submissions for CIKs with active rules."""
    result = result or RunResult()
    now = now or _now()
    feed = discovery.poll_current_feed(client, work, settings.feed_forms)
    work.commit()
    result.sec_requests += feed.sec_requests
    result.errors.extend(feed.errors)
    if _submissions_due(work, settings.submissions_seconds, now):
        ciks = active_ciks(work)
        sweep = discovery.sweep_submissions(client, work, ciks, settings.feed_forms, today=now.date())
        _cursor(work, "submissions_swept")
        _advance(work, "submissions_swept", len(ciks), now)
        work.commit()
        result.sec_requests += sweep.sec_requests
        result.errors.extend(sweep.errors)
    return result


def run_once(work, *, settings: AlertSettings, client=None, corpus_connect: Callable[[], Any] | None = None,
             thesis_hook: ThesisHook | None = None, mode: str = "once") -> RunResult:
    """One alert run: discovery (when a client is given), then evaluation.

    A lost work connection is raised (one of CONNECTION_ERRORS) with the
    run's id attached as ``alert_run_id``; every other error is recorded on
    the run and the run continues."""
    result = RunResult(run_id=_start_run(work, mode))
    try:
        return _run(work, result, settings=settings, client=client, corpus_connect=corpus_connect,
                    thesis_hook=thesis_hook)
    except CONNECTION_ERRORS as error:
        error.alert_run_id = result.run_id
        raise


def _run(work, result: RunResult, *, settings: AlertSettings, client, corpus_connect, thesis_hook) -> RunResult:
    if client is not None:
        try:
            discover(work, client, settings, result=result)
        except Exception as error:
            _reraise_if_lost(error, work)
            work.rollback()
            result.errors.append({"stage": "discovery", "error": type(error).__name__, "message": str(error)[:300]})
    started = time.perf_counter()
    checked_at = _now()
    try:
        seen, created = evaluate_discovered(work, run_id=result.run_id, checked_at=checked_at)
        result.filings_seen += seen
        result.events_created += created
    except Exception as error:
        _reraise_if_lost(error, work)
        work.rollback()
        result.errors.append({"stage": "evaluate_discovered", "error": type(error).__name__,
                              "message": str(error)[:300]})
    if corpus_connect is not None:
        corpus = None
        try:
            corpus = corpus_connect()
            read, created = evaluate_revisions(work, corpus, run_id=result.run_id, checked_at=checked_at)
            result.revisions_checked += read
            result.events_created += created
            if thesis_hook is not None:
                result.events_created += thesis_hook(work, corpus, result.run_id, checked_at)
        except Exception as error:
            # A lost corpus connection is a recorded error (a new one opens next
            # run); a lost work connection ends the run.
            _reraise_if_lost(error, work)
            work.rollback()
            result.errors.append({"stage": "evaluate_corpus", "error": type(error).__name__,
                                  "message": str(error)[:300]})
        finally:
            if corpus is not None:
                try:
                    corpus.close()
                except Exception:
                    pass
    _finish_run(work, result, int((time.perf_counter() - started) * 1000))
    log.info("alert run %s: %s", result.run_id, json.dumps(
        {"filings_seen": result.filings_seen, "events_created": result.events_created,
         "sec_requests": result.sec_requests, "errors": len(result.errors)}))
    return result


def today_utc() -> date:
    return _now().date()
