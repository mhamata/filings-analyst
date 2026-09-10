"""A single recovery preview and attempt, with fake storage and providers."""
from __future__ import annotations

import copy
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from fa import ingestion_recovery as recovery
from fa.config import settings
from fa.ingestion_budget import IngestionBudget
from fa.ingestion_jobs import ProviderQuotaExhausted, try_claim_filing
from scripts import recover_ingestion as operator
from scripts import plan_ingestion_recovery as planner
from tests.test_ingestion_recovery_plan import _cache, _row


class Result:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class FakeConnection:
    def __init__(self, row):
        self.row = copy.deepcopy(row)
        self.row.update(has_documents=False, has_chunks=False, latest_registered=True,
                        error_detail="Original private provider failure")
        self.ledger = {}
        self.events = []
        self.locks = 0
        self.lock_available = True
        self.closed = False
        self.fail_reservation_commit = False
        self.fail_final_ledger = False
        self._committed = self._state()

    def _state(self):
        return copy.deepcopy((self.row, self.ledger))

    def execute(self, sql, params=()):
        text = " ".join(sql.split()).lower()
        self.events.append(text)
        if "pg_try_advisory_lock" in text:
            if not self.lock_available:
                return Result((False,))
            self.locks += 1
            return Result((True,))
        if "pg_advisory_unlock" in text:
            self.locks -= 1
            return Result((True,))
        if text.startswith("select to_jsonb(selected)"):
            return Result((copy.deepcopy(self.row),))
        if text.startswith("select status, exists"):
            return Result((self.row["status"], self.row["has_documents"], self.row["has_chunks"]))
        if text.startswith("select recovery_id, status"):
            match = next((value for key, value in self.ledger.items()
                          if key == params[0] or value["entry_id"] == params[1]), None)
            return Result((match["recovery_id"], match["status"]) if match else None)
        if text.startswith("insert into ingestion_recovery_runs"):
            recovery_id, audit_id, manifest_id, entry_id, plan_id, reason, plan, _ = params
            self.ledger[recovery_id] = dict(recovery_id=recovery_id, audit_id=audit_id, manifest_id=manifest_id,
                entry_id=entry_id, plan_id=plan_id, reason=reason, plan=copy.deepcopy(plan.obj),
                original_filing=copy.deepcopy(self.row), status="claimed", reservation={})
            return Result()
        if text.startswith("update filings set retryable = true"):
            if self.row["status"] != "failed" or self.row["attempt_count"] != params[2]:
                return Result()
            self.row.update(retryable=True, next_retry_at=None, max_attempts=params[0])
            return Result((self.row["accession"],))
        if text.startswith("update filings set status = 'processing'"):
            if not self.row["retryable"] or self.row["attempt_count"] >= params[0]:
                return Result()
            self.row.update(status="processing", attempt_count=self.row["attempt_count"] + 1,
                            max_attempts=params[0], error_code=None, error_detail=None, next_retry_at=None)
            if "retryable = false" in text:
                self.row["retryable"] = False
            return Result((self.row["accession"],))
        if text.startswith("update ingestion_recovery_runs set status = 'reserved'"):
            entry = self.ledger[params[1]]
            if entry["status"] != "claimed":
                return Result()
            entry.update(status="reserved", reservation=copy.deepcopy(params[0].obj))
            return Result((params[1],))
        if text.startswith("update ingestion_recovery_runs set status = %s"):
            if self.fail_final_ledger and params[0] == "succeeded":
                raise ConnectionError("private database detail")
            self.ledger[params[3]].update(status=params[0], chunks_written=params[1], error_code=params[2])
            return Result()
        if text.startswith("update filings set status = 'failed'"):
            self.row.update(status="failed", error_code=params[0], error_detail=params[1],
                            retryable=params[2], max_attempts=params[3], next_retry_at=None)
            return Result()
        if text.startswith("select f.cik, f.form"):
            names = ("cik", "form", "filing_date", "report_date", "primary_doc", "name", "fiscal_year_end")
            return Result(tuple(self.row[key] for key in names))
        if text.startswith("insert into corpus_versions"):
            return Result((8,))
        if text.startswith("insert into documents"):
            self.row["has_documents"] = True
            return Result((10,))
        if text.startswith("delete from chunks"):
            return Result()
        if text.startswith("update filings set status = 'ingested'"):
            self.row["status"] = "ingested"
            return Result()
        raise AssertionError(f"unexpected SQL: {text}")

    def cursor(self):
        connection = self

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def executemany(self, _sql, values):
                connection.row["has_chunks"] = bool(values)

        return Cursor()

    def commit(self):
        if self.fail_reservation_commit and any(row["status"] == "reserved" for row in self.ledger.values()):
            self.fail_reservation_commit = False
            raise ConnectionError("uncertain reservation commit")
        self._committed = self._state()
        self.events.append("commit")

    def rollback(self):
        self.row, self.ledger = copy.deepcopy(self._committed)
        self.events.append("rollback")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.closed = True


