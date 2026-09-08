"""Independent historical-recovery acceptance with temporary synthetic sources.

The real parser, planner, allowance and executor run against in-memory SQL and
explicit fake embeddings. No actual corpus connection or provider is permitted.
HPE identifiers illustrate the three-filing sequence; these bytes are not HPE
source evidence and no real recovery execution is authorized by these tests.
"""
from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import pytest
import requests

from fa import ingestion_recovery as recovery
from fa.config import settings
from fa.ingestion_budget import IngestionBudget
from fa.ingestion_jobs import ProviderQuotaExhausted
from scripts import plan_ingestion_recovery as planner
from scripts import recover_ingestion as operator
from tests.test_ingestion_recovery_executor import FakeConnection
from tests.test_ingestion_recovery_plan import _cache, _row


@pytest.fixture(autouse=True)
def deny_external_work(monkeypatch):
    def denied(*_args, **_kwargs):
        pytest.fail("independent acceptance attempted external database/provider/HTTP work")

    monkeypatch.setattr(operator.psycopg, "connect", denied)
    monkeypatch.setattr(recovery, "get_embeddings", denied)
    monkeypatch.setattr(requests.sessions.Session, "request", denied)


@pytest.fixture
def scenario(tmp_path):
    row = _row(cik=1645590, ticker="HPE", name="Hewlett Packard Enterprise Company",
               fiscal_year_end="1031", accession="0001645590-25-000002",
               primary_doc="synthetic-hpe-q2.htm", filing_date=date(2025, 6, 4),
               report_date=date(2025, 4, 30))
    path = _cache(tmp_path, row)
    manifest = planner.build_manifest([row], audit_id="independent-historical-fixture", cache_dir=tmp_path)
    connection = FakeConnection(row)
    connection.row["latest_registered"] = False
    connection.commit()
    connection.events.clear()
    data = SimpleNamespace(row=row, path=path, manifest=manifest, connection=connection,
                           directory=tmp_path, calls=[])

    def prepare(selected_connection=None, *, lock_row=False, allow_historical=True, budget=None):
        return operator.prepare_plan(selected_connection or connection, manifest=data.manifest,
            manifest_id=data.manifest["manifest_id"], entry_id=data.manifest["entries"][0]["entry_id"],
            cache_dir=tmp_path, budget=budget or IngestionBudget(100000, "1", "1", settings.embed_model),
            lock_row=lock_row, allow_historical=allow_historical)

    data.prepare = prepare
    return data


def unchanged_preview(scenario, before):
    assert scenario.connection._state() == before
    assert scenario.connection.events and all(sql.startswith("select") for sql in scenario.connection.events)
    assert scenario.calls == []


def run(scenario, plan=None, prepare=None, approval="independent-historical-one"):
    plan = plan or scenario.prepare()
    return recovery.execute_recovery(scenario.connection, plan, expected_plan_id=plan.plan_id,
        recovery_id=approval, reason="Isolated historical acceptance; fake storage and embeddings only",
        prepare=prepare or scenario.prepare)


def install_fake_embeddings(monkeypatch, scenario, *, quota=False):
    def embed(texts):
        committed_row, committed_ledger = scenario.connection._committed
        assert committed_row["retryable"] is False
        assert next(iter(committed_ledger.values()))["status"] == "reserved"
        scenario.calls.append(tuple(texts))
        if quota:
            raise ProviderQuotaExhausted()
        return [[0.0] * settings.embed_dim for _ in texts]

    def factory(**kwargs):
        assert kwargs == {"max_retries": 0}
        return SimpleNamespace(model=settings.embed_model, max_retries=0, embed_documents=embed)

    monkeypatch.setattr(recovery, "get_embeddings", factory)


