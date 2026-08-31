"""Benchmark artifacts carry reproducibility data and resist stale overwrite."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from eval.provenance import (
    BenchmarkArtifact,
    benchmark_configuration,
    default_artifact_path,
    run_metadata,
)


def _settings() -> SimpleNamespace:
    return SimpleNamespace(
        gen_model="generation-model",
        fast_model="judge-model",
        embed_model="embedding-model",
        embed_provider="openai",
        context_budget_tokens=6000,
        use_rerank=True,
        child_chunk_tokens=350,
        child_overlap_tokens=50,
        parent_window_tokens=1500,
        embed_dim=1536,
    )


def test_metadata_records_release_identity_runtime_and_dataset_hashes(tmp_path):
    metadata = run_metadata(
        repository=tmp_path,
        dataset_hashes={"golden_numeric.jsonl": "abc123"},
        seed=11,
        mode="full",
        repeats=3,
        configuration=benchmark_configuration(_settings()),
        corpus_version=None,
        now=datetime(2026, 8, 30, 12, 0, tzinfo=timezone.utc),
    )

    assert metadata["timestamp"] == "2026-08-30T12:00:00Z"
    assert len(metadata["run_id"]) == 32
    assert metadata["git"] == {"commit": "unknown", "dirty": True}
    assert metadata["corpus_version"] == "unknown"
    assert metadata["datasets"]["golden_numeric.jsonl"]["sha256"] == "abc123"
    assert metadata["configuration"]["models"]["generation"] == "generation-model"
    assert metadata["run_mode"] == "full"
    assert metadata["repeat_count"] == 3


def test_timestamped_artifact_updates_pointer_and_refuses_stale_overwrite(tmp_path):
    metadata = {
        "timestamp": "2026-08-30T12:00:00Z",
        "git": {"commit": "a" * 40},
        "run_mode": "full",
    }
    path = default_artifact_path(tmp_path, metadata)
    artifact = BenchmarkArtifact(path)
    artifact.write({"schema_version": 2})
    pointer = artifact.update_latest_pointer()

    assert json.loads(pointer.read_text()) == {"artifact": path.name}
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        BenchmarkArtifact(path)


def test_explicit_overwrite_must_be_opted_in(tmp_path):
    path = tmp_path / "benchmark-custom.json"
    path.write_text('{"old": true}\n')

    artifact = BenchmarkArtifact(path, overwrite=True)
    artifact.write({"old": False})

    assert json.loads(path.read_text()) == {"old": False}
