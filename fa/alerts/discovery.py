"""Discover new SEC filings for alerts, without ingesting anything.

Two sources feed one ledger, ``discovered_filings`` (sql/018), deduplicated by
accession with ``discovered_at`` set at first sight:

1. The EDGAR current-filings Atom feed: one request per form prefix (8-K,
   10-Q, 10-K) per poll, for all filers. Each entry gives the accession, the
   filer CIK, the form, the acceptance time (``<updated>``, which equals the
   submissions ``acceptanceDateTime``: verified 2026-10-15 on
   0001171843-26-006660, 13:27:28-04:00 against 17:27:28Z) and the 8-K items.
2. The per-company submissions JSON, every 15 minutes, for the CIKs with
   active rules. It is authoritative for ``acceptanceDateTime`` and ``items``
   and fills anything the feed missed.

Discovery never touches the corpus ``filings`` table, never widens the
watcher's ``_is_eligible_filing`` and never ingests, so ingest cost is
unchanged (PHASE-8-SPEC scope limits).
"""
from __future__ import annotations

import html
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Protocol
from urllib.parse import urlencode
from xml.etree import ElementTree

from fa.alerts.items import parse_items
from fa.alerts.settings import FEED_COUNT, SUBMISSIONS_LOOKBACK_DAYS

SEC_WWW = "https://www.sec.gov"
SEC_DATA = "https://data.sec.gov"
ATOM = "{http://www.w3.org/2005/Atom}"
SOURCE_FEED = "current_feed"
SOURCE_SUBMISSIONS = "submissions"
SOURCES = (SOURCE_FEED, SOURCE_SUBMISSIONS)

_ACCESSION_RE = re.compile(r"\b(\d{10}-\d{2}-\d{6})\b")
_TITLE_RE = re.compile(r"^\s*(?P<form>[^\s].*?)\s+-\s+(?P<name>.*?)\s+\((?P<cik>\d{1,10})\)\s+\((?P<role>[^)]*)\)\s*$")
_FEED_ITEM_RE = re.compile(r"\bItem\s+(\d\.\d{2})\b", re.IGNORECASE)
# The feed is a few hundred kilobytes; anything far larger is not the feed.
MAX_FEED_BYTES = 8 * 1024 * 1024


class FeedFormatError(ValueError):
    """The response is not the EDGAR current-filings Atom feed."""


class JsonClient(Protocol):
    def get(self, url: str, ttl_seconds: int | None = None, retries: int = 4) -> bytes: ...
    def get_json(self, url: str, ttl_seconds: int | None = None) -> Any: ...


@dataclass(frozen=True)
class Discovered:
    """One filing as a discovery source saw it."""

    accession: str
    cik: int
    form: str
    accepted_at: datetime | None
    items: tuple[str, ...] = ()
    ciks: tuple[int, ...] = ()
    company_name: str | None = None
    primary_url: str | None = None
    filing_date: date | None = None

    def all_ciks(self) -> tuple[int, ...]:
        return tuple(dict.fromkeys((self.cik, *self.ciks)))


@dataclass
class DiscoveryResult:
    source: str
    seen: int = 0
    inserted: int = 0
    sec_requests: int = 0
    errors: list[dict] = field(default_factory=list)


def current_feed_url(form: str, count: int = FEED_COUNT) -> str:
    query = urlencode({"action": "getcurrent", "type": form, "company": "", "dateb": "",
                       "owner": "include", "start": 0, "count": count, "output": "atom"})
    return f"{SEC_WWW}/cgi-bin/browse-edgar?{query}"


def submissions_url(cik: int) -> str:
    return f"{SEC_DATA}/submissions/CIK{int(cik):010d}.json"


def _parse_time(value: str | None) -> datetime | None:
    if not value or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        # A time without an offset is not guessed (DECISIONS §4: unmeasured).
        return None
    return parsed.astimezone(timezone.utc)


