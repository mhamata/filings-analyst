"""EDGAR access: rate-limited, disk-cached, framework-free.

Two design decisions carry everything here (PRD Section 7.3):

1. A token bucket instead of time.sleep between calls. Sleeping works for one
   thread and silently breaks the moment a backfill runs beside the watcher.
   The bucket enforces the SEC's courtesy limit globally, whoever is calling.
2. A disk cache keyed by URL. Filings never change once filed, so those bytes
   cache forever; only the index endpoints (submissions, companyfacts, ticker
   map) change and get a short TTL. Every re-download avoided is time and risk.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Iterator, Protocol

import requests

try:
    import fcntl
except ImportError:  # pragma: no cover - production and CI run on Unix
    fcntl = None

from fa.config import settings
from fa.sec_rate_limit import TokenBucket, get_global_sec_limiter

SEC_WWW = "https://www.sec.gov"
SEC_DATA = "https://data.sec.gov"

DAY_SECONDS = 86400
HOUR_SECONDS = 3600


class RequestLimiter(Protocol):
    def take(self) -> None: ...


class EdgarRequestError(RuntimeError):
    """A retryable SEC request exhausted its bounded attempt budget."""

    transient = True


def parse_acceptance_datetime(value: Any) -> datetime | None:
    """Parse an SEC acceptanceDateTime without guessing a missing timezone."""
    if not isinstance(value, str) or not value.strip():
        return None
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = f"{normalized[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        # The SEC currently publishes UTC offsets. Treat malformed/legacy
        # timezone-free values as unmeasured rather than inventing an offset.
        return None
    return parsed.astimezone(timezone.utc)


_CONTACT_EMAIL_RE = re.compile(r"\b[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+\b")


def validate_sec_user_agent(user_agent: str) -> str:
    """Validate the descriptive contact string required for SEC automation."""
    normalized = user_agent.strip()
    if len(normalized) < 8 or not _CONTACT_EMAIL_RE.search(normalized):
        raise ValueError(
            "SEC_USER_AGENT must identify the application and include a contact email"
        )
    return normalized


def _retry_after_seconds(value: str | None, *, now: float) -> float | None:
    """Parse Retry-After seconds or HTTP-date, returning None when invalid."""
    if not value:
        return None
    try:
        return max(0.0, float(value.strip()))
    except ValueError:
        pass
    try:
        retry_at = parsedate_to_datetime(value)
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=timezone.utc)
        current = datetime.fromtimestamp(now, tz=timezone.utc)
        return max(0.0, (retry_at - current).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


class EdgarClient:
    """Everything the pipeline needs from EDGAR, and nothing else."""

    EXHIBIT_99_1_RE = re.compile(
        r"(?:ex|exhibit)[-_.]?99[-_.]?1(?=[-_.]|$)", re.IGNORECASE
    )
    EXHIBIT_99_RE = re.compile(r"(?:ex|exhibit)[-_.]?99", re.IGNORECASE)
    QUARTERLY_PRESS_RELEASE_RE = re.compile(
        r"(?:^|[-_.])q[1-4]fy\d{2,4}pr(?=[-_.]|$)", re.IGNORECASE
    )
    # fa/ingest_backend.py sets this outside FA_INGEST=python so the Rust
    # shadow sees the exact bytes each parsed JSON document came from. It only
    # observes: it is called after a successful parse and returns nothing.
    _json_tap: Callable[[str, bytes], None] | None = None

    def __init__(self, user_agent: str = settings.sec_user_agent,
                 cache_dir: str = settings.cache_dir, *,
                 limiter: RequestLimiter | None = None,
                 session: requests.Session | None = None,
                 sleep=time.sleep,
                 wall_clock=time.time):
        user_agent = validate_sec_user_agent(user_agent)
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": user_agent,
                                     "Accept-Encoding": "gzip, deflate"})
        self.bucket = limiter or get_global_sec_limiter()
        self._sleep = sleep
        self._wall_clock = wall_clock
        self.cache = Path(cache_dir)
        self.cache.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------- low level --

    def _cache_path(self, url: str) -> Path:
        return self.cache / hashlib.sha256(url.encode()).hexdigest()

    @staticmethod
    def _cache_metadata_path(path: Path) -> Path:
        return path.with_name(f"{path.name}.meta.json")

    @staticmethod
    def _sha256(content: bytes) -> str:
        return hashlib.sha256(content).hexdigest()

    @staticmethod
    @contextmanager
    def _cache_lock(path: Path):
        """Serialize publication of each content/metadata pair across workers."""
        lock_path = path.with_name(f"{path.name}.lock")
        with lock_path.open("a+b") as lock_file:
            if fcntl is not None:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                if fcntl is not None:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    @staticmethod
    def _atomic_write(path: Path, content: bytes) -> None:
        """Durably replace one cache file without exposing partial bytes."""
        descriptor, temporary_name = tempfile.mkstemp(
            dir=path.parent, prefix=f".{path.name}.tmp-"
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_path, path)
        except Exception:
            # This only removes a private, incomplete temporary file. The
            # previously published cache entry remains untouched.
            temporary_path.unlink(missing_ok=True)
            raise

    def _write_cache(
        self, path: Path, url: str, content: bytes, response: requests.Response
    ) -> None:
        fetched_at = datetime.fromtimestamp(
            self._wall_clock(), tz=timezone.utc
        ).isoformat()
        metadata = {
            "url": url,
            "fetched_at": fetched_at,
            "sha256": self._sha256(content),
            "status": response.status_code,
            "validators": {
                key: value
                for key, value in {
                    "etag": response.headers.get("ETag"),
                    "last_modified": response.headers.get("Last-Modified"),
                    "content_type": response.headers.get("Content-Type"),
                    "content_length": response.headers.get("Content-Length"),
                }.items()
                if value is not None
            },
        }
        with self._cache_lock(path):
            self._atomic_write(path, content)
            self._atomic_write(
                self._cache_metadata_path(path),
                json.dumps(metadata, sort_keys=True, separators=(",", ":")).encode("utf-8"),
            )

    def _adopt_legacy_cache(self, path: Path, url: str, content: bytes) -> dict:
        """Add an audit record to caches written by earlier app versions."""
        fetched_at = datetime.fromtimestamp(
            path.stat().st_mtime, tz=timezone.utc
        ).isoformat()
        metadata = {
            "url": url,
            "fetched_at": fetched_at,
            "sha256": self._sha256(content),
            "status": 200,
            "validators": {},
            "adopted_legacy_entry": True,
        }
        self._atomic_write(
            self._cache_metadata_path(path),
            json.dumps(metadata, sort_keys=True, separators=(",", ":")).encode("utf-8"),
        )
        return metadata

    def _quarantine_cache(self, path: Path) -> None:
        """Move a corrupt cache pair aside for inspection instead of deleting it."""
        quarantine_id = uuid.uuid4().hex
        for candidate in (path, self._cache_metadata_path(path)):
            if candidate.exists():
                os.replace(
                    candidate,
                    candidate.with_name(f"{candidate.name}.corrupt-{quarantine_id}"),
                )

    def _read_cache(self, path: Path, url: str) -> tuple[bytes, dict] | None:
        with self._cache_lock(path):
            if not path.exists():
                return None
            try:
                content = path.read_bytes()
                metadata_path = self._cache_metadata_path(path)
                if metadata_path.exists():
                    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                else:
                    metadata = self._adopt_legacy_cache(path, url, content)
                if (
                    not isinstance(metadata, dict)
                    or metadata.get("url") != url
                    or metadata.get("status") != 200
                    or metadata.get("sha256") != self._sha256(content)
                    or not isinstance(metadata.get("fetched_at"), str)
                ):
                    raise ValueError("cache metadata does not match cached content")
                datetime.fromisoformat(metadata["fetched_at"])
                return content, metadata
            except (
                OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError
            ):
                self._quarantine_cache(path)
                return None

    @staticmethod
    def _cache_age_seconds(metadata: dict, *, now: float) -> float:
        fetched_at = datetime.fromisoformat(metadata["fetched_at"])
        if fetched_at.tzinfo is None:
            fetched_at = fetched_at.replace(tzinfo=timezone.utc)
        return max(0.0, now - fetched_at.timestamp())

    def get(self, url: str, ttl_seconds: int | None = None, retries: int = 4) -> bytes:
        """GET with cache. ttl_seconds=None means cache forever (immutable filings)."""
        if retries < 1:
            raise ValueError("retries must be at least one")
        path = self._cache_path(url)
        cached = self._read_cache(path, url)
        if cached is not None:
            content, metadata = cached
            try:
                age = self._cache_age_seconds(metadata, now=self._wall_clock())
            except (ValueError, TypeError, OverflowError):
                self._quarantine_cache(path)
            else:
                if ttl_seconds is None or age < ttl_seconds:
                    return content

        backoff = 1.0
        retryable_statuses = {403, 429, 500, 502, 503, 504}
        last_error: Exception | None = None
        for attempt in range(retries):
            self.bucket.take()
            try:
                response = self.session.get(url, timeout=60)
            except (requests.ConnectionError, requests.Timeout) as error:
                last_error = error
                if attempt == retries - 1:
                    break
                self._sleep(min(backoff, 30.0))
                backoff = min(backoff * 2.0, 30.0)
                continue
            if response.status_code == 200:
                if not response.content:
                    last_error = ValueError("EDGAR returned an empty response")
                    if attempt == retries - 1:
                        break
                    self._sleep(min(backoff, 30.0))
                    backoff = min(backoff * 2.0, 30.0)
                    continue
                self._write_cache(path, url, response.content, response)
                return response.content
            if response.status_code in retryable_statuses:
                last_error = requests.HTTPError(
                    f"EDGAR returned retryable status {response.status_code}",
                    response=response,
                )
                if attempt == retries - 1:
                    break
                retry_after = _retry_after_seconds(
                    response.headers.get("Retry-After"), now=self._wall_clock()
                )
                delay = retry_after if retry_after is not None else backoff
                self._sleep(min(delay, 120.0))
                backoff = min(backoff * 2.0, 30.0)
                continue
            response.raise_for_status()
        raise EdgarRequestError(
            f"EDGAR request failed after {retries} attempts: {url}"
        ) from last_error

    def get_json(self, url: str, ttl_seconds: int | None = None) -> Any:
        path = self._cache_path(url)
        last_error: json.JSONDecodeError | UnicodeDecodeError | None = None
        for _attempt in range(2):
            raw = self.get(url, ttl_seconds)
            try:
                parsed = json.loads(raw)
            except (json.JSONDecodeError, UnicodeDecodeError) as error:
                last_error = error
                with self._cache_lock(path):
                    self._quarantine_cache(path)
            else:
                if self._json_tap is not None:
                    self._json_tap(url, raw)
                return parsed
        raise EdgarRequestError("EDGAR returned invalid JSON content") from last_error

    # ----------------------------------------------------------- identifiers --

    def ticker_map(self) -> dict[str, dict]:
        """ticker -> {cik, name}. Refreshed daily."""
        data = self.get_json(f"{SEC_WWW}/files/company_tickers.json",
                             ttl_seconds=DAY_SECONDS)
        return {row["ticker"].upper(): {"cik": int(row["cik_str"]), "name": row["title"]}
                for row in data.values()}

    @staticmethod
    def cik10(cik: int | str) -> str:
        return f"{int(cik):010d}"

    # -------------------------------------------------------------- filings --

    def submissions(self, cik: int) -> dict:
        """Full filing history. Recent filings inline; older pages merged in."""
        base = self.get_json(f"{SEC_DATA}/submissions/CIK{self.cik10(cik)}.json",
                             ttl_seconds=HOUR_SECONDS)
        recent = base["filings"]["recent"]
        for extra in base["filings"].get("files", []):
            page = self.get_json(f"{SEC_DATA}/submissions/{extra['name']}",
                                 ttl_seconds=DAY_SECONDS)
            for key, values in page.items():
                if isinstance(values, list) and key in recent:
                    recent[key].extend(values)
        return base

    def iter_filings(self, cik: int, forms: set[str],
                     since: str | None = None) -> Iterator[dict]:
        """Yield one dict per filing of the requested forms, newest first."""
        submissions = self.submissions(cik)
        recent = submissions["filings"]["recent"]
        count = len(recent["accessionNumber"])
        for i in range(count):
            form = recent["form"][i]
            if form not in forms:
                continue
            if since and recent["filingDate"][i] < since:
                continue
            yield {
                "cik": cik,
                "name": submissions.get("name"),
                "accession": recent["accessionNumber"][i],
                "form": form,
                "filing_date": recent["filingDate"][i],
                "acceptance_datetime": parse_acceptance_datetime(
                    recent.get("acceptanceDateTime", [None] * count)[i]
                ),
                "report_date": recent["reportDate"][i] or None,
                "primary_doc": recent["primaryDocument"][i],
                "items": recent.get("items", [""] * count)[i],
                "is_xbrl": bool(recent.get("isXBRL", [0] * count)[i]),
            }

    def filing_index(self, cik: int, accession: str) -> list[dict]:
        """Every file inside one filing's folder on EDGAR."""
        folder = accession.replace("-", "")
        index = self.get_json(
            f"{SEC_WWW}/Archives/edgar/data/{int(cik)}/{folder}/index.json")
        return index["directory"]["item"]

    @staticmethod
    def document_url(cik: int, accession: str, filename: str) -> str:
        folder = accession.replace("-", "")
        return f"{SEC_WWW}/Archives/edgar/data/{int(cik)}/{folder}/{filename}"

    def document(self, cik: int, accession: str, filename: str) -> str:
        raw = self.get(self.document_url(cik, accession, filename))  # immutable
        return raw.decode("utf-8", errors="replace")

    def find_press_release(self, cik: int, accession: str) -> str | None:
        """Return an earnings-release HTML exhibit from an 8-K, if present."""
        candidates: list[tuple[int, str]] = []
        for item in self.filing_index(cik, accession):
            name = str(item.get("name") or "")
            metadata = " ".join(
                str(item.get(key) or "")
                for key in (
                    "document_type", "documentType", "exhibit_type", "exhibitType",
                    "description", "title", "type",
                )
            )
            is_html = name.lower().endswith((".htm", ".html")) or (
                str(item.get("type") or "").lower() == "text/html"
            )
            if not name or not is_html:
                continue
            if re.search(
                r"\b(?:EX|EXHIBIT)[-_. ]?99\.1\b", metadata, re.IGNORECASE
            ):
                rank = 0
            elif re.search(
                r"\b(?:EX|EXHIBIT)[-_. ]?99(?:\b|\.)", metadata, re.IGNORECASE
            ):
                rank = 1
            elif re.search(r"\b(?:earnings|press)\s+release\b", metadata, re.IGNORECASE):
                rank = 2
            elif self.EXHIBIT_99_1_RE.search(name):
                rank = 3
            elif self.EXHIBIT_99_RE.search(name):
                rank = 4
            elif self.QUARTERLY_PRESS_RELEASE_RE.search(name):
                rank = 5
            else:
                continue
            candidates.append((rank, name))
        if not candidates:
            return None
        return min(candidates, key=lambda item: (item[0], item[1]))[1]

    # ----------------------------------------------------------------- xbrl --

    def companyfacts(self, cik: int) -> dict:
        """Every tagged XBRL fact for one company (Tier 1 source)."""
        return self.get_json(f"{SEC_DATA}/api/xbrl/companyfacts/CIK{self.cik10(cik)}.json",
                             ttl_seconds=HOUR_SECONDS)

    # ------------------------------------------------------- full-text search --

    def fulltext_search(self, query: str, forms: list[str] | None = None,
                        size: int = 5) -> list[dict]:
        """EDGAR full-text search (efts.sec.gov): discovery across ALL filers.

        This is the agent's "web search", deliberately scoped to the one corpus
        whose contents are authoritative. Returns filing pointers, not text;
        the agent follows up through ingestion or the ingested chunks.
        """
        from urllib.parse import urlencode
        params = {"q": f'"{query}"' if " " in query and '"' not in query else query}
        if forms:
            params["forms"] = ",".join(forms)
        raw = self.get(f"https://efts.sec.gov/LATEST/search-index?{urlencode(params)}",
                       ttl_seconds=HOUR_SECONDS)
        hits = json.loads(raw).get("hits", {}).get("hits", [])[:size]
        results = []
        for hit in hits:
            source = hit.get("_source", {})
            names = source.get("display_names") or [""]
            results.append({
                "company": names[0].split("(CIK")[0].strip(),
                "form": source.get("root_forms", [source.get("file_type", "?")])[0]
                        if source.get("root_forms") else source.get("file_type", "?"),
                "filed": source.get("file_date"),
                "accession": source.get("adsh"),
            })
        return results