@pytest.fixture
def setup(tmp_path, monkeypatch):
    row = _row()
    path = _cache(tmp_path, row)
    manifest = planner.build_manifest([row], audit_id="reviewed-audit", cache_dir=tmp_path)
    connection = FakeConnection(row)
    budget = IngestionBudget(100000, "1", "1", settings.embed_model)
    calls = []

    def embed(texts):
        # Check committed state at the actual engine's dispatch boundary.
        assert connection._committed[0]["retryable"] is False
        assert next(iter(connection._committed[1].values()))["status"] == "reserved"
        calls.append(texts)
        return [[0.0] * settings.embed_dim for _ in texts]

    def provider(**kwargs):
        assert kwargs == {"max_retries": 0}
        return SimpleNamespace(model=settings.embed_model, max_retries=0, embed_documents=embed)

    monkeypatch.setattr(recovery, "get_embeddings", provider)

    def prepare(selected_connection=connection, *, lock_row=False):
        return operator.prepare_plan(selected_connection, manifest=manifest, manifest_id=manifest["manifest_id"],
            entry_id=manifest["entries"][0]["entry_id"], budget=budget, cache_dir=tmp_path, lock_row=lock_row)

    return SimpleNamespace(row=row, path=path, manifest=manifest, connection=connection,
                           budget=budget, prepare=prepare, calls=calls, directory=tmp_path)


def execute(setup):
    plan = setup.prepare()
    return recovery.execute_recovery(setup.connection, plan, expected_plan_id=plan.plan_id,
        recovery_id="approved-pilot-1", reason="Separately approved fixture pilot", prepare=setup.prepare)


def test_preview_reads_only_and_binds_the_exact_payload_and_price(setup):
    plan = setup.prepare()
    assert plan.details["embedding_input_tokens"] == setup.manifest["entries"][0]["embedding_input_tokens"]
    assert plan.details["embedding_payload_sha256"] == recovery.content_id(list(plan.texts))
    assert setup.connection.ledger == {} and setup.calls == []
    assert all(query.startswith("select") for query in setup.connection.events)


def test_optional_recovery_migration_neither_applies_nor_blocks_normal_live_readiness():
    from fa import db
    from fa.operations import serving_readiness_snapshot
    from tests.test_db_migrations import _MigrationConnection

    # Run the actual migration selector against fake storage. No database
    # exists here, and no SQL body is executed outside the in-memory fake.
    migration_connection = _MigrationConnection()
    db.apply_schema(migration_connection)
    assert (db.SQL_DIR / "optional" / "016_ingestion_recovery_runs.sql").is_file()
    assert "016_ingestion_recovery_runs.sql" not in migration_connection.ledger

    class ServingConnection:
        def execute(self, statement):
            rows = ([(name,) for name in migration_connection.ledger] if "schema_migrations" in statement
                    else [(True, True, True, True, False, False, False)])
            return SimpleNamespace(fetchall=lambda: rows, fetchone=lambda: rows[0])

        def close(self):
            pass

    assert serving_readiness_snapshot(ServingConnection).ready is True


def test_changed_pricing_produces_a_different_reviewable_plan(setup):
    before = setup.prepare().plan_id
    setup.budget.input_usd_per_million *= 2
    assert setup.prepare().plan_id != before


@pytest.mark.parametrize("ceiling", ["tokens", "usd"])
def test_an_insufficient_cap_blocks_the_preview_without_reserving_or_claiming(setup, ceiling):
    if ceiling == "tokens":
        setup.budget.max_input_tokens = 1
    else:
        setup.budget.max_usd /= 1_000_000
    with pytest.raises(recovery.RecoveryBlocked, match="allowance"):
        setup.prepare()
    assert setup.calls == [] and setup.connection.ledger == {} and setup.budget.dispatches == 0


