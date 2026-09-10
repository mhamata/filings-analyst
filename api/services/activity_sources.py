"""Bounded display-context reads, using the existing SEC cache and shared limiter."""
from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlparse

import requests
from lxml import etree

from api.activity_schemas import InsiderOwner, InsiderTransaction, NewsItem
from fa.edgar_client import EdgarClient

_READ_SLOTS = threading.BoundedSemaphore(4)
MAX_SEC_BYTES = 3_000_000
MAX_NEWS_BYTES = 512_000
NEWS_URL = "https://query1.finance.yahoo.com/v1/finance/search"
CODE_LABELS = {
    "P": "Purchase", "S": "Sale", "A": "Grant or award", "D": "Disposition to issuer",
    "F": "Exercise-price or tax withholding", "I": "Discretionary transaction", "M": "Exercise or conversion",
    "C": "Conversion", "E": "Short derivative expiration", "H": "Long derivative expiration",
    "O": "Out-of-the-money exercise", "X": "In-the-money exercise", "G": "Gift", "L": "Small acquisition",
    "W": "Inheritance", "Z": "Voting trust transaction", "J": "Other transaction", "K": "Equity swap",
    "U": "Tender disposition", "V": "Voluntarily reported",
}


def safe_url(value) -> str | None:
    if not isinstance(value, str) or len(value) > 2500:
        return None
    try:
        parsed = urlparse(value)
        return value if parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password else None
    except ValueError:
        return None


def _read_response(session, url: str, *, byte_limit: int, **options) -> requests.Response:
    if not _READ_SLOTS.acquire(blocking=False):
        raise RuntimeError("Activity sources are busy. Retry shortly.")
    started = time.monotonic()
    response = None
    try:
        response = session.get(url, timeout=(3, 8), stream=True, allow_redirects=False, **options)
        chunks, size = [], 0
        for chunk in response.iter_content(16_384):
            size += len(chunk)
            if size > byte_limit or time.monotonic() - started > 10:
                raise RuntimeError("Activity response exceeded its size or time limit.")
            chunks.append(chunk)
        response._content = b"".join(chunks)
        response._content_consumed = True
        return response
    finally:
        if response is not None:
            response.close()
        _READ_SLOTS.release()


class _SecSession(requests.Session):
    def get(self, url, **_options):
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname not in {"www.sec.gov", "data.sec.gov"} or parsed.username or parsed.password:
            raise ValueError("SEC reads require an official SEC HTTPS source.")
        # An adapter invokes Session.get without re-entering this override.
        outer = self
        class DirectSession:
            def get(self, endpoint, **options):
                return requests.Session.get(outer, endpoint, **options)
        return _read_response(DirectSession(), url, byte_limit=MAX_SEC_BYTES)


def sec_read(url: str, *, immutable: bool) -> tuple[bytes, datetime]:
    with _SecSession() as session:
        client = EdgarClient(session=session)
        content = client.get(url, ttl_seconds=None if immutable else 900, retries=1)
        if len(content) > MAX_SEC_BYTES:
            raise ValueError("SEC source exceeded the size limit.")
        # Preserve the original fetch timestamp even when disk cache is reused.
        cached = client._read_cache(client._cache_path(url), url)
        checked_at = datetime.fromisoformat(cached[1]["fetched_at"]) if cached else datetime.now(timezone.utc)
        return content, checked_at


def news_read(ticker: str) -> tuple[dict, datetime]:
    with requests.Session() as session:
        response = _read_response(session, NEWS_URL, byte_limit=MAX_NEWS_BYTES,
                                  params={"q": ticker, "quotesCount": 1, "newsCount": 20, "enableFuzzyQuery": "false"},
                                  headers={"User-Agent": "FilingsAnalyst/0.1 headline metadata reader"})
        if response.status_code != 200:
            raise RuntimeError("Headline provider is unavailable.")
        return json.loads(response.content), datetime.now(timezone.utc)


def parse_news(payload: dict, ticker: str, checked_at: datetime) -> tuple[list[NewsItem], int]:
    rows = payload.get("news")
    if not isinstance(rows, list):
        raise ValueError("Headline response has no news list.")
    items, seen, omitted = [], set(), 0
    for row in rows[:40]:
        try:
            title, publisher = row.get("title"), row.get("publisher")
            url = safe_url(row.get("link"))
            related = row.get("relatedTickers") or []
            related = [value.upper() for value in related if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.\-]{0,11}", value)]
            moment = row.get("providerPublishTime")
            if isinstance(moment, bool) or not isinstance(moment, (int, float)):
                raise ValueError("Missing publication time")
            published = datetime.fromtimestamp(moment, timezone.utc)
            if not title or not isinstance(title, str) or not publisher or not isinstance(publisher, str) or not url or ticker not in related or published > checked_at + timedelta(minutes=5):
                raise ValueError("Unverified headline identity")
            if url in seen:
                continue
            seen.add(url)
            host = urlparse(url).hostname or ""
            community = any(host == domain or host.endswith("." + domain) for domain in ("reddit.com", "stocktwits.com"))
            official = host == "sec.gov" or host.endswith(".sec.gov")
            category = "community" if community else "regulatory" if re.search(r"\b(regulat\w*|antitrust|lawsuit|litigation|court|SEC)\b", title, re.I) else "company"
            items.append(NewsItem(id="news-" + hashlib.sha256(url.encode()).hexdigest()[:24], ticker=ticker,
                                  title=title[:500], publisher=publisher[:120], published_at=published, url=url,
                                  source_tier="community" if community else "official" if official else "press",
                                  category=category, related_tickers=related,
                                  classification_note="Topic filters use headline keywords; source tier describes the linked host, not verification of the claim."))
        except (ValueError, TypeError, OverflowError, OSError, AttributeError):
            omitted += 1
    return sorted(items, key=lambda item: item.published_at, reverse=True)[:20], omitted


