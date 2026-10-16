"""One bounded HTTP read from a free public data publisher.

Every market-data window (GC, ECST, FXC and later COT, NRG, WMAC) reads its
publisher through ``read``: fixed timeouts and an overall deadline, a byte
limit, no redirects, and a few sockets per publisher. Failures raise
``SourceError`` with a message that is safe to show: it never carries a key,
a query string or the publisher's error body.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import requests

USER_AGENT = "FilingsAnalyst/0.1 public market-data reader"
DEFAULT_MAX_BYTES = 2_000_000
DEFAULT_DEADLINE = 10.0
# Longest wait for the next bytes of an answer; a caller reading a slow page
# off the request path may allow more.
DEFAULT_READ_TIMEOUT = 8.0
# A slot is waited for, not skipped: a cold five-year chart needs several
# yearly files, and a short wait beats a spurious "unavailable".
SLOT_WAIT_SECONDS = 4.0
_SLOTS_PER_PUBLISHER = 3
_slots: dict[str, threading.BoundedSemaphore] = {}
_slots_guard = threading.Lock()


class SourceError(RuntimeError):
    """A publisher read failed; ``str(error)`` is safe to display."""


@dataclass(frozen=True)
class Fetched:
    body: bytes
    retrieved_at: datetime
    content_type: str | None


def _slot(publisher: str) -> threading.BoundedSemaphore:
    with _slots_guard:
        return _slots.setdefault(publisher, threading.BoundedSemaphore(_SLOTS_PER_PUBLISHER))


def read(publisher: str, label: str, url: str, *, params: dict[str, Any] | None = None,
         json_body: dict[str, Any] | None = None, max_bytes: int = DEFAULT_MAX_BYTES,
         deadline: float = DEFAULT_DEADLINE, accept: str | None = None,
         read_timeout: float = DEFAULT_READ_TIMEOUT) -> Fetched:
    """GET (or POST ``json_body``) ``url`` and return its bytes within the limits.

    ``label`` names the feed in messages ("Treasury feed"). The caller passes
    its own fixed URL; nothing here follows a redirect to another host.
    """
    slot = _slot(publisher)
    if not slot.acquire(timeout=SLOT_WAIT_SECONDS):
        raise SourceError(f"{label} is busy; retry shortly")
    try:
        return _download(label, url, params, json_body, max_bytes, deadline, accept, read_timeout)
    finally:
        slot.release()


def _download(label: str, url: str, params: dict[str, Any] | None, json_body: dict[str, Any] | None,
              max_bytes: int, deadline: float, accept: str | None, read_timeout: float) -> Fetched:
    retrieved_at = datetime.now(timezone.utc)
    started = time.monotonic()
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    try:
        request = requests.post if json_body is not None else requests.get
        extra = {"json": json_body} if json_body is not None else {}
        with request(url, params=params, headers=headers, timeout=(3, min(read_timeout, deadline)),
                     stream=True, allow_redirects=False, **extra) as response:
            if response.status_code != 200:
                raise SourceError(f"{label} unavailable (HTTP {response.status_code})")
            chunks: list[bytes] = []
            size = 0
            for chunk in response.iter_content(16_384):
                size += len(chunk)
                if size > max_bytes:
                    raise SourceError(f"{label} answer exceeded the download limit")
                if time.monotonic() - started > deadline:
                    raise SourceError(f"{label} answered too slowly")
                chunks.append(chunk)
            content_type = response.headers.get("Content-Type")
            return Fetched(b"".join(chunks), retrieved_at, content_type)
    except requests.RequestException as error:
        # The exception text can echo the full URL; only its class is kept.
        raise SourceError(f"{label} could not be reached ({type(error).__name__})") from None