def test_a_used_budget_cannot_be_repackaged_as_a_new_pilot(setup):
    setup.budget.reserve(["already dispatched"])
    with pytest.raises(recovery.RecoveryBlocked, match="unused allowance"):
        setup.prepare()


def test_default_claim_callers_keep_their_existing_retry_behavior(setup):
    setup.connection.row["attempt_count"] = 1
    assert try_claim_filing(setup.connection, setup.row["accession"]) is True
    assert setup.connection.row["retryable"] is True


@pytest.mark.parametrize("change", ["source", "snapshot", "tokens", "manifest", "settings"])
def test_stale_or_modified_audit_inputs_fail_before_provider_work(setup, change, monkeypatch):
    if change == "source":
        setup.path.write_bytes(b"modified source")
    elif change == "snapshot":
        setup.connection.row["attempt_count"] += 1
    elif change == "tokens":
        setup.manifest["entries"][0]["embedding_input_tokens"] += 1
    elif change == "manifest":
        setup.manifest["audit_id"] = "different audit"
    else:
        monkeypatch.setattr(planner, "settings", replace(settings, child_chunk_tokens=settings.child_chunk_tokens + 1))
    with pytest.raises(recovery.RecoveryBlocked):
        setup.prepare()
    assert setup.calls == [] and setup.connection.ledger == {}


@pytest.mark.parametrize("field", ["has_documents", "has_chunks", "latest_registered"])
def test_partly_indexed_or_superseded_sources_cannot_be_recovered(setup, field):
    setup.connection.row[field] = field != "latest_registered"
    with pytest.raises(recovery.RecoveryBlocked):
        setup.prepare()


def test_one_approved_attempt_preserves_failure_history_and_uses_existing_ingestion(setup):
    result = execute(setup)
    record = setup.connection.ledger["approved-pilot-1"]
    assert (result["status"], len(setup.calls), setup.connection.row["attempt_count"], setup.connection.row["max_attempts"]) == ("succeeded", 1, 4, 4)
    assert record["original_filing"]["error_detail"] == "Original private provider failure"
    assert (record["original_filing"]["attempt_count"], record["original_filing"]["max_attempts"]) == (3, 3)
    assert setup.connection.row["has_documents"] and setup.connection.row["has_chunks"]
    assert setup.connection.row["retryable"] is False and setup.connection.locks == 0


def test_low_attempt_pilot_does_not_lower_its_original_retry_limit(setup):
    setup.row["attempt_count"] = 1
    setup.connection.row["attempt_count"] = 1
    setup.connection.commit()
    setup.manifest.update(planner.build_manifest([setup.row], audit_id="fresh-audit", cache_dir=setup.directory))
    execute(setup)
    assert (setup.connection.row["attempt_count"], setup.connection.row["max_attempts"], setup.connection.row["retryable"]) == (2, 3, False)


@pytest.mark.parametrize("change", ["snapshot", "source"])
def test_changes_under_the_accession_lock_prevent_all_writes(setup, change):
    plan = setup.prepare()

    def changed(connection, **kwargs):
        if change == "snapshot":
            connection.row["attempt_count"] += 1
        else:
            setup.path.write_bytes(b"changed after preview")
        return setup.prepare(connection, **kwargs)

    with pytest.raises(recovery.RecoveryBlocked):
        recovery.execute_recovery(setup.connection, plan, expected_plan_id=plan.plan_id,
            recovery_id="approved-pilot-1", reason="Separately approved fixture pilot", prepare=changed)
    assert setup.connection.ledger == {} and setup.calls == [] and setup.connection.locks == 0


def test_payload_changes_between_claim_and_dispatch_are_rejected(setup, monkeypatch):
    original = recovery.ingest_filing

    def altered(connection, client, embedder, splitter, accession, **kwargs):
        connection.row["name"] = "Changed filing header"
        return original(connection, client, embedder, splitter, accession, **kwargs)

    monkeypatch.setattr(recovery, "ingest_filing", altered)
    result = execute(setup)
    assert result["status"] == "failed" and setup.calls == [] and setup.connection.row["retryable"] is False


def test_an_uncertain_reservation_commit_never_dispatches(setup):
    setup.connection.fail_reservation_commit = True
    result = execute(setup)
    assert result["status"] == "failed" and setup.calls == []


