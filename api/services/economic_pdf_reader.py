"""Read only the supported official agency PDFs in one bounded worker.

Source selection is an allowlisted name, never a caller-provided URL. Only
transport failures and non-200 responses permit fallback; fetched-source
validation failures remain errors. Each worker response retains its source key.
"""
from __future__ import annotations

import hashlib
import base64
import json
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Literal

from api.services import economic_claims as claims

Source = Literal["employment", "cpi", "ppi", "retail_sales", "durable_goods", "housing_starts"]
SOURCE_URLS = MappingProxyType({
    "employment": "https://www.bls.gov/news.release/pdf/empsit.pdf",
    "cpi": "https://www.bls.gov/news.release/pdf/cpi.pdf",
    "ppi": "https://www.bls.gov/news.release/pdf/ppi.pdf",
    "retail_sales": "https://www.census.gov/retail/marts/www/marts_current.pdf",
    "durable_goods": "https://www.census.gov/manufacturing/m3/adv/pdf/durgd.pdf",
    "housing_starts": "https://www.census.gov/construction/nrc/pdf/newresconst.pdf",
})
MAX_PDF_BYTES = 2_000_000
MAX_PAGES = 45
MAX_TEXT_CHARS = 400_000
WORKER_TIMEOUT = 18


class OfficialSourceUnavailable(Exception):
    """Transport or HTTP availability only, never a fetched-source defect."""


@dataclass(frozen=True)
class OfficialDocument:
    pages: tuple[str, ...]
    sha256: str
    retrieved_at: datetime
    source_updated_at: str | None = None
    source_bytes: bytes | None = None
    source_content_type: str | None = None


def _source_url(source: Source) -> str:
    if not isinstance(source, str) or source not in SOURCE_URLS:
        raise ValueError("Unsupported official agency PDF source.")
    return SOURCE_URLS[source]


def _download_pdf(source: Source) -> tuple[bytes, str | None, str]:
    import requests

    url = _source_url(source)
    started = time.monotonic()
    try:
        with requests.get(url, timeout=(3, 6), stream=True, allow_redirects=False,
                          headers={"User-Agent": "FilingsAnalyst/0.1 official agency PDF reader"}) as response:
            if response.status_code != 200:
                raise OfficialSourceUnavailable("The official agency PDF cannot be reached.")
            if response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/pdf":
                raise ValueError("The fetched agency source has an unsupported content type.")
            length = response.headers.get("Content-Length")
            if length and (not length.isdigit() or int(length) > MAX_PDF_BYTES):
                raise ValueError("The agency PDF exceeds the declared download limit.")
            chunks, size = [], 0
            for chunk in response.iter_content(16_384):
                size += len(chunk)
                if size > MAX_PDF_BYTES or time.monotonic() - started > 10:
                    raise ValueError("The agency PDF exceeded the download limits.")
                chunks.append(chunk)
            return (b"".join(chunks), (response.headers.get("Last-Modified") or "")[:200] or None,
                    response.headers["Content-Type"])
    except requests.RequestException as error:
        raise OfficialSourceUnavailable("The official agency PDF transport failed.") from error


def _worker() -> None:
    import resource

    # Validate the fixed source and operation before admitting any source read.
    if len(sys.argv) != 3 or sys.argv[2] not in {"--download", "--extract"}:
        raise ValueError("Unsupported official agency PDF worker operation.")
    source, operation = sys.argv[1:]
    _source_url(source)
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
    if operation == "--download":
        try:
            content, updated, content_type = _download_pdf(source)
        except OfficialSourceUnavailable:
            sys.stdout.write(json.dumps({"source": source, "error": "source_unavailable"}))
            return
    else:
        content, updated, content_type = sys.stdin.buffer.read(MAX_PDF_BYTES + 1), None, None
    pages = claims._extract_pdf(content, max_pages=MAX_PAGES,
                               max_text_chars=MAX_TEXT_CHARS, extraction_mode="plain")
    sys.stdout.write(json.dumps({"source": source, "pages": pages, "sha256": hashlib.sha256(content).hexdigest(),
        "retrieved_at": datetime.now(timezone.utc).isoformat(), "source_updated_at": updated,
        "source_bytes_base64": base64.b64encode(content).decode("ascii"), "source_content_type": content_type}))


def _document(output: bytes, content: bytes | None, source: Source) -> OfficialDocument:
    _source_url(source)
    value = claims._load_worker_json(output, max_text_chars=MAX_TEXT_CHARS)
    if value == {"source": source, "error": "source_unavailable"}:
        # No caller-supplied bytes can fail a network read. A malformed worker
        # response cannot disguise extraction failure as transport fallback.
        if content is not None:
            raise ValueError("An offline agency PDF returned a transport error.")
        raise OfficialSourceUnavailable("The official agency PDF is unavailable.")
    if (not isinstance(value, dict)
            or set(value) != {"source", "pages", "sha256", "retrieved_at", "source_updated_at", "source_bytes_base64", "source_content_type"}
            or value["source"] != source):
        raise ValueError("The agency PDF worker returned an unsupported or mismatched source result.")
    pages, digest, updated = value["pages"], value["sha256"], value["source_updated_at"]
    if (not isinstance(pages, list) or not 1 <= len(pages) <= MAX_PAGES
            or any(not isinstance(page, str) for page in pages) or sum(map(len, pages)) > MAX_TEXT_CHARS):
        raise ValueError("The agency PDF worker returned unsupported text.")
    source_bytes = claims._validated_source_bytes(value, content)
    if updated is not None and (not isinstance(updated, str) or len(updated) > 200):
        raise ValueError("The agency PDF source update header is invalid.")
    if not isinstance(value["retrieved_at"], str):
        raise ValueError("The agency PDF retrieval clock is invalid.")
    retrieved = datetime.fromisoformat(value["retrieved_at"])
    if retrieved.tzinfo is None or retrieved.utcoffset() is None or retrieved > datetime.now(timezone.utc):
        raise ValueError("The agency PDF retrieval clock is invalid.")
    return OfficialDocument(tuple(pages), digest, retrieved, updated, source_bytes, value["source_content_type"])


def read_official_pdf(source: Source, content: bytes | None = None) -> OfficialDocument:
    """Read a fixed source or isolate its already-fetched bytes for offline checks."""
    _source_url(source)
    if content is not None and (not isinstance(content, bytes) or len(content) > MAX_PDF_BYTES):
        raise ValueError("The agency PDF exceeds the input limit.")
    if not claims._PDF_SLOTS.acquire(blocking=False):
        raise RuntimeError("The official PDF reader is busy. Retry shortly.")
    try:
        project = str(Path(__file__).resolve().parents[2])
        script = "import runpy,sys;sys.path.insert(0," + repr(project) + ");runpy.run_module('api.services.economic_pdf_reader',run_name='__main__')"
        result = subprocess.run([sys.executable, "-I", "-c", script, source, "--extract" if content is not None else "--download"],
            input=content, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=WORKER_TIMEOUT,
            check=True, cwd=project)
        return _document(result.stdout, content, source)
    finally:
        claims._PDF_SLOTS.release()


if __name__ == "__main__":
    _worker()
