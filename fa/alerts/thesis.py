"""``thesis_check_changed``: re-grade saved thesis checklists when new periodic filings land.

When a new 10-Q or 10-K for the subject is ingested in the corpus (``filings``
rows with ``ingested_at`` after the ``corpus_ingested`` cursor), the newest
saved ``thesis_version`` in the rule's lineage is re-graded with the phase 7
grader. That grader is ``api.routes.work._grade_one`` over
``api.routes.work._metrics_for``: the same code and the same company-metrics
view as ``POST /api/work/thesis/grade``, so the server and browser verdicts
stay at parity. The new verdicts are compared with the last saved
``thesis_grade`` of that version:

* With no earlier grade, the new grade is saved as the baseline and no event fires.
* If any verdict differs, an event fires and the new grade is saved as a
  ``thesis_grade`` record linked to its version.
* If nothing differs, nothing is saved or fired.

Grade record ids are derived from the version and the filing, so a rerun
writes nothing new (``existing``), and the event dedupes on the same pair.
"""
from __future__ import annotations

import json
import uuid
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime
from typing import Any

from fa.alerts.evaluator import _advance, _cursor, active_rules, insert_events
from fa.alerts.rules import EventDraft, Rule, filing_index_url

PERIODIC = ["10-Q", "10-Q/A", "10-K", "10-K/A"]
_GRADE_NAMESPACE = uuid.UUID("3b0c7f0e-8a8e-4f62-9c2c-5d2f1f5e0a8b")
MetricsFor = Callable[[str], tuple[dict | None, str | None]]


def _default_grader() -> tuple[MetricsFor, Callable[..., dict], Any]:
    from api.routes import work
    from api.work_schemas import ThesisCheckIn

    return work._metrics_for, work._grade_one, ThesisCheckIn


def _checks(body: str, check_model) -> list:
    """The checklist's checks as the grader's input model; malformed checks are skipped."""
    try:
        payload = json.loads(body)
    except (TypeError, ValueError):
        return []
    raw = payload.get("checks") if isinstance(payload, dict) else None
    checks = []
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict):
            continue
        candidate = {"id": entry.get("id"), "metric": entry.get("metric"),
                     "comparator": entry.get("comparator", entry.get("op")), "threshold": entry.get("threshold")}
        if entry.get("unit") is not None:
            candidate["unit"] = entry["unit"]
        try:
            checks.append(check_model(**candidate))
        except Exception:
            continue
    return checks


def _newest(store, owner: uuid.UUID, kind: str, lineage: str):
    from fa.user_work.models import RecordQuery

    page = store.list_records(owner, RecordQuery(kind=kind, lineage_id=lineage, limit=200))
    return [meta for meta in page.records if not meta.withdrawn]


def _previous_grade(store, owner: uuid.UUID, version) -> tuple[str | None, dict[str, str]]:
    lineage = version.lineage_id or version.record_id
    grades = [meta for meta in _newest(store, owner, "thesis_grade", lineage) if version.record_id in meta.parent_ids]
    if not grades:
        return None, {}
    latest = grades[0]
    try:
        results = json.loads(store.get_record(owner, latest.record_id).body).get("results") or []
    except (TypeError, ValueError, AttributeError):
        return latest.record_id, {}
    return latest.record_id, {str(r.get("id")): str(r.get("verdict")) for r in results if isinstance(r, dict)}