def test_quota_failure_keeps_its_reservation_and_stops_without_an_automatic_retry(setup, monkeypatch):
    def quota(texts):
        setup.calls.append(texts)
        raise ProviderQuotaExhausted()

    monkeypatch.setattr(recovery, "get_embeddings", lambda **_kwargs: SimpleNamespace(
        model=settings.embed_model, max_retries=0, embed_documents=quota))
    result = execute(setup)
    record = setup.connection.ledger["approved-pilot-1"]
    assert (result["stopped_reason"], len(setup.calls), record["reservation"]["dispatches"], setup.connection.row["retryable"]) == ("insufficient_quota", 1, 1, False)


def test_a_claimed_snapshot_cannot_be_replayed_with_a_new_approval_id(setup):
    plan = setup.prepare()
    setup.connection.ledger["prior-approval"] = dict(recovery_id="prior-approval", entry_id=plan.details["entry_id"], status="reserved")
    setup.connection.commit()
    with pytest.raises(recovery.RecoveryBlocked, match="cannot be replayed"):
        execute(setup)
    assert setup.calls == [] and setup.connection.row["attempt_count"] == 3


def test_a_crash_after_claim_leaves_the_filing_ineligible_for_normal_workers(setup, monkeypatch):
    def crash(**_kwargs):
        raise KeyboardInterrupt()

    monkeypatch.setattr(recovery, "get_embeddings", crash)
    with pytest.raises(KeyboardInterrupt):
        execute(setup)
    assert setup.connection.row["status"] == "processing" and setup.connection.row["retryable"] is False
    assert try_claim_filing(setup.connection, setup.row["accession"]) is False
    assert setup.connection.locks == 0


def test_a_ledger_failure_after_success_does_not_relabel_indexed_text_as_failed(setup):
    setup.connection.fail_final_ledger = True
    with pytest.raises(ConnectionError):
        execute(setup)
    assert setup.connection.row["status"] == "ingested" and setup.connection.ledger["approved-pilot-1"]["status"] == "reserved"


def test_a_lost_corpus_commit_acknowledgement_preserves_indexed_text_and_its_reservation(setup, monkeypatch):
    commit = setup.connection.commit
    acknowledgements = []

    def lost_acknowledgement():
        commit()
        if setup.connection.row["status"] == "ingested" and not acknowledgements:
            acknowledgements.append("lost")
            raise ConnectionError("commit completed before connection dropped")

    monkeypatch.setattr(setup.connection, "commit", lost_acknowledgement)
    result = execute(setup)
    assert result["status"] == "uncertain" and len(setup.calls) == 1
    assert setup.connection.row["status"] == "ingested" and setup.connection.row["has_documents"] and setup.connection.row["has_chunks"]
    assert setup.connection.ledger["approved-pilot-1"]["status"] == "reserved"


def test_unreadable_post_dispatch_storage_keeps_the_claim_and_reservation_for_review(setup, monkeypatch):
    query = setup.connection.execute

    def unavailable(statement, params=()):
        if statement.lstrip().startswith("select status,"):
            raise ConnectionError("storage cannot be reconciled")
        return query(statement, params)

    def timeout(texts):
        setup.calls.append(texts)
        raise TimeoutError("provider outcome unknown")

    monkeypatch.setattr(setup.connection, "execute", unavailable)
    monkeypatch.setattr(recovery, "get_embeddings", lambda **_kwargs: SimpleNamespace(
        model=settings.embed_model, max_retries=0, embed_documents=timeout))
    result = execute(setup)
    assert result["status"] == "uncertain" and len(setup.calls) == 1
    assert setup.connection.row["status"] == "processing" and setup.connection.row["retryable"] is False
    assert setup.connection.ledger["approved-pilot-1"]["status"] == "reserved"


def test_missing_or_changed_plan_id_cannot_claim_a_filing(setup):
    plan = setup.prepare()
    with pytest.raises(recovery.RecoveryBlocked, match="plan ID"):
        recovery.execute_recovery(setup.connection, plan, expected_plan_id="not-approved",
            recovery_id="approved-pilot-1", reason="Separately approved fixture pilot", prepare=setup.prepare)
    assert setup.connection.ledger == {} and setup.calls == []


def test_a_busy_claim_leaves_the_selected_filing_untouched(setup):
    setup.connection.lock_available = False
    with pytest.raises(recovery.RecoveryBlocked, match="Another worker"):
        execute(setup)
    assert setup.connection.row["attempt_count"] == 3 and setup.calls == [] and setup.connection.ledger == {}