def parse_current_feed(raw: bytes) -> list[Discovered]:
    """Parse the current-filings Atom feed into one record per accession.

    A filing with co-registrants appears once per filer; their CIKs are merged
    into ``ciks`` so a rule on any of them matches. Entries that lack an
    accession, a CIK or a form are dropped, never guessed."""
    if len(raw) > MAX_FEED_BYTES:
        raise FeedFormatError("the feed response is larger than expected")
    head = raw[:2048].lower()
    if b"<!doctype" in head or b"<!entity" in raw.lower():
        # The SEC feed has no DTD; refusing one keeps entity expansion out.
        raise FeedFormatError("the feed response declares a DTD")
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError as error:
        raise FeedFormatError(f"the feed response is not XML: {error}") from error
    if root.tag != f"{ATOM}feed":
        raise FeedFormatError("the response is not an Atom feed")
    merged: dict[str, Discovered] = {}
    for entry in root.findall(f"{ATOM}entry"):
        record = _feed_entry(entry)
        if record is None:
            continue
        previous = merged.get(record.accession)
        if previous is None:
            merged[record.accession] = record
            continue
        merged[record.accession] = Discovered(
            accession=previous.accession, cik=previous.cik, form=previous.form,
            accepted_at=previous.accepted_at or record.accepted_at,
            items=previous.items or record.items,
            ciks=tuple(dict.fromkeys((*previous.all_ciks(), *record.all_ciks()))),
            company_name=previous.company_name, primary_url=previous.primary_url,
            filing_date=previous.filing_date or record.filing_date)
    return list(merged.values())


def _feed_entry(entry: ElementTree.Element) -> Discovered | None:
    title = (entry.findtext(f"{ATOM}title") or "").strip()
    match = _TITLE_RE.match(title)
    category = entry.find(f"{ATOM}category")
    form = (category.get("term") if category is not None else None) or (match and match.group("form"))
    identifier = entry.findtext(f"{ATOM}id") or ""
    summary_html = entry.findtext(f"{ATOM}summary") or ""
    summary = html.unescape(summary_html)
    accession_match = _ACCESSION_RE.search(identifier) or _ACCESSION_RE.search(summary)
    if not match or not form or not accession_match:
        return None
    link = entry.find(f"{ATOM}link")
    href = link.get("href") if link is not None else None
    filed = re.search(r"Filed:\s*</b>\s*(\d{4}-\d{2}-\d{2})", summary)
    items = tuple(parse_items(_FEED_ITEM_RE.findall(summary))) if form.upper().startswith("8-K") else ()
    cik = int(match.group("cik"))
    return Discovered(
        accession=accession_match.group(1), cik=cik, form=form.strip().upper(),
        accepted_at=_parse_time(entry.findtext(f"{ATOM}updated")), items=items, ciks=(cik,),
        company_name=html.unescape(match.group("name")).strip() or None,
        primary_url=href if href and href.startswith(SEC_WWW + "/") else None,
        filing_date=date.fromisoformat(filed.group(1)) if filed else None)


def parse_submissions(payload: dict, cik: int, forms: Iterable[str], *,
                      since: date) -> list[Discovered]:
    """The recent filings of the given form prefixes, filed on or after ``since``.

    ``forms`` are prefixes as the feed uses them: ``8-K`` keeps ``8-K/A``."""
    prefixes = tuple(forms)
    recent = (payload.get("filings") or {}).get("recent") or {}
    accessions = recent.get("accessionNumber") or []
    count = len(accessions)

    def column(name: str) -> list:
        values = recent.get(name)
        return values if isinstance(values, list) and len(values) == count else [None] * count

    form_values, filed_values = column("form"), column("filingDate")
    accepted_values, items_values, documents = column("acceptanceDateTime"), column("items"), column("primaryDocument")
    found: list[Discovered] = []
    for index, accession in enumerate(accessions):
        form = form_values[index]
        if not isinstance(form, str) or not form.upper().startswith(prefixes):
            continue
        try:
            filed = date.fromisoformat(filed_values[index])
        except (TypeError, ValueError):
            continue
        if filed < since:
            continue
        document = documents[index]
        compact = str(accession).replace("-", "")
        url = (f"{SEC_WWW}/Archives/edgar/data/{int(cik)}/{compact}/{document}"
               if isinstance(document, str) and document else
               f"{SEC_WWW}/Archives/edgar/data/{int(cik)}/{compact}/{accession}-index.htm")
        found.append(Discovered(
            accession=str(accession), cik=int(cik), form=form.upper(),
            accepted_at=_parse_time(accepted_values[index]),
            items=tuple(parse_items(items_values[index])) if form.upper().startswith("8-K") else (),
            ciks=(int(cik),), company_name=payload.get("name"), primary_url=url, filing_date=filed))
    return found


# ------------------------------------------------------------------ ledger --

