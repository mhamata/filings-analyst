"""Reproducibility metadata and collision-safe benchmark artifacts."""
from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _git(args: list[str], repository: Path) -> str | None:
    try:
        completed = subprocess.run(
            ["git", *args], cwd=repository, check=True, capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return completed.stdout.strip()


def git_metadata(repository: Path) -> dict[str, Any]:
    commit = _git(["rev-parse", "HEAD"], repository)
    status = _git(["status", "--porcelain"], repository)
    return {
        "commit": commit or "unknown",
        "dirty": True if status is None else bool(status),
    }


def benchmark_configuration(settings: Any) -> dict[str, Any]:
    """Capture only non-secret settings that affect benchmark behavior."""
    return {
        "models": {
            "generation": settings.gen_model,
            "analysis_and_judge": settings.fast_model,
            "embedding": settings.embed_model,
            "embedding_provider": settings.embed_provider,
        },
        "retrieval": {
            "dense_candidates": 30,
            "lexical_candidates": 30,
            "fused_candidates": 30,
            "rerank_candidates": 10,
            "rrf_constant": 60,
            "context_budget_tokens": settings.context_budget_tokens,
            "runtime_rerank_enabled": settings.use_rerank,
        },
        "chunking": {
            "child_tokens": settings.child_chunk_tokens,
            "child_overlap_tokens": settings.child_overlap_tokens,
            "parent_window_tokens": settings.parent_window_tokens,
        },
        "embedding_dimension": settings.embed_dim,
        "web_enrichment": False,
        "structured_generation": getattr(settings, "structured_generation", None),
    }


def run_metadata(
    *,
    repository: Path,
    dataset_hashes: dict[str, str],
    seed: int,
    mode: str,
    repeats: int,
    configuration: dict[str, Any],
    corpus_version: int | str | None,
    now: datetime | None = None,
) -> dict[str, Any]:
    timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return {
        "run_id": uuid.uuid4().hex,
        "timestamp": timestamp.isoformat().replace("+00:00", "Z"),
        "git": git_metadata(repository),
        "environment": {
            "python": platform.python_version(),
            "implementation": platform.python_implementation(),
            "platform": platform.platform(),
            "executable": Path(sys.executable).name,
        },
        "configuration": configuration,
        "corpus_version": corpus_version if corpus_version is not None else "unknown",
        "datasets": {name: {"sha256": digest}
                     for name, digest in sorted(dataset_hashes.items())},
        "seed": seed,
        "run_mode": mode,
        "repeat_count": repeats,
    }


def default_artifact_path(
    results_directory: Path,
    metadata: dict[str, Any],
) -> Path:
    timestamp = metadata["timestamp"].replace("-", "").replace(":", "")
    timestamp = timestamp.replace(".", "").replace("Z", "Z")
    commit = str(metadata["git"]["commit"])[:10]
    suffix = uuid.uuid4().hex[:8]
    return results_directory / (
        f"benchmark-{timestamp}-{commit}-{metadata['run_mode']}-{suffix}.json")


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    """Replace one owned artifact atomically; readers never see partial JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class BenchmarkArtifact:
    """Own a new artifact and maintain a small latest-run pointer."""

    def __init__(self, path: Path, *, overwrite: bool = False):
        self.path = path
        self.overwrite = overwrite
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and not overwrite:
            raise FileExistsError(
                f"refusing to overwrite existing benchmark: {path}; "
                "pass --overwrite for an intentional replacement")

    def write(self, payload: dict[str, Any]) -> None:
        write_json_atomic(self.path, payload)

    def update_latest_pointer(self) -> Path:
        pointer = self.path.parent / "benchmark-latest.json"
        write_json_atomic(pointer, {"artifact": self.path.name})
        return pointer