def test_a_missing_optional_ledger_reports_its_prerequisite_before_claiming(setup, monkeypatch):
    from psycopg.errors import UndefinedTable
    original = setup.connection.execute

    def without_ledger(statement, params=()):
        if "select recovery_id, status" in statement:
            raise UndefinedTable()
        return original(statement, params)

    monkeypatch.setattr(setup.connection, "execute", without_ledger)
    with pytest.raises(recovery.RecoveryBlocked, match="sql/optional/016"):
        execute(setup)
    assert setup.calls == [] and setup.connection.row["attempt_count"] == 3 and setup.connection.locks == 0


def test_a_second_embedding_dispatch_is_refused_even_with_spare_budget(setup, monkeypatch):
    def twice(connection, client, embedder, splitter, accession, *, budget):
        budget.reserve(setup.prepare_plan_texts)
        budget.reserve(setup.prepare_plan_texts)

    setup.prepare_plan_texts = setup.prepare().texts
    monkeypatch.setattr(recovery, "ingest_filing", twice)
    result = execute(setup)
    assert result["status"] == "failed" and result["embedding_budget"]["dispatches"] == 1


def test_missing_budget_fields_never_fall_back_to_environment_limits():
    arguments = SimpleNamespace(max_embedding_tokens=None, max_embedding_usd=None,
        embedding_usd_per_million=None, embedding_model=None)
    with pytest.raises(recovery.RecoveryBlocked, match="explicitly"):
        operator.explicit_budget(arguments)


def test_execute_flag_requires_approval_details_before_opening_the_database(setup, monkeypatch):
    monkeypatch.setattr(operator.psycopg, "connect", lambda *_args, **_kwargs: pytest.fail("opened database without approval details"))
    with pytest.raises(SystemExit) as stopped:
        operator.main(["--manifest", "unused.json", "--manifest-id", "manifest", "--entry-id", "entry", "--execute"])
    assert stopped.value.code == 2


def test_cli_defaults_to_a_read_only_preview_without_constructing_a_provider(setup, monkeypatch, capsys):
    manifest_path = setup.directory / "audit.json"
    manifest_path.write_text(json.dumps(setup.manifest))
    options = []

    def connect(_database, **kwargs):
        options.append(kwargs["options"])
        return setup.connection

    def unexpected(**_kwargs):
        raise AssertionError("dry-run constructed a provider")

    monkeypatch.setattr(operator.psycopg, "connect", connect)
    monkeypatch.setattr(operator, "settings", replace(settings, cache_dir=str(setup.directory)))
    monkeypatch.setattr(recovery, "get_embeddings", unexpected)
    operator.main(["--manifest", str(manifest_path), "--manifest-id", setup.manifest["manifest_id"],
        "--entry-id", setup.manifest["entries"][0]["entry_id"], "--max-embedding-tokens", "100000",
        "--max-embedding-usd", "1", "--embedding-usd-per-million", "1", "--embedding-model", settings.embed_model])
    result = json.loads(capsys.readouterr().out)
    assert result["execute"] is False and "default_transaction_read_only=on" in options[0]
    assert setup.connection.ledger == {} and all(query.startswith("select") for query in setup.connection.events)


def test_recovery_uses_the_same_source_dei_header_in_preview_and_fake_dispatch(setup):
    from tests.test_ingest_fidelity import fiscal_source
    source = fiscal_source(cik=setup.row["cik"], end=str(setup.row["report_date"]), year=2027)
    _cache(setup.directory, setup.row, content=source.encode())
    setup.manifest.update(planner.build_manifest([setup.row], audit_id="new-header-audit", cache_dir=setup.directory))
    plan = setup.prepare()
    result = execute(setup)
    assert result["status"] == "succeeded" and all("Q2 FY2027" in text for text in plan.texts) and tuple(setup.calls[0]) == plan.texts


def test_a_manifest_from_the_previous_fiscal_header_implementation_requires_a_fresh_audit(setup):
    setup.manifest["settings"].pop("fiscal_header_sha256")
    setup.manifest["manifest_id"] = planner._digest({key: value for key, value in setup.manifest.items() if key not in {"manifest_id", "generated_at"}})
    with pytest.raises(recovery.RecoveryBlocked, match="fiscal headers"):
        setup.prepare()
    assert setup.calls == [] and setup.connection.ledger == {}
