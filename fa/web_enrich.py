"""Web background enrichment: satisfy the intent behind the question.

The design borrows what is borrowable from Google's AI Mode and replaces what
is not. AI Mode fans a question out into sub-searches, synthesizes over the
results, and leans on Google's ranking stack for source credibility. Here, one
Responses API call with the built-in web_search tool does the fan-out and
synthesis (the model issues its own searches), and since this project has no
ranking stack, credibility is enforced two ways: the prompt steers toward
official and major-outlet sources, and a domain allowlist filters what is
actually shown. If nothing credible survives the filter, the enrichment is
dropped entirely rather than shown unattributed.

Hard boundaries, non-negotiable:
- Filings remain the ground truth. The enrichment never states financial
  figures for the company and is instructed that filings govern conflicts.
- Web text arrives in a separate field, rendered as a labeled background
  card with its own [W1] citations. It never enters the grounded answer, its
  [n]/[F] citations, the verify check, or any eval path (harness and
  calibration call the pipeline with enrichment off).
"""
from __future__ import annotations

import hashlib
import os
import re
from urllib.parse import urlparse

from psycopg.types.json import Jsonb

from fa import db
from fa.config import settings
from fa.model_budget import consume_provider_request, provider_max_retries

# Credibility allowlist: our stand-in for a ranking stack. Wire services and
# papers of record, official sources, and reference sites. Subdomains match.
CREDIBLE_DOMAINS = {
    "sec.gov", "federalreserve.gov", "justice.gov", "ftc.gov", "treasury.gov",
    "reuters.com", "apnews.com", "bloomberg.com", "wsj.com", "ft.com",
    "nytimes.com", "cnbc.com", "economist.com", "axios.com", "barrons.com",
    "theverge.com", "arstechnica.com", "techcrunch.com", "wired.com",
    "wikipedia.org", "cisa.gov", "nist.gov", "finra.org", "cftc.gov",
    "fdic.gov", "occ.gov", "marketwatch.com", "businessinsider.com",
    "bloomberglaw.com", "law360.com", "finance.yahoo.com", "investopedia.com",
    # the covered companies' own newsrooms and security blogs
    "microsoft.com", "apple.com", "nvidia.com", "amazon.com", "aboutamazon.com",
    "blog.google", "abc.xyz", "meta.com", "about.fb.com", "tesla.com",
    "netflix.com", "ford.com", "media.ford.com", "goldmansachs.com",
    "micron.com",
}


def _operator_domains() -> set[str]:
    """Operator-extended allowlist (EXTRA_CREDIBLE_DOMAINS, comma-separated)
    so newly ingested companies' own newsrooms can be cited."""
    raw = os.environ.get("EXTRA_CREDIBLE_DOMAINS", "")
    return {
        item.strip().lower().removeprefix("www.")
        for item in raw.split(",")
        if item.strip()
    }

_PROMPT = """A user asked about SEC filings and received a filings-grounded
answer. Search the web for background that satisfies the user's underlying
intent beyond what the filing states, then write it up.

User's question: {question}
Company: {company}
The filings-grounded answer they already have (do not restate it):
{grounded}

Verified figure movements the user already has (search direction only -
find causes and context for these specific moves; do not repeat them):
{movements}

Rules:
- First infer the user's underlying intent - why they are asking - then
  search to serve that intent: causes and consequences, competitive context,
  definitions of terms, and what the filing leaves unnamed.
- Write 3 to 6 bullets of background only, each starting with "- " and a
  two-to-four-word label followed by a colon ("- Regulatory record: ..."),
  then one or two plain sentences: identify entities, explain context, name
  what the filing leaves unnamed. Plain everyday language, no other markdown.
- The background must be about {company} specifically. Tickers and similar
  names collide across markets: if a source concerns a different company (a
  miner when this company is a retailer, for example), exclude it. If
  nothing credible about this exact company survives, reply NO_BACKGROUND.
- Serve the user's question first. You may organize findings as short
  labeled angles (Company news - / Industry context - / Competitors - ),
  but include an angle only when it directly helps explain this company's
  own figures or filing content that the user asked about. Never force
  angles, and never bring in other companies unless their connection to
  {company} is explicit in the source.
- Every sentence must come from the web sources you found; cite your web
  sources for every claim.
- Prefer official sources, wire services, and major outlets.
- Do not state {company}'s own financial results, guidance, or valuation
  (revenue, profit, margins, per-share figures, cash flow, market value,
  share price): the filings-grounded answer owns those numbers, and if a web
  source conflicts with a filing, the filing governs. Other figures that a
  source states are welcome, written as digits: fines, settlements, rule
  numbers, dates, counts, and third parties' figures. State the amounts of
  fines, settlements, and penalties whenever a source gives them.
- No investment advice, price talk, or predictions.
- If you cannot find reliable background, reply exactly NO_BACKGROUND."""


