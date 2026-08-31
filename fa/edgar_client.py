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
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Iterator, Protocol

import requests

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

    EXHIBIT_99_RE = re.compile(r"ex[-_.]?99", re.IGNORECASE)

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

    def get(self, url: str, ttl_seconds: int | None = None, retries: int = 4) -> bytes:
        """GET with cache. ttl_seconds=None means cache forever (immutable filings)."""
        if retries < 1:
            raise ValueError("retries must be at least one")
        path = self._cache_path(url)
        if path.exists():
            age = time.time() - path.stat().st_mtime
            if ttl_seconds is None or age < ttl_seconds:
                return path.read_bytes()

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
                path.write_bytes(response.content)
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
        return json.loads(self.get(url, ttl_seconds))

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
        """For an earnings 8-K, the EX-99.1 press release filename, if present."""
        html_files = [f["name"] for f in self.filing_index(cik, accession)
                      if f["name"].lower().endswith(".htm")]
        candidates = [name for name in html_files if self.EXHIBIT_99_RE.search(name)]
        return sorted(candidates)[0] if candidates else None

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