def _text(node, path: str) -> str | None:
    value = node.findtext(path)
    return value.strip()[:4000] if value and value.strip() else None


def _number(value: str | None) -> float | None:
    try:
        number = float(value) if value is not None else None
        return number if number is not None and number >= 0 and math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _date(value: str | None) -> date | None:
    try: return date.fromisoformat(value) if value else None
    except ValueError: return None


def parse_form4(content: bytes, *, issuer_cik: int, accession: str, filing_date: date,
                source_url: str, fetched_at: datetime) -> list[InsiderTransaction]:
    if len(content) > MAX_SEC_BYTES:
        raise ValueError("Ownership source exceeded its size limit.")
    root = etree.fromstring(content, parser=etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False))
    if root.getroottree().docinfo.doctype:
        raise ValueError("Ownership XML with a document type is unsupported.")
    for node in root.iter():
        if isinstance(node.tag, str):
            node.tag = etree.QName(node).localname
    if root.tag != "ownershipDocument" or int(_text(root, "issuer/issuerCik") or "0") != issuer_cik:
        raise ValueError("Ownership source does not match the selected issuer.")
    form = _text(root, "documentType")
    if form not in {"4", "4/A"}:
        raise ValueError("The ownership source is not a Form 4.")
    owner_nodes = root.findall("reportingOwner")
    if len(owner_nodes) > 20:
        raise ValueError("The ownership source exceeds the reporting-owner limit.")
    owners = []
    for owner in owner_nodes:
        relationship = owner.find("reportingOwnerRelationship")
        roles = []
        if relationship is not None:
            for field, label in (("isDirector", "Director"), ("isOfficer", "Officer"), ("isTenPercentOwner", "10% owner"), ("isOther", "Other reporting person")):
                if (_text(relationship, field) or "").lower() in {"1", "true"}: roles.append(label)
        name = _text(owner, "reportingOwnerId/rptOwnerName")
        if not name: raise ValueError("The reporting owner's identity is missing.")
        owners.append(InsiderOwner(name=name, cik=_text(owner, "reportingOwnerId/rptOwnerCik"), roles=roles,
                                   officer_title=_text(owner, "reportingOwnerRelationship/officerTitle")))
    if not owners:
        raise ValueError("No reporting owners were supplied.")
    footnotes = {}
    for node in root.findall("footnotes/footnote"):
        text = " ".join(node.itertext()).strip()
        footnotes[node.get("id")] = text if len(text) <= 4000 else text[:4000] + " [Long footnote shortened; open the SEC source for its full text.]"
    transactions = []
    if len(root.findall("nonDerivativeTable/nonDerivativeTransaction")) + len(root.findall("derivativeTable/derivativeTransaction")) > 300:
        raise ValueError("The ownership source exceeds the transaction limit.")
    for security_type, path in (("non_derivative", "nonDerivativeTable/nonDerivativeTransaction"), ("derivative", "derivativeTable/derivativeTransaction")):
        for index, node in enumerate(root.findall(path)):
            code = _text(node, "transactionCoding/transactionCode")
            shares = _number(_text(node, "transactionAmounts/transactionShares/value"))
            price = _number(_text(node, "transactionAmounts/transactionPricePerShare/value"))
            value = shares * price if shares is not None and price is not None else None
            value = value if value is not None and math.isfinite(value) else None
            direction = _text(node, "transactionAmounts/transactionAcquiredDisposedCode/value")
            ownership = _text(node, "ownershipNature/directOrIndirectOwnership/value")
            references = list(dict.fromkeys(ref.get("id") for ref in node.findall(".//footnoteId")))
            notes = [f"{reference}: {footnotes.get(reference) or 'Referenced footnote is unavailable.'}" for reference in references]
            currency_note = "Form 4 does not identify a currency field; no currency is inferred. Values are shares × the filed per-share price, which may be a weighted average."
            if form == "4/A": currency_note += " Amended filing; it may revise a prior transaction and must not be added to it."
            if code in {"P", "S"} and direction != {"P": "A", "S": "D"}[code]:
                currency_note += " The filed transaction code and acquisition/disposition direction do not agree."
            transactions.append(InsiderTransaction(
                id=f"{accession}:{security_type}:{index}", accession=accession, form=form, filing_date=filing_date,
                transaction_date=_date(_text(node, "transactionDate/value")), owners=owners,
                security_type=security_type, security_title=_text(node, "securityTitle/value"), code=code,
                transaction_type=CODE_LABELS.get(code, "Unclassified transaction"), shares=shares, price=price, value=value,
                price_currency=None, acquired_disposed=direction if direction in {"A", "D"} else None,
                ownership=ownership if ownership in {"D", "I"} else None,
                shares_after=_number(_text(node, "postTransactionAmounts/sharesOwnedFollowingTransaction/value")),
                exercise_price=_number(_text(node, "conversionOrExercisePrice/value")),
                underlying_security=_text(node, "underlyingSecurity/underlyingSecurityTitle/value"),
                underlying_shares=_number(_text(node, "underlyingSecurity/underlyingSecurityShares/value")),
                footnotes=notes, source_url=source_url, source_fetched_at=fetched_at, data_note=currency_note,
            ))
    return transactions
