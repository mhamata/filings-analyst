"""Historical selection is an explicit one-source policy, using fake storage.

No real database, provider, cache repair, ingestion or recovery is executed.
The existing executor fixture supplies only an in-memory SQL boundary.
"""
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from fa.ingestion_recovery import RecoveryBlocked
from fa.ingestion_budget import IngestionBudget
from scripts import recover_ingestion as operator
from tests.test_ingestion_recovery_executor import setup  # noqa: F401 -- shared offline fixture


def prepare(fixture, **kwargs):
    return operator.prepare_plan(fixture.connection, manifest=fixture.manifest,
        manifest_id=fixture.manifest["manifest_id"], entry_id=fixture.manifest["entries"][0]["entry_id"],
        budget=fixture.budget, cache_dir=fixture.directory, **kwargs)


def test_historical_selection_stays_blocked_without_the_explicit_policy(setup):
    setup.connection.row["latest_registered"] = False
    with pytest.raises(RecoveryBlocked, match="latest registered"):
        prepare(setup)
    assert setup.connection.ledger == {} and setup.calls == []


def test_explicit_historical_preview_binds_its_one_exact_original_and_current_latest_status(setup):
    setup.connection.row["latest_registered"] = False
    plan = prepare(setup, allow_historical=True)
    assert (plan.details["selection_policy"], plan.details["latest_registered"], plan.details["snapshot"]["accession"]) == (
        "explicit_audited_original", False, setup.row["accession"])
    assert setup.connection.ledger == {} and setup.calls == []
    assert all(query.startswith("select") for query in setup.connection.events)


def test_changing_selection_policy_changes_the_plan_id_even_for_the_same_latest_source(setup):
    default, historical = prepare(setup), prepare(setup, allow_historical=True)
    assert default.plan_id != historical.plan_id
    assert (default.details["selection_policy"], default.details["latest_registered"]) == (
        "latest_registered_exact_form", True)
    assert default.texts == historical.texts and default.html == historical.html


def test_an_observed_latest_status_change_invalidates_the_plan_under_historical_policy(setup):
    initial = prepare(setup, allow_historical=True)
    setup.connection.row["latest_registered"] = False
    locked = prepare(setup, allow_historical=True, lock_row=True)
    assert initial.plan_id != locked.plan_id
    assert "for update of f" in setup.connection.events[-1]


@pytest.mark.parametrize("policy", [None, 0, 1, "true"])
def test_non_boolean_programmatic_selection_cannot_enable_historical_recovery(setup, policy):
    with pytest.raises(RecoveryBlocked, match="explicit boolean"):
        prepare(setup, allow_historical=policy)
    assert setup.connection.events == []


@pytest.mark.parametrize("status", [None, 0, 1, "false"])
def test_unknown_latest_status_is_not_relabelled_historical(setup, status):
    setup.connection.row["latest_registered"] = status
    with pytest.raises(RecoveryBlocked, match="cannot be confirmed"):
        prepare(setup, allow_historical=True)


@pytest.mark.parametrize("field", ["has_documents", "has_chunks"])
def test_historical_policy_does_not_allow_reindexing_any_existing_material(setup, field):
    setup.connection.row.update(latest_registered=False, **{field: True})
    with pytest.raises(RecoveryBlocked, match="already partly indexed"):
        prepare(setup, allow_historical=True)


@pytest.mark.parametrize("change", ["attempt_count", "has_indexed_prose", "source", "settings"])
def test_historical_policy_preserves_current_snapshot_source_and_settings_gates(setup, monkeypatch, change):
    setup.connection.row["latest_registered"] = False
    if change == "source":
        setup.path.write_bytes(b"changed cached source")
    elif change == "settings":
        monkeypatch.setattr(operator.planner, "settings", replace(operator.settings, child_chunk_tokens=operator.settings.child_chunk_tokens + 1))
    elif change == "has_indexed_prose":
        setup.connection.row[change] = not setup.connection.row[change]
    else:
        setup.connection.row[change] += 1
    with pytest.raises(RecoveryBlocked):
        prepare(setup, allow_historical=True)
    assert setup.connection.ledger == {} and setup.calls == []


def test_historical_policy_cannot_expand_the_explicit_embedding_allowance(setup):
    setup.connection.row["latest_registered"] = False
    setup.budget = IngestionBudget(1, "1", "1", operator.settings.embed_model)
    with pytest.raises(RecoveryBlocked, match="allowance"):
        prepare(setup, allow_historical=True)
    assert setup.calls == []


def arguments(fixture, path):
    return ["--manifest", str(path), "--manifest-id", fixture.manifest["manifest_id"],
        "--entry-id", fixture.manifest["entries"][0]["entry_id"], "--max-embedding-tokens", "100000",
        "--max-embedding-usd", "1", "--embedding-usd-per-million", "1", "--embedding-model", operator.settings.embed_model]


def test_explicit_historical_cli_is_still_a_read_only_preview_without_execution(setup, monkeypatch, capsys):
    setup.connection.row["latest_registered"] = False
    path = setup.directory / "audit.json"; path.write_text(json.dumps(setup.manifest))
    options = []
    monkeypatch.setattr(operator.psycopg, "connect", lambda *args, **kwargs: options.append(kwargs["options"]) or setup.connection)
    monkeypatch.setattr(operator, "settings", replace(operator.settings, cache_dir=str(setup.directory)))
    monkeypatch.setattr(operator, "execute_recovery", lambda *args, **kwargs: pytest.fail("Preview called recovery"))
    operator.main([*arguments(setup, path), "--allow-historical"])
    result = json.loads(capsys.readouterr().out)
    assert (result["execute"], result["selection_policy"], result["latest_registered"]) == (False, "explicit_audited_original", False)
    assert "default_transaction_read_only=on" in options[0]
    assert setup.connection.ledger == {} and setup.calls == []


def test_cli_carries_the_same_historical_choice_into_the_locked_preclaim_callback(setup, monkeypatch, capsys):
    setup.connection.row["latest_registered"] = False
    path = setup.directory / "audit.json"; path.write_text(json.dumps(setup.manifest))
    monkeypatch.setattr(operator.psycopg, "connect", lambda *args, **kwargs: setup.connection)
    monkeypatch.setattr(operator, "register_vector", lambda connection: None)
    monkeypatch.setattr(operator, "settings", replace(operator.settings, cache_dir=str(setup.directory)))
    plan = prepare(setup, allow_historical=True)
    observed = []

    def execution_boundary(connection, initial, *, prepare, expected_plan_id, **kwargs):
        # This is only a callback probe: no ledger claim or provider exists.
        locked = prepare(connection, lock_row=True)
        observed.append((initial.plan_id, locked.plan_id, expected_plan_id, locked.details["selection_policy"]))
        return {"status": "callback_probe_only"}

    monkeypatch.setattr(operator, "execute_recovery", execution_boundary)
    operator.main([*arguments(setup, path), "--allow-historical", "--execute", "--plan-id", plan.plan_id,
        "--approval-id", "offline-callback-test", "--reason", "Offline callback probe only"])
    assert observed == [(plan.plan_id, plan.plan_id, plan.plan_id, "explicit_audited_original")]
    assert setup.connection.ledger == {} and setup.calls == []
    assert json.loads(capsys.readouterr().out)["status"] == "callback_probe_only"
