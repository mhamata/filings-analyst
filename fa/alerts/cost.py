"""Cost per research account (PHASE-8-SPEC D8.7).

* Answers: ``session_usage`` (questions, tokens, cost), keyed by the payer
  identity ``fa.pipeline._usage_identity`` writes. ``work_owner_payers``
  links payers to owners. A payer linked to several owners on one day is split
  evenly among them. Payers linked to no owner form the "no research account"
  group.
* Alert work: each ``alert_runs`` row's SEC requests and evaluation time,
  attributed by each owner's share of the active rules in that run
  (``owner_rules``). Runs with no active rule are reported as unattributed.
* Stored records: characters of ``work_records`` created that day (phase 7).

Only aggregates are produced. Owner ids are random UUIDs, payer identities
are already one-way hashes, and neither is joined to any personal data.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

NO_ACCOUNT = "no research account"
UNATTRIBUTED = "unattributed alert work"


def link_owner_payer(work, owner_id: str, payer_hash: str, day: date | None = None) -> bool:
    """Record that an owner used a payer identity today; True when it is new.

    Best effort by contract: callers on the answer path must swallow every
    error, so a failure here never fails an answer."""
    day = day or datetime.now(timezone.utc).date()
    row = work.execute(
        """insert into work_owner_payers (owner_id, payer_hash, day) values (%s, %s, %s)
           on conflict do nothing returning owner_id""", (owner_id, payer_hash, day)).fetchone()
    work.commit()
    return row is not None


@dataclass(frozen=True)
class UsageRow:
    payer: str
    day: date
    questions: int
    tokens: int
    cost_usd: Decimal


@dataclass(frozen=True)
class RunRow:
    day: date
    sec_requests: int
    evaluation_ms: int
    owner_rules: dict[str, int]


def _bucket() -> dict[str, Any]:
    return {"answers": {"questions": Decimal(0), "tokens": Decimal(0), "cost_usd": Decimal(0)},
            "alert_work": {"runs_share": Decimal(0), "sec_requests": Decimal(0), "evaluation_ms": Decimal(0)},
            "stored_chars_created": 0}


def cost_report(usage: Iterable[UsageRow], links: Iterable[tuple[str, str, date]], runs: Iterable[RunRow],
                records: Iterable[tuple[str, date, int]]) -> dict[str, Any]:
    """Per owner per day, plus the no-account and unattributed groups."""
    owners_by_payer_day: dict[tuple[str, date], set[str]] = defaultdict(set)
    for owner, payer, day in links:
        owners_by_payer_day[(payer, day)].add(str(owner))
    table: dict[tuple[str, date], dict[str, Any]] = defaultdict(_bucket)
    shared = 0
    for row in usage:
        owners = sorted(owners_by_payer_day.get((row.payer, row.day), ()))
        if len(owners) > 1:
            shared += 1
        targets = owners or [NO_ACCOUNT]
        share = Decimal(1) / len(targets)
        for owner in targets:
            answers = table[(owner, row.day)]["answers"]
            answers["questions"] += row.questions * share
            answers["tokens"] += row.tokens * share
            answers["cost_usd"] += row.cost_usd * share
    for run in runs:
        total = sum(run.owner_rules.values())
        shares = ({owner: Decimal(count) / total for owner, count in run.owner_rules.items()} if total
                  else {UNATTRIBUTED: Decimal(1)})
        for owner, share in shares.items():
            work = table[(owner, run.day)]["alert_work"]
            work["runs_share"] += share
            work["sec_requests"] += run.sec_requests * share
            work["evaluation_ms"] += run.evaluation_ms * share
    for owner, day, chars in records:
        table[(str(owner), day)]["stored_chars_created"] += int(chars)
    rows = [{"owner": owner, "day": day.isoformat(), **_rounded(values)}
            for (owner, day), values in sorted(table.items(), key=lambda item: (item[0][1], item[0][0]))]
    totals = _bucket()
    for (_, _), values in table.items():
        for section in ("answers", "alert_work"):
            for key, value in values[section].items():
                totals[section][key] += value
        totals["stored_chars_created"] += values["stored_chars_created"]
    return {"rows": rows, "totals": _rounded(totals), "payer_days_shared_by_owners": shared,
            "groups": {"no_account": NO_ACCOUNT, "unattributed": UNATTRIBUTED}}


def _rounded(values: dict[str, Any]) -> dict[str, Any]:
    answers, work = values["answers"], values["alert_work"]
    return {
        "answers": {"questions": _number(answers["questions"], 2), "tokens": _number(answers["tokens"], 0),
                    "cost_usd": str(answers["cost_usd"].quantize(Decimal("0.000001")))},
        "alert_work": {"runs_share": _number(work["runs_share"], 3),
                       "sec_requests": _number(work["sec_requests"], 2),
                       "evaluation_ms": _number(work["evaluation_ms"], 0)},
        "stored_chars_created": values["stored_chars_created"],
    }


def _number(value: Decimal, places: int) -> float | int:
    rounded = round(value, places)
    return int(rounded) if places == 0 or rounded == rounded.to_integral_value() else float(rounded)


# ------------------------------------------------------------------ reads --

def read_usage(corpus, start: date, end: date) -> list[UsageRow]:
    rows = corpus.execute(
        """select session_id, (window_start at time zone 'UTC')::date, question_count, token_count, cost_usd
           from session_usage
           where window_start >= %s and window_start < %s + interval '1 day'""", (start, end)).fetchall()
    return [UsageRow(r[0], r[1], int(r[2]), int(r[3]), Decimal(r[4])) for r in rows]


def read_links(work, start: date, end: date) -> list[tuple[str, str, date]]:
    return [(str(o), p, d) for o, p, d in work.execute(
        "select owner_id, payer_hash, day from work_owner_payers where day between %s and %s",
        (start, end)).fetchall()]


def read_runs(work, start: date, end: date) -> list[RunRow]:
    rows = work.execute(
        """select (started_at at time zone 'UTC')::date, sec_requests, coalesce(evaluation_ms, 0), owner_rules
           from alert_runs where started_at >= %s and started_at < %s + interval '1 day'""",
        (start, end)).fetchall()
    return [RunRow(r[0], int(r[1]), int(r[2]), {str(k): int(v) for k, v in (r[3] or {}).items()}) for r in rows]


def read_records(work, start: date, end: date) -> list[tuple[str, date, int]] | None:
    """Characters of records created per owner per day; None without the phase 7 table."""
    exists = work.execute("select to_regclass('work_records') is not null").fetchone()[0]
    if not exists:
        return None
    return [(str(o), d, int(c)) for o, d, c in work.execute(
        """select owner_id, (created_at at time zone 'UTC')::date, sum(body_chars)
           from work_records where created_at >= %s and created_at < %s + interval '1 day'
           group by 1, 2""", (start, end)).fetchall()]
