"""Fixed official Employment PDF reads in an isolated, bounded process.

Only transport failures and non-200 responses permit feed fallback. A fetched
document with an unsupported type, size, structure or text fails validation;
that evidence must never silently be replaced with a feed snapshot.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from api.services import economic_claims as claims

EMPLOYMENT_PDF_URL = "https://www.bls.gov/news.release/pdf/empsit.pdf"
MAX_PDF_BYTES = 2_000_000
MAX_PAGES = 45
MAX_TEXT_CHARS = 400_000
WORKER_TIMEOUT = 18


class EmploymentSourceUnavailable(Exception):
    """Transport or HTTP availability only, never a fetched-source defect."""


@dataclass(frozen=True)
class EmploymentDocument:
    pages: tuple[str, ...]
    sha256: str
    retrieved_at: datetime
    source_updated_at: str | None = None


def _download_pdf() -> tuple[bytes, str | None]:
    import requests

    started = time.monotonic()
    try:
        with requests.get(EMPLOYMENT_PDF_URL, timeout=(3, 6), stream=True, allow_redirects=False,
                          headers={"User-Agent": "FilingsAnalyst/0.1 official employment PDF reader"}) as response:
            if response.status_code != 200:
                raise EmploymentSourceUnavailable("The official Employment PDF cannot be reached.")
            if response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/pdf":
                raise ValueError("The fetched Employment source has an unsupported content type.")
            length = response.headers.get("Content-Length")
            if length and (not length.isdigit() or int(length) > MAX_PDF_BYTES):
                raise ValueError("The Employment PDF exceeds the declared download limit.")
            chunks, size = [], 0
            for chunk in response.iter_content(16_384):
                size += len(chunk)
                if size > MAX_PDF_BYTES or time.monotonic() - started > 10:
                    raise ValueError("The Employment PDF exceeded the download limits.")
                chunks.append(chunk)
            return b"".join(chunks), (response.headers.get("Last-Modified") or "")[:200] or None
    except requests.RequestException as error:
        raise EmploymentSourceUnavailable("The official Employment PDF transport failed.") from error


def _worker() -> None:
    import resource

    sys.addaudithook(claims._forbid_nested_processes)
    resource.setrlimit(resource.RLIMIT_CPU, (8, 8))
    try:
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
    except (OSError, ValueError):
        try:
            resource.setrlimit(resource.RLIMIT_DATA, (512 * 1024 * 1024, 512 * 1024 * 1024))
        except (OSError, ValueError):
            # macOS may reject both memory rlimits. Decoder/input/output caps
            # and the child's separate CPU/wall deadlines remain enforced.
            pass
    if sys.argv[-1] == "--download":
        try:
            content, updated = _download_pdf()
        except EmploymentSourceUnavailable:
            sys.stdout.write(json.dumps({"error": "source_unavailable"}))
            return
    elif sys.argv[-1] == "--extract":
        content, updated = sys.stdin.buffer.read(MAX_PDF_BYTES + 1), None
    else:
        raise ValueError("Unsupported Employment PDF worker operation.")
    pages = claims._extract_pdf(content, max_pages=MAX_PAGES,
                               max_text_chars=MAX_TEXT_CHARS, extraction_mode="plain")
    sys.stdout.write(json.dumps({"pages": pages, "sha256": hashlib.sha256(content).hexdigest(),
        "retrieved_at": datetime.now(timezone.utc).isoformat(), "source_updated_at": updated}))


def _document(output: bytes, content: bytes | None) -> EmploymentDocument:
    if len(output) > MAX_TEXT_CHARS * 6 + 5000:
        raise ValueError("The Employment PDF worker exceeded the output limit.")
    value = json.loads(output)
    if value == {"error": "source_unavailable"}:
        # No caller-supplied bytes can fail a network read. A malformed worker
        # response cannot disguise extraction failure as transport fallback.
        if content is not None:
            raise ValueError("An offline Employment PDF returned a transport error.")
        raise EmploymentSourceUnavailable("The official Employment PDF is unavailable.")
    if not isinstance(value, dict) or set(value) != {"pages", "sha256", "retrieved_at", "source_updated_at"}:
        raise ValueError("The Employment PDF worker returned an unsupported result.")
    pages, digest, updated = value["pages"], value["sha256"], value["source_updated_at"]
    if (not isinstance(pages, list) or not 1 <= len(pages) <= MAX_PAGES
            or any(not isinstance(page, str) for page in pages) or sum(map(len, pages)) > MAX_TEXT_CHARS):
        raise ValueError("The Employment PDF worker returned unsupported text.")
    if (not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or (content is not None and hashlib.sha256(content).hexdigest() != digest)):
        raise ValueError("The Employment PDF source fingerprint is invalid.")
    if updated is not None and (not isinstance(updated, str) or len(updated) > 200):
        raise ValueError("The Employment PDF source update header is invalid.")
    if not isinstance(value["retrieved_at"], str):
        raise ValueError("The Employment PDF retrieval clock is invalid.")
    retrieved = datetime.fromisoformat(value["retrieved_at"])
    if retrieved.tzinfo is None or retrieved.utcoffset() is None or retrieved > datetime.now(timezone.utc):
        raise ValueError("The Employment PDF retrieval clock is invalid.")
    return EmploymentDocument(tuple(pages), digest, retrieved, updated)


def read_employment_pdf(content: bytes | None = None) -> EmploymentDocument:
    """Read one fixed source, or isolate already-fetched bytes for offline checks."""
    if content is not None and len(content) > MAX_PDF_BYTES:
        raise ValueError("The Employment PDF exceeds the input limit.")
    if not claims._PDF_SLOTS.acquire(blocking=False):
        raise RuntimeError("The official PDF reader is busy. Retry shortly.")
    try:
        project = str(Path(__file__).resolve().parents[2])
        script = "import runpy,sys;sys.path.insert(0," + repr(project) + ");runpy.run_module('api.services.economic_employment_pdf_reader',run_name='__main__')"
        result = subprocess.run([sys.executable, "-I", "-c", script, "--extract" if content is not None else "--download"],
            input=content, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=WORKER_TIMEOUT,
            check=True, cwd=project)
        return _document(result.stdout, content)
    finally:
        claims._PDF_SLOTS.release()


if __name__ == "__main__":
    _worker()