def test_default_remains_latest_only_for_a_previously_latest_filing(scenario):
    scenario.connection.row["latest_registered"] = True
    latest = scenario.prepare(allow_historical=False)
    scenario.connection.row["latest_registered"] = False
    before = scenario.connection._state()
    with pytest.raises(recovery.RecoveryBlocked):
        operator.prepare_plan(scenario.connection, manifest=scenario.manifest,
            manifest_id=scenario.manifest["manifest_id"], entry_id=scenario.manifest["entries"][0]["entry_id"],
            cache_dir=scenario.directory, budget=IngestionBudget(100000, "1", "1", settings.embed_model))
    assert latest.details["selection_policy"] == "latest_registered_exact_form"
    unchanged_preview(scenario, before)


def test_explicit_historical_preview_keeps_exact_source_period_owner_and_private_state(scenario):
    before = scenario.connection._state()
    cache_before = {path.name: path.read_bytes() for path in scenario.directory.iterdir()}
    plan = scenario.prepare()
    assert (plan.details["selection_policy"], plan.details["latest_registered"]) == ("explicit_audited_original", False)
    assert plan.details["snapshot"] == operator._snapshot(scenario.row)
    assert plan.details["content_sha256"] == scenario.manifest["entries"][0]["content_sha256"]
    assert plan.html.encode() == scenario.path.read_bytes()
    assert plan.details["automatic_retry_after_claim"] is False
    assert {path.name: path.read_bytes() for path in scenario.directory.iterdir()} == cache_before
    unchanged_preview(scenario, before)


def test_opt_in_for_a_current_latest_source_still_changes_the_reviewed_plan(scenario):
    scenario.connection.row["latest_registered"] = True
    default = scenario.prepare(allow_historical=False)
    opted = scenario.prepare(allow_historical=True)
    assert default.plan_id != opted.plan_id
    assert (default.html, default.texts) == (opted.html, opted.texts)


def test_a_multi_filing_audit_authorizes_only_the_exact_selected_historical_workload(scenario):
    other = {**scenario.row, "accession": "0001645590-25-000003", "primary_doc": "synthetic-hpe-q3.htm",
             "report_date": date(2025, 7, 31), "filing_date": date(2025, 9, 3)}
    _cache(scenario.directory, other, b"<html><body><p>A separate later source with different context.</p></body></html>")
    manifest = planner.build_manifest([scenario.row, other], audit_id="two-sources-one-selection", cache_dir=scenario.directory)
    entry = next(item for item in manifest["entries"] if item["accession"] == scenario.row["accession"])
    plan = operator.prepare_plan(scenario.connection, manifest=manifest, manifest_id=manifest["manifest_id"],
        entry_id=entry["entry_id"], budget=IngestionBudget(entry["embedding_input_tokens"], "1", "1", settings.embed_model),
        cache_dir=scenario.directory, allow_historical=True)
    assert plan.details["snapshot"]["accession"] == scenario.row["accession"]
    assert plan.details["embedding_input_tokens"] == entry["embedding_input_tokens"] < manifest["summary"]["total_embedding_input_tokens"]
    assert plan.html.encode() == scenario.path.read_bytes()
    assert not scenario.connection.ledger and all(sql.startswith("select") for sql in scenario.connection.events)


@pytest.mark.parametrize("latest", [None, 0, 1, "false", "true"])
def test_historical_permission_does_not_accept_an_ambiguous_latest_state(scenario, latest):
    scenario.connection.row["latest_registered"] = latest
    before = scenario.connection._state()
    with pytest.raises(recovery.RecoveryBlocked):
        scenario.prepare()
    unchanged_preview(scenario, before)


@pytest.mark.parametrize("permission", [None, 0, 1, "false", "true"])
def test_historical_permission_requires_a_literal_boolean(scenario, permission):
    with pytest.raises(recovery.RecoveryBlocked):
        scenario.prepare(allow_historical=permission)
    assert not scenario.connection.ledger