def _domain(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def is_credible(url: str, extra_domains: frozenset[str] | set[str] = frozenset()) -> bool:
    parsed = urlparse(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        return False
    try:
        if parsed.port not in {None, 443}:
            return False
    except ValueError:
        return False
    host = _domain(url)
    allowed = CREDIBLE_DOMAINS | _operator_domains() | set(extra_domains)
    return any(host == d or host.endswith("." + d) for d in allowed)


def _sentence_spans(text: str) -> list[tuple[int, int, str]]:
    """Return readable sentence spans without changing citation offsets."""
    boundaries = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'\u201c\u2018])")
    spans: list[tuple[int, int, str]] = []
    start = 0
    for match in boundaries.finditer(text):
        raw = text[start:match.start()]
        leading = len(raw) - len(raw.lstrip())
        trailing = len(raw.rstrip())
        if raw.strip():
            spans.append((start + leading, start + trailing, raw.strip()))
        start = match.end()
    raw = text[start:]
    leading = len(raw) - len(raw.lstrip())
    trailing = len(raw.rstrip())
    if raw.strip():
        spans.append((start + leading, start + trailing, raw.strip()))
    return spans


def _clean_sentence(text: str) -> str:
    """Remove model formatting after source offsets have been consumed."""
    text = re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s+", "", text)
    text = re.sub(r"\s*\(\[[^\]]*\]\([^)]*\)\)", "", text)
    text = re.sub(r"\[([^\]]*)\]\((?:https?://)[^)]*\)", r"\1", text)
    text = re.sub(r"\s*\[W\d+\]", "", text, flags=re.IGNORECASE)
    return re.sub(r"[ \t]{2,}", " ", text.replace("**", "")).strip()


def _forbidden_background_sentence(text: str) -> bool:
    """Enforce the web card's product boundary after model generation."""
    lowered = text.casefold()
    # Advice and market predictions are the boundary - not the descriptive
    # vocabulary of finance. "Analysts", "securities", "exposure", "sold its
    # stake", and "downgraded the credit outlook" are ordinary professional
    # prose and must survive; telling the reader what to do with the stock,
    # or where it is heading, must not.
    advice_or_prediction = re.search(
        r"\b(?:investors?|you|one)\s+should\b"
        r"|\bshould\s+(?:buy|sell|purchase|invest|own|avoid|accumulate|"
        r"acquire|add|trim|exit|short)\b"
        r"|\binvestment\s+advice\b"
        r"|\binvest(?:ment)?\s+opportunit(?:y|ies)\b"
        r"|\binvestable\b"
        r"|\brecommend(?:s|ed|ing|ation|ations)?\b"
        r"|\badvis(?:e|es|ed|ing)\b"
        r"|\bmerits?\s+(?:accumulat[a-z]*|buying|owning|acquiring|"
        r"purchas[a-z]*)\b"
        r"|\bworth\s+(?:buying|selling|holding|owning|acquiring|investing)\b"
        r"|\boverweight\b|\bunderweight\b"
        r"|\bprice\s+targets?\b|\btarget\s+price\b"
        r"|\bstock\s+price\b|\bshare\s+price\b"
        r"|\bbullish\b|\bbearish\b|\bundervalued\b|\bovervalued\b"
        r"|\bentry\s+point\b|\brisk[-/ ]reward\b"
        r"|\b(?:buy|sell|short|hold|purchase|accumulate)\s+"
        r"(?:the\s+|this\s+|its\s+)?(?:stock|shares?|security|securities|"
        r"calls?|puts?|company)\b"
        r"|\brat(?:e|es|ed|ing)s?\s+(?:the\s+)?(?:company|stock|shares?|it)\s+"
        r"(?:a\s+|an\s+)?(?:strong\s+)?(?:buy|sell|hold|neutral|purchase|"
        r"accumulate)\b"
        r"|\b(?:upgrad|downgrad)(?:e|es|ed|ing)\s+(?:the\s+stock|to\s+"
        r"(?:buy|sell|hold|neutral|overweight|underweight))\b"
        r"|\b(?:will|expected\s+to|likely\s+to|poised\s+to|set\s+to|"
        r"forecast\s+to|predicted\s+to|projected\s+to)\s+"
        r"(?:rise|fall|double|halve|drop|jump|surge|grow|shrink|decline|"
        r"beat|miss|increase|decrease|rally|rebound|climb)\b",
        lowered,
    )
    # The boundary is the company's OWN financial figures, which belong to
    # the filings-grounded answer. A fine, a settlement, a rule number, or a
    # third party's figure is context a reader wants as digits; the earlier
    # blanket ban on digits produced "Rule six oh six" and vague magnitudes.
    stripped = re.sub(r"\b(?:19|20)\d{2}\b", " ", lowered)
    stripped = re.sub(r"\bq[1-4]\b", " ", stripped)
    figure = re.search(
        r"[\d$%\u20ac\u00a3]|\b(?:usd|dollars?|percent|per\s+cent|hundred|thousand|"
        r"million|billion|trillion|basis\s+points?|bps)\b",
        stripped,
    )
    company_financial = re.search(
        r"\b(?:revenues?|turnover|net\s+sales|sales\s+(?:rose|fell|grew|declined|of)|"
        r"net\s+income|net\s+loss|earnings|eps|per\s+share|margins?|profits?|"
        r"cash\s+flows?|free\s+cash|guidance|outlook|forecast|market\s+(?:cap|value)|"
        r"valuation|shares?\s+outstanding|dividends?|buybacks?|ebitda|"
        r"operating\s+income|assets\s+under\s+custody|net\s+deposits)\b",
        lowered,
    )
    return bool(advice_or_prediction or (figure and company_financial))


_TRACKING_PARAMS = re.compile(r"(?:^|&)(?:utm_[a-z]+|ref|source)=[^&]*", re.IGNORECASE)
_EDGAR_TITLE = re.compile(r"^([a-z]{1,6})-(\d{4})(\d{2})(\d{2})$", re.IGNORECASE)


def _clean_url(url: str) -> str:
    """Drop tracking parameters the search tool appends (utm_source=openai)."""
    parsed = urlparse(url)
    query = _TRACKING_PARAMS.sub("", parsed.query).lstrip("&")
    return parsed._replace(query=query).geturl()


def _display_title(title: str, url: str) -> str:
    """EDGAR filing pages are titled by file name ("hood-20251231"); say
    what the reader is about to open instead."""
    match = _EDGAR_TITLE.match(title.strip())
    if match and _domain(url) == "sec.gov":
        ticker, year, month, day = match.groups()
        return f"{ticker.upper()} SEC filing for the period ended {year}-{month}-{day}"
    host = (urlparse(url).hostname or "").lower()
    # Some pages have no <title>; the tool then hands back a text fragment.
    cleaned = re.sub(r"^[\s\u2022*\-]+", "", title).strip()
    if cleaned.lower() in {"", host, host.removeprefix("www.")}:
        return _domain(url)
    if len(cleaned) > 90:
        cleaned = cleaned[:87].rstrip() + "\u2026"
    return cleaned


def _unit_spans(text: str) -> list[tuple[int, int, str]]:
    """Units of attribution: bullet lines when the model wrote bullets (a
    label and its one or two sentences share one citation), else sentences."""
    bullets: list[tuple[int, int, str]] = []
    position = 0
    for line in text.split("\n"):
        stripped = line.strip()
        if re.match(r"^(?:[-*\u2022]|\d+[.)])\s+", stripped):
            leading = len(line) - len(line.lstrip())
            bullets.append((position + leading, position + leading + len(stripped), stripped))
        position += len(line) + 1
    return bullets if len(bullets) >= 2 else _sentence_spans(text)


def source_bound_background(
    text: str, annotations: list[dict],
    extra_domains: frozenset[str] | set[str] = frozenset(),
) -> dict | None:
    """Keep only sentences carrying a surviving, allowlisted citation.

    Filtering a source must also filter every claim attributed to that source.
    This prevents an untrusted sentence from remaining beside a credible but
    unrelated source list.
    """
    if not text.strip() or "NO_BACKGROUND" in text:
        return None

    eligible: list[dict] = []
    for annotation in sorted(
        annotations,
        key=lambda item: item.get("end")
        if isinstance(item.get("end"), int) else len(text) + 1,
    ):
        url = annotation.get("url") or ""
        end = annotation.get("end")
        if not is_credible(url, extra_domains) or not isinstance(end, int):
            continue
        if not 0 < end <= len(text):
            continue
        eligible.append(annotation)

    if not eligible:
        return None

    used_urls: list[str] = []
    supported_sentences: list[tuple[str, list[str]]] = []
    for start, end, sentence in _unit_spans(text):
        sentence_urls: list[str] = []
        for annotation in eligible:
            annotation_end = annotation["end"]
            annotation_start = annotation.get("start")
            overlaps = start < annotation_end <= end
            if isinstance(annotation_start, int):
                overlaps = overlaps or (
                    annotation_start < end and annotation_end > start
                )
            url = annotation["url"]
            if overlaps and url not in sentence_urls:
                sentence_urls.append(url)
        sentence_urls = [
            url for url in sentence_urls
            if url in used_urls or len(used_urls) < 4
        ]
        if not sentence_urls:
            continue
        cleaned = _clean_sentence(sentence)
        if not cleaned or _forbidden_background_sentence(cleaned):
            continue
        for url in sentence_urls:
            if url not in used_urls and len(used_urls) < 4:
                used_urls.append(url)
        sentence_urls = [url for url in sentence_urls if url in used_urls]
        supported_sentences.append((cleaned, sentence_urls))
        if len(supported_sentences) == 6:
            break

    if not supported_sentences:
        return None

    number_by_url = {url: index + 1 for index, url in enumerate(used_urls)}
    first_by_url = {annotation["url"]: annotation for annotation in eligible}
    sources = [
        {
            "n": number_by_url[url],
            "title": _display_title(first_by_url[url].get("title") or "", url),
            "url": _clean_url(url),
            "domain": _domain(url),
        }
        for url in used_urls
    ]
    rendered = []
    # A single supported unit stays prose; two or more become a list.
    prefix = "- " if len(supported_sentences) > 1 else ""
    for sentence, urls in supported_sentences:
        markers = " ".join(f"[W{number_by_url[url]}]" for url in urls)
        rendered.append(f"{prefix}{sentence} {markers}")
    # One bullet per supported unit: the answer card renders "- " lines as a
    # list, which reads far better than sentences run together. Cut on whole
    # units, never mid-sentence, and keep only the sources still cited.
    lines: list[str] = []
    total = 0
    for line in rendered:
        if lines and total + len(line) + 1 > 3200:
            break
        lines.append(line)
        total += len(line) + 1
    kept_markers = {int(number) for number in re.findall(r"\[W(\d+)\]", "\n".join(lines))}
    sources = [source for source in sources if source["n"] in kept_markers]
    return {"text": "\n".join(lines), "sources": sources}


_NAME_SUFFIX_RE = re.compile(
    r",?\s+(?:incorporated|inc\.?|corporation|corp\.?|company|co\.?|"
    r"limited|ltd\.?|llc|plc|group)\s*$",
    re.IGNORECASE,
)


_GENERIC_NAME_TOKENS = {
    "the", "general", "american", "united", "national", "international",
    "global", "first", "standard", "pacific", "century", "digital",
}


def _mentions_company(text: str, company_names: list[str],
                      tickers: list[str] | None = None) -> bool:
    """Deterministic identity backstop: background that never names the
    company is background about someone else (a ticker collision), and it
    must be dropped rather than shown. A mention is the suffix-stripped name
    phrase, a distinctive leading name token (prose says "Ford", not "Ford
    Motor Co"), or the ticker as a standalone uppercase word."""
    if not company_names and not tickers:
        return True
    lowered = " ".join(text.casefold().split())
    for name in company_names or []:
        short = str(name).strip()
        while short and _NAME_SUFFIX_RE.search(short):
            short = _NAME_SUFFIX_RE.sub("", short).strip()
        phrase = " ".join(short.casefold().split())
        if phrase and phrase in lowered:
            return True
        first = phrase.split(" ")[0] if phrase else ""
        if (len(first) >= 4 and first not in _GENERIC_NAME_TOKENS
                and re.search(rf"(?<![a-z0-9]){re.escape(first)}(?![a-z0-9])",
                              lowered)):
            return True
    for ticker in tickers or []:
        if re.search(rf"(?<![A-Za-z0-9]){re.escape(ticker.upper())}(?![A-Za-z0-9])",
                     text):
            return True
    return False


def _company_domains(tickers: list[str] | None) -> frozenset[str]:
    """The companies' own newsroom domains, captured at ingest time; each is
    a credible background source for its own company only."""
    if not tickers:
        return frozenset()
    try:
        conn = db.connect()
        try:
            rows = conn.execute(
                """select distinct c.website_domain
                   from companies c
                   join company_tickers ct on ct.cik = c.cik
                   where ct.ticker = any(%s)
                     and c.website_domain is not null""",
                ([ticker.upper() for ticker in tickers],)).fetchall()
        finally:
            conn.close()
    except Exception:
        return frozenset()
    return frozenset(domain for (domain,) in rows if domain)


_CACHE_MAX_ENTRIES = 500

# Search-time allowlist, in priority order (the API takes at most 20).
_PREFERRED_SEARCH_DOMAINS = [
    "sec.gov", "reuters.com", "apnews.com", "bloomberg.com", "wsj.com", "ft.com",
    "nytimes.com", "cnbc.com", "marketwatch.com", "barrons.com", "axios.com",
    "finra.org", "cftc.gov", "justice.gov", "ftc.gov", "federalreserve.gov",
    "techcrunch.com", "theverge.com", "wikipedia.org",
]


def _cache_key(question: str, company: str, movements: str) -> str:
    basis = "|".join((
        " ".join(question.casefold().split()), company, movements))
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()


def _cache_lookup(cache_key: str) -> dict | None:
    """A finished card is shared and reused: news moves faster than filings,
    so entries expire on a short TTL, and the movements string in the key
    naturally invalidates when a new quarter's figures arrive."""
    try:
        conn = db.connect()
        try:
            row = conn.execute(
                """select payload from enrichment_cache
                   where cache_key = %s
                     and created_at > now() - make_interval(secs => %s)""",
                (cache_key, settings.enrich_cache_ttl_seconds)).fetchone()
        finally:
            conn.close()
    except Exception:
        return None
    return dict(row[0]) if row and row[0] else None


def _cache_store(cache_key: str, payload: dict) -> None:
    try:
        conn = db.connect()
        try:
            conn.execute(
                """insert into enrichment_cache (cache_key, payload)
                   values (%s, %s)
                   on conflict (cache_key) do update
                       set payload = excluded.payload, created_at = now()""",
                (cache_key, Jsonb(payload)))
            conn.execute(
                """delete from enrichment_cache where cache_key in (
                       select cache_key from enrichment_cache
                       order by created_at desc offset %s)""",
                (_CACHE_MAX_ENTRIES,))
            conn.commit()
        finally:
            conn.close()
    except Exception:
        return


def enrich(question: str, grounded_answer: str, company: str,
           api_key: str | None = None, movements: str = "",
           tickers: list[str] | None = None,
           company_names: list[str] | None = None) -> dict | None:
    """One web-searching model call. Returns {text, sources} or None."""
    cache_key = _cache_key(question, company, movements)
    cached = _cache_lookup(cache_key)
    if cached is not None:
        return cached
    from openai import OpenAI
    client = OpenAI(
        api_key=api_key or settings.openai_api_key,
        # Search plus reasoning routinely outlasts the chat timeout; this
        # call is optional background, so it gets its own patience.
        timeout=settings.enrich_timeout_seconds,
        max_retries=provider_max_retries(settings.model_max_retries),
    )

    prompt = _PROMPT.format(
        question=question,
        company=company,
        grounded=grounded_answer[:700],
        movements=movements or "(none provided)",
    )
    response = None
    # Filter at search time, not only afterwards: the model otherwise spends
    # its budget reading and writing about sources the card will discard.
    # The API accepts at most 20 domains; operator-configured sites go first.
    allowed_domains = list(dict.fromkeys(
        sorted(_operator_domains()) + _PREFERRED_SEARCH_DOMAINS))[:20]
    for tool_type in ("web_search", "web_search_preview"):
        tool: dict = {"type": tool_type, "search_context_size": "medium"}
        if tool_type == "web_search":
            tool["filters"] = {"allowed_domains": allowed_domains}
        try:
            consume_provider_request([prompt])
            # Not the general chat cap: a reasoning model spends this budget
            # on hidden reasoning plus its own web searches before writing
            # anything; the 1200-token chat cap starves the call every time.
            response = client.responses.create(
                model=settings.gen_model,
                tools=[tool],
                input=prompt,
                max_output_tokens=settings.enrich_max_output_tokens,
            )
            break
        except Exception:
            continue
    if response is None:
        return None

    # The API cites natively via url_citation annotations with character
    # offsets into the text. Build [Wn] markers from those offsets (insert
    # back-to-front so earlier offsets stay valid), numbering credible sources
    # in order of first appearance and skipping the rest.
    text = ""
    annotations: list[dict] = []
    for item in getattr(response, "output", []) or []:
        if getattr(item, "type", "") != "message":
            continue
        for content in getattr(item, "content", []) or []:
            if getattr(content, "type", "") != "output_text":
                continue
            text = getattr(content, "text", "") or ""
            for annotation in getattr(content, "annotations", []) or []:
                if getattr(annotation, "type", "") == "url_citation":
                    annotations.append({
                        "title": getattr(annotation, "title", ""),
                        "url": getattr(annotation, "url", ""),
                        "start": getattr(annotation, "start_index", None),
                        "end": getattr(annotation, "end_index", None)})

    result = source_bound_background(
        text, annotations, extra_domains=_company_domains(tickers))
    if result and not _mentions_company(
            result["text"], company_names or [], tickers):
        result = None
    if result:
        _cache_store(cache_key, result)
    return result