_UPSERT_SQL = """
insert into discovered_filings
    (accession, cik, ciks, form, items, accepted_at, filing_date, discovered_at,
     sources, primary_url, company_name)
values (%(accession)s, %(cik)s, %(ciks)s, %(form)s, %(items)s, %(accepted_at)s,
        %(filing_date)s, coalesce(%(discovered_at)s, now()), array[%(source)s]::text[],
        %(primary_url)s, %(company_name)s)
on conflict (accession) do update set
    ciks = (select array_agg(distinct value order by value)
            from unnest(discovered_filings.ciks || excluded.ciks) as value),
    sources = (select array_agg(distinct value order by value)
               from unnest(discovered_filings.sources || excluded.sources) as value),
    -- The submissions JSON is authoritative for acceptance time and items.
    accepted_at = case when %(source)s = 'submissions' and excluded.accepted_at is not null
                       then excluded.accepted_at
                       else coalesce(discovered_filings.accepted_at, excluded.accepted_at) end,
    items = case when %(source)s = 'submissions' and cardinality(excluded.items) > 0
                 then excluded.items
                 when cardinality(discovered_filings.items) = 0 then excluded.items
                 else discovered_filings.items end,
    filing_date = coalesce(discovered_filings.filing_date, excluded.filing_date),
    primary_url = coalesce(discovered_filings.primary_url, excluded.primary_url),
    company_name = coalesce(discovered_filings.company_name, excluded.company_name)
returning (xmax = 0) as inserted
"""


def record_discovered(connection, filings: Sequence[Discovered], source: str, *,
                      discovered_at: datetime | None = None) -> int:
    """Upsert filings into the ledger; returns how many were new.

    ``discovered_at`` is set only on first sight (``now()`` unless a replay
    supplies the simulated time). The caller commits."""
    if source not in SOURCES:
        raise ValueError(f"unknown discovery source {source!r}")
    inserted = 0
    with connection.cursor() as cursor:
        for filing in filings:
            cursor.execute(_UPSERT_SQL, {
                "accession": filing.accession, "cik": filing.cik, "ciks": list(filing.all_ciks()),
                "form": filing.form, "items": list(filing.items), "accepted_at": filing.accepted_at,
                "filing_date": filing.filing_date, "discovered_at": discovered_at, "source": source,
                "primary_url": filing.primary_url, "company_name": filing.company_name})
            row = cursor.fetchone()
            inserted += 1 if row and row[0] else 0
    return inserted


def _reraise_if_lost(error: BaseException, connection) -> None:
    """A lost ledger connection ends discovery; a bad SEC response does not."""
    if getattr(connection, "closed", False) or getattr(connection, "broken", False):
        raise error


def poll_current_feed(client: JsonClient, connection, forms: Sequence[str]) -> DiscoveryResult:
    """One feed request per form prefix; records what the feed shows."""
    result = DiscoveryResult(source=SOURCE_FEED)
    for form in forms:
        result.sec_requests += 1
        try:
            entries = parse_current_feed(client.get(current_feed_url(form), ttl_seconds=0))
        except Exception as error:  # one bad response must not stop the other forms
            _reraise_if_lost(error, connection)
            result.errors.append({"source": SOURCE_FEED, "form": form, "error": type(error).__name__,
                                  "message": str(error)[:300]})
            continue
        result.seen += len(entries)
        result.inserted += record_discovered(connection, entries, SOURCE_FEED)
    return result


def sweep_submissions(client: JsonClient, connection, ciks: Iterable[int], forms: Sequence[str], *,
                      today: date | None = None,
                      lookback_days: int = SUBMISSIONS_LOOKBACK_DAYS) -> DiscoveryResult:
    """One submissions request per CIK; records recent filings of ``forms``."""
    result = DiscoveryResult(source=SOURCE_SUBMISSIONS)
    since = (today or datetime.now(timezone.utc).date()) - timedelta(days=lookback_days)
    for cik in sorted(set(int(value) for value in ciks)):
        result.sec_requests += 1
        try:
            # Read directly with a short TTL: EdgarClient.submissions caches for an hour.
            payload = client.get_json(submissions_url(cik), ttl_seconds=60)
            filings = parse_submissions(payload, cik, forms, since=since)
        except Exception as error:
            _reraise_if_lost(error, connection)
            result.errors.append({"source": SOURCE_SUBMISSIONS, "cik": cik, "error": type(error).__name__,
                                  "message": str(error)[:300]})
            continue
        result.seen += len(filings)
        result.inserted += record_discovered(connection, filings, SOURCE_SUBMISSIONS)
    return result