@pytest.mark.parametrize("change", ["latest_becomes_historical", "historical_becomes_latest", "remove_permission", "add_permission"])
def test_policy_or_current_latest_changes_under_the_claim_lock_require_new_review(scenario, change):
    before_permission = change != "add_permission"
    scenario.connection.row["latest_registered"] = change in {"latest_becomes_historical", "add_permission", "remove_permission"}
    plan = scenario.prepare(allow_historical=before_permission)

    def recheck(connection, *, lock_row=False):
        assert lock_row is True
        if change.endswith("becomes_historical"):
            connection.row["latest_registered"] = False
        elif change.endswith("becomes_latest"):
            connection.row["latest_registered"] = True
        permission = not before_permission if change.endswith("permission") else before_permission
        return scenario.prepare(connection, lock_row=lock_row, allow_historical=permission)

    with pytest.raises(recovery.RecoveryBlocked):
        run(scenario, plan=plan, prepare=recheck)
    assert not scenario.connection.ledger and scenario.connection.locks == 0
    assert not any(sql.startswith(("insert", "update", "delete")) for sql in scenario.connection.events)


@pytest.mark.parametrize("field,value", [("cik", 1090727), ("ticker", "HPQ"), ("report_date", date(2025, 7, 31)),
    ("primary_doc", "other-quarter.htm"), ("attempt_count", 4), ("corpus_version_id", 8),
    ("has_facts", False), ("has_indexed_prose", True), ("has_documents", True), ("has_chunks", True)])
def test_historical_selection_does_not_bypass_changed_owner_retry_or_corpus_state(scenario, field, value):
    scenario.connection.row[field] = value
    before = scenario.connection._state()
    with pytest.raises(recovery.RecoveryBlocked):
        scenario.prepare()
    unchanged_preview(scenario, before)


@pytest.mark.parametrize("change", ["body", "metadata_owner", "settings", "token_cap", "usd_cap"])
def test_historical_selection_retains_exact_bytes_configuration_and_spend_bounds(scenario, change, monkeypatch):
    budget = IngestionBudget(100000, "1", "1", settings.embed_model)
    if change == "body":
        scenario.path.write_bytes(b"Unapproved different source")
    elif change == "metadata_owner":
        path = scenario.path.with_name(scenario.path.name + ".meta.json")
        metadata = json.loads(path.read_text()); metadata["url"] += "?different-owner"
        path.write_text(json.dumps(metadata))
    elif change == "settings":
        monkeypatch.setattr(planner, "settings", replace(settings, child_chunk_tokens=settings.child_chunk_tokens + 1))
    elif change == "token_cap":
        budget.max_input_tokens = 1
    else:
        budget.max_usd /= 1_000_000
    before = scenario.connection._state()
    with pytest.raises(recovery.RecoveryBlocked):
        scenario.prepare(budget=budget)
    unchanged_preview(scenario, before)


def test_three_hpe_previews_require_a_fresh_manifest_after_the_first_company_index(tmp_path):
    # SQL derives has_indexed_prose for the company, not just this accession.
    # Simulate the observed state transition instead of bypassing that gate.
    specs = [("10-Q", date(2025, 7, 31), True), ("10-K", date(2024, 10, 31), True),
             ("10-Q", date(2025, 4, 30), False)]
    selected = []
    for index, (form, period, latest) in enumerate(specs):
        row = _row(cik=1645590, ticker="HPE", name="Hewlett Packard Enterprise Company",
            fiscal_year_end="1031", accession=f"0001645590-25-00000{index + 1}", form=form,
            report_date=period, primary_doc=f"synthetic-{index}.htm")
        _cache(tmp_path, row)
        connection = FakeConnection(row); connection.row["latest_registered"] = latest
        manifest = planner.build_manifest([row], audit_id=f"three-source-{index}", cache_dir=tmp_path)
        def preview(manifest=manifest, connection=connection, latest=latest):
            return operator.prepare_plan(connection, manifest=manifest, manifest_id=manifest["manifest_id"],
                entry_id=manifest["entries"][0]["entry_id"], cache_dir=tmp_path,
                budget=IngestionBudget(100000, "1", "1", settings.embed_model), allow_historical=not latest)
        selected.append((row, connection, manifest, preview()))
    for row, connection, stale_manifest, old_plan in selected[1:]:
        connection.row["has_indexed_prose"] = True
        common = dict(cache_dir=tmp_path, budget=IngestionBudget(100000, "1", "1", settings.embed_model),
                      allow_historical=not connection.row["latest_registered"])
        with pytest.raises(recovery.RecoveryBlocked, match="fresh manifest"):
            operator.prepare_plan(connection, manifest=stale_manifest, manifest_id=stale_manifest["manifest_id"],
                entry_id=stale_manifest["entries"][0]["entry_id"], **common)
        fresh = planner.build_manifest([{**row, "has_indexed_prose": True}], audit_id="fresh-company-review", cache_dir=tmp_path)
        plan = operator.prepare_plan(connection, manifest=fresh, manifest_id=fresh["manifest_id"],
            entry_id=fresh["entries"][0]["entry_id"], **common)
        assert plan.plan_id != old_plan.plan_id
        assert (plan.html, plan.texts) == (old_plan.html, old_plan.texts)
        assert not connection.ledger and all(sql.startswith("select") for sql in connection.events)