def regrade(rule: Rule, filing: dict, store, *, checked_at: datetime,
            grader=None) -> tuple[EventDraft | None, Any]:
    """Re-grade the rule's newest checklist version for one new filing.

    Returns (event or None, grade record to save or None). The caller saves
    the grade only after the event is committed, so a crash in between is
    repaired by the rerun: the old grade is still the previous one, and the
    event dedupes."""
    from fa.user_work.models import RecordInput

    metrics_for, grade_one, check_model = grader or _default_grader()
    owner = uuid.UUID(rule.owner_id)
    lineage = rule.params["thesis_lineage_id"]
    versions = _newest(store, owner, "thesis_version", lineage)
    if not versions:
        return None, None
    version = versions[0]
    checks = _checks(store.get_record(owner, version.record_id).body, check_model)
    if not checks:
        return None, None
    metrics, unavailable = metrics_for(rule.ticker)
    results = [grade_one(check, metrics, unavailable) for check in checks]
    previous_id, previous = _previous_grade(store, owner, version)
    changed = [r for r in results if previous and previous.get(str(r["id"])) not in (None, r["verdict"])]
    if previous_id is not None and not changed:
        return None, None
    grade_id = "grade-alert-" + str(uuid.uuid5(_GRADE_NAMESPACE, f"{version.record_id}|{filing['accession']}"))
    payload = {"graded_at": checked_at.isoformat(), "ticker": rule.ticker, "trigger_accession": filing["accession"],
               "metrics_snapshot_at": (metrics or {}).get("snapshot_at"), "results": results,
               "thesis_version_id": version.record_id, "graded_by": "alert_evaluator"}
    grade = (owner, RecordInput(
        record_id=grade_id, kind="thesis_grade", subject=rule.ticker, lineage_id=version.lineage_id or version.record_id,
        parent_ids=(version.record_id,), schema_version=1, client_created_at=None,
        body=json.dumps(payload, ensure_ascii=False, separators=(",", ":"))))
    if previous_id is None:
        return None, grade
    changes = [{"id": r["id"], "metric": r["metric"], "previous_verdict": previous.get(str(r["id"])),
                "verdict": r["verdict"], "value": r.get("value"), "unit": r.get("unit"),
                "period_end": r.get("period_end"), "accession": r.get("accession"), "form": r.get("form"),
                "filed_at": r.get("filed_at"), "evidence_id": r.get("evidence_id"), "reason": r.get("reason")}
               for r in changed]
    first = changes[0]
    url = filing_index_url(rule.cik, filing["accession"])
    title = f"{rule.ticker} thesis check changed: {first['metric']} {first['previous_verdict']} → {first['verdict']}"
    checked = (f"After {filing['form']} {filing['accession']} was ingested, saved checklist version "
               f"{version.record_id} was re-graded with the account grader on the filed company metrics and "
               f"compared with its last saved grade {previous_id}.")
    body = f"{len(changes)} check verdict{'s' if len(changes) != 1 else ''} changed. {checked}"
    explanation = {
        "rule": {"rule_id": rule.rule_id, "kind": rule.kind, "ticker": rule.ticker,
                 "label": f"{rule.ticker} thesis check verdict changed", "params": dict(rule.params)},
        "filing": {"accession": filing["accession"], "form": filing["form"],
                   "accepted_at": filing["accepted_at"].isoformat() if filing.get("accepted_at") else None,
                   "url": url},
        "matched": {"changes": changes, "thesis_version_id": version.record_id, "previous_grade_id": previous_id,
                    "new_grade_id": grade_id},
        "checked": checked,
        "checked_at": checked_at.isoformat(),
    }
    return EventDraft(rule=rule, dedupe_key=f"thesis:{version.record_id}:{filing['accession']}",
                      accession=filing["accession"], form=filing["form"], items=(),
                      accepted_at=filing.get("accepted_at"), discovered_at=None, title=title, body=body,
                      explanation=explanation, source_url=url), grade


def evaluate_thesis_rules(work, corpus, run_id: int | None, checked_at: datetime, *, store=None,
                          grader=None) -> int:
    """Run thesis rules for periodic filings ingested after the cursor; returns events created."""
    rules = active_rules(work, ("thesis_check_changed",))
    _, position_at = _cursor(work, "corpus_ingested")
    latest = corpus.execute("select max(ingested_at) from filings where status = 'ingested'").fetchone()[0]
    if position_at is None or not rules or store is None:
        # First run (start now), no rule, or no work store: move the cursor to the corpus end.
        if latest is not None:
            _advance(work, "corpus_ingested", None, latest)
        work.commit()
        corpus.rollback()
        return 0
    rows = corpus.execute(
        """select accession, cik, form, ingested_at, acceptance_datetime from filings
           where status = 'ingested' and form = any(%s) and ingested_at > %s and cik = any(%s)
           order by ingested_at, accession""",
        (PERIODIC, position_at, sorted({rule.cik for rule in rules}))).fetchall()
    corpus.rollback()
    by_cik: dict[int, list[dict]] = defaultdict(list)
    for accession, cik, form, ingested_at, accepted_at in rows:
        by_cik[int(cik)].append({"accession": accession, "form": form, "ingested_at": ingested_at,
                                 "accepted_at": accepted_at})
    drafts, grades = [], []
    for rule in rules:
        for filing in by_cik.get(rule.cik, ()):
            if (filing["accepted_at"] or filing["ingested_at"]) < rule.effective_from:
                continue
            draft, grade = regrade(rule, filing, store, checked_at=checked_at, grader=grader)
            drafts.extend([draft] if draft is not None else [])
            grades.extend([grade] if grade is not None else [])
    created = insert_events(work, drafts, run_id)
    work.commit()
    from fa.user_work.models import RecordConflict

    for owner, record in grades:
        try:
            store.put_record(owner, record)
        except RecordConflict:
            # Saved by an earlier attempt for the same version and filing
            # (its graded_at differs); the stored grade stands.
            pass
    _advance(work, "corpus_ingested", None, max([r[3] for r in rows], default=position_at))
    work.commit()
    return created