@pytest.mark.parametrize("quota", [False, True])
def test_one_historical_attempt_reserves_once_and_never_automatically_replays(scenario, monkeypatch, quota):
    install_fake_embeddings(monkeypatch, scenario, quota=quota)
    result = run(scenario)
    ledger = next(iter(scenario.connection.ledger.values()))
    assert (result["status"], len(scenario.calls), ledger["reservation"]["dispatches"], scenario.connection.row["attempt_count"]) == (
        "failed" if quota else "succeeded", 1, 1, 4)
    assert scenario.connection.row["retryable"] is False
    assert ledger["plan"]["selection_policy"] == "explicit_audited_original"
    assert ledger["plan"]["latest_registered"] is False
    assert ledger["original_filing"]["attempt_count"] == 3
    with pytest.raises(recovery.RecoveryBlocked):
        run(scenario, approval="different-approval-is-not-retry-permission")
    assert len(scenario.calls) == 1


def test_exact_historical_cache_cannot_supply_another_company_period_document(scenario):
    plan = scenario.prepare()
    source = recovery.CachedRecoverySource(plan)
    assert source.document(scenario.row["cik"], scenario.row["accession"], scenario.row["primary_doc"]) == plan.html
    for owner in [(1090727, scenario.row["accession"], scenario.row["primary_doc"]),
                  (1645590, "0001645590-25-000003", scenario.row["primary_doc"]),
                  (1645590, scenario.row["accession"], "later-quarter.htm")]:
        with pytest.raises(recovery.RecoveryBlocked):
            source.document(*owner)


@pytest.mark.parametrize("explicit", [False, True])
def test_cli_historical_permission_is_explicit_and_preview_remains_database_read_only(scenario, monkeypatch, capsys, explicit):
    path = scenario.directory / "audited.json"; path.write_text(json.dumps(scenario.manifest))
    options = []
    monkeypatch.setattr(operator.psycopg, "connect", lambda _database, **kwargs: options.append(kwargs["options"]) or scenario.connection)
    monkeypatch.setattr(operator, "settings", replace(settings, cache_dir=str(scenario.directory)))
    arguments = ["--manifest", str(path), "--manifest-id", scenario.manifest["manifest_id"],
        "--entry-id", scenario.manifest["entries"][0]["entry_id"], "--max-embedding-tokens", "100000",
        "--max-embedding-usd", "1", "--embedding-usd-per-million", "1", "--embedding-model", settings.embed_model]
    if explicit:
        operator.main([*arguments, "--allow-historical"])
        preview = json.loads(capsys.readouterr().out)
        assert preview["execute"] is False and preview["selection_policy"] == "explicit_audited_original"
    else:
        with pytest.raises(SystemExit):
            operator.main(arguments)
    assert options and "default_transaction_read_only=on" in options[0]
    assert not scenario.connection.ledger and all(sql.startswith("select") for sql in scenario.connection.events)
