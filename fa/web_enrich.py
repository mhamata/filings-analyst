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
from fa import numbers as numkinds
from fa import rule_events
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

# ---------------------------------------------------------------- tiers --
# The card searches the open web. Every source is classed into a tier that
# decides how its claims may be written; only the "blocked" class is dropped.
#   official  - regulators, courts, governments, the company's own site
#   press     - established news, analysis, and reference sites
#   community - forums and social discussion (Reddit, Hacker News, ...)
#   web       - anything else that passes the structural checks
#   blocked   - lookalike hosts, credentialed URLs, IPs, document mirrors
TIERS = ("official", "press", "community", "web")
TIER_CHOICES = {
    "official": ("official",),
    "press": ("official", "press"),
    "all": TIERS,
}
TIER_LABELS = {"official": "Official", "press": "Press", "community": "Community",
               "web": "Web"}

OFFICIAL_DOMAINS = frozenset({
    "sec.gov", "finra.org", "cftc.gov", "fdic.gov", "occ.gov", "federalreserve.gov",
    "treasury.gov", "justice.gov", "ftc.gov", "uscourts.gov", "supremecourt.gov",
    "congress.gov", "gao.gov", "cisa.gov", "nist.gov", "irs.gov", "bls.gov",
    "census.gov", "fcc.gov", "nhtsa.gov", "fda.gov", "epa.gov", "europa.eu",
    "gov.uk", "ecb.europa.eu", "bankofengland.co.uk", "courtlistener.com",
    "msrb.org", "nfa.futures.org", "pcaobus.org", "fasb.org", "sipc.org",
})
PRESS_DOMAINS = frozenset({
    "reuters.com", "apnews.com", "bloomberg.com", "wsj.com", "ft.com",
    "nytimes.com", "cnbc.com", "marketwatch.com", "barrons.com", "axios.com",
    "businessinsider.com", "bloomberglaw.com", "law360.com", "finance.yahoo.com",
    "yahoo.com", "investopedia.com", "techcrunch.com", "theverge.com",
    "wikipedia.org", "fool.com", "seekingalpha.com", "investing.com",
    "benzinga.com", "thestreet.com", "morningstar.com", "zacks.com", "nasdaq.com",
    "forbes.com", "fortune.com", "theinformation.com", "semafor.com",
    "politico.com", "washingtonpost.com", "theguardian.com", "bbc.com",
    "bbc.co.uk", "economist.com", "wired.com", "arstechnica.com", "cnn.com",
    "nbcnews.com", "cbsnews.com", "abcnews.go.com", "npr.org", "usatoday.com",
    "latimes.com", "nikkei.com", "scmp.com", "engadget.com", "zdnet.com",
    "protocol.com", "tipranks.com", "simplywall.st", "gurufocus.com",
    "americanbanker.com", "risk.net", "thetradenews.com", "financemagnates.com",
    "coindesk.com", "theblock.co", "decrypt.co", "pymnts.com", "fintechfutures.com",
})
COMMUNITY_DOMAINS = frozenset({
    "reddit.com", "news.ycombinator.com", "stocktwits.com", "x.com", "twitter.com",
    "quora.com", "medium.com", "substack.com", "youtube.com", "tiktok.com",
    "facebook.com", "threads.net", "linkedin.com", "bogleheads.org",
    "elitetrader.com", "wallstreetoasis.com", "tradingview.com", "glassdoor.com",
    "teamblind.com", "investorshub.advfn.com", "discord.com",
})
# The web_search tool takes an allowlist of at most 20 domains; the second,
# community-only pass uses the community list minus the host with the least
# indexed text.
COMMUNITY_SEARCH_DOMAINS: tuple[str, ...] = tuple(sorted(COMMUNITY_DOMAINS - {"tiktok.com"}))[:20]
_BLOCKED_DOMAINS = frozenset({
    # document mirrors and content farms that repost filings without context
    "pinterest.com", "scribd.com", "coursehero.com", "slideshare.net", "issuu.com",
    "docplayer.net", "studocu.com", "pdfcoffee.com", "dokumen.pub",
})
# A host label that carries one of these brands without being that brand's
# domain is a lookalike ("finra-news.co", "secgov.info") and is blocked.
_PROTECTED_BRANDS = ("finra", "reuters", "bloomberg", "edgar", "secgov", "sec-gov",
                     "nytimes", "cnbc", "apnews", "wsj")
_PROTECTED_HOMES = ("finra.org", "reuters.com", "bloomberg.com", "sec.gov",
                    "nytimes.com", "cnbc.com", "apnews.com", "wsj.com",
                    "bloomberglaw.com")


def _matches(host: str, domains) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def tier_of(url: str, extra_official: frozenset[str] | set[str] = frozenset()) -> str:
    """Classify a source URL into one of TIERS, or "blocked"."""
    parsed = urlparse(url)
    if (parsed.scheme != "https" or not parsed.hostname
            or parsed.username is not None or parsed.password is not None):
        return "blocked"
    try:
        if parsed.port not in {None, 443}:
            return "blocked"
    except ValueError:
        return "blocked"
    host = _domain(url)
    if not host or re.fullmatch(r"[\d.]+|\[?[0-9a-f:]+\]?", host) or any(
            label.startswith("xn--") for label in host.split(".")):
        return "blocked"
    if _matches(host, _BLOCKED_DOMAINS):
        return "blocked"
    if _matches(host, extra_official) or _matches(host, OFFICIAL_DOMAINS):
        return "official"
    if host.endswith(".gov") or host.endswith(".mil"):
        return "official"
    labels = host.split(".")[:-1]
    # "sec.gov.evil.example": a government label anywhere but the suffix is a
    # lookalike, as is any host label carrying a protected brand.
    if "gov" in labels:
        return "blocked"
    if any(brand in label for label in labels for brand in _PROTECTED_BRANDS) and \
            not _matches(host, _PROTECTED_HOMES):
        return "blocked"
    if (_matches(host, _operator_domains()) or _matches(host, PRESS_DOMAINS)
            or _matches(host, CREDIBLE_DOMAINS)):
        return "press"
    if _matches(host, COMMUNITY_DOMAINS):
        return "community"
    if host.endswith(".edu") or host.endswith(".ac.uk"):
        return "press"
    return "web"


def tiers_for(choice: str | None) -> tuple[str, ...]:
    """Map a setting ("official", "press", "all") to the allowed tiers."""
    return TIER_CHOICES.get((choice or "all").strip().lower(), TIERS)


def _tier_instruction(tiers: tuple[str, ...]) -> str:
    if "community" in tiers or "web" in tiers:
        return ("Search the open web: official sources (regulators, courts, the "
                "company's own site), established news and analysis, AND community "
                "discussion such as Reddit threads, Hacker News, and investor forums.")
    if "press" in tiers:
        return ("Use official sources (regulators, courts, the company's own site) "
                "and established news, analysis, and reference sites only.")
    return "Use only official sources: regulators, courts, and the company's own site."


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

Sources: {tier_instruction}

Rules:
- First infer the user's underlying intent - why they are asking - then run
  several searches from different angles and keep the angles that help:
  what has happened since the filing's period end; regulators, courts, and
  lawsuits; counterparties and competitors named or implied; how investors
  and users discuss it (forums, comment threads); definitions of named
  things the filing leaves unexplained.
- The background must be about {company} specifically. Tickers and similar
  names collide across markets: if a source concerns a different company (a
  miner when this company is a retailer, for example), exclude it. If
  nothing credible about this exact company survives, reply NO_BACKGROUND.
- Output shape, plain text, no other markdown:
  * If the question names a partner, product, lawsuit, person, or place, the
    first bullet is "- Who is <name>: " (or "- What is <name>: ") with one
    or two sentences identifying it.
  * Then 3 to 6 bullets. Each starts with "- ", then the event date as
    YYYY-MM-DD or YYYY-MM followed by " · " when the source gives a date,
    then a two-to-four-word label and a colon, then one or two plain
    sentences. Example: "- 2025-01-13 · SEC settlement: ..."
  * Then a line "FOLLOW-UPS" and 2 to 4 short questions the user might ask
    next, one per line as "- (filings) ..." when a 10-K, 10-Q, or 8-K could
    answer it, or "- (web) ..." otherwise.
- Every bullet must come from the web sources you found; cite your web
  sources for every bullet. Cite at least three different sites and no more
  than two bullets from any one site when the material allows.
- Community sources (Reddit, forums, social posts) are opinion: write them
  as "Users on r/investing argue ..." or "Commenters note ...", never as
  fact, and never take a figure from them.
- Do not state {company}'s own financial results, guidance, or valuation
  (revenue, profit, margins, per-share figures, cash flow, market value,
  share price): the filings-grounded answer owns those numbers, and if a web
  source conflicts with a filing, the filing governs. Other figures that a
  source states are welcome, written as digits: fines, settlements, rule
  numbers, dates, counts, and third parties' figures. State the amounts of
  fines, settlements, and penalties whenever a source gives them.
- No investment advice, price talk, or predictions.
- If you cannot find reliable background, reply exactly NO_BACKGROUND."""


_COMMUNITY_PROMPT = """A user asked about SEC filings and already has a filings-grounded answer
plus a web background card built from official and press sources. Search
community discussion only - Reddit threads, Hacker News, StockTwits,
investor forums, and social posts - for how investors and users are
discussing this, then write it up.

User's question: {question}
Company: {company}

Rules:
- Community sources are opinion: write every bullet as "Users on r/<sub>
  argue ..." or "Commenters on <site> note ...", never as fact, and never
  take a figure, price, or prediction from them.
- The discussion must be about {company} specifically; skip threads about a
  different company with a similar name or ticker. If nothing relevant
  exists, reply exactly NO_BACKGROUND.
- Output shape, plain text, no other markdown: 1 to 3 bullets. Each starts
  with "- ", then the thread or post date as YYYY-MM-DD or YYYY-MM followed
  by " · " when known, then a two-to-four-word label and a colon, then one
  or two plain sentences. Cite the web source for every bullet.
- No investment advice, price talk, or predictions."""


def _domain(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def is_credible(url: str, extra_domains: frozenset[str] | set[str] = frozenset()) -> bool:
    """Historical allowlist check: an official or press-tier source."""
    return tier_of(url, extra_domains) in ("official", "press")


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


_WORD_FIGURE_RE = re.compile(
    r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|"
    r"twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|hundreds|thousands|"
    r"millions|billions|dozens?|several)\s+(?:percent|per\s+cent|million|billion|"
    r"trillion|thousand)\b", re.IGNORECASE)
_COMPANY_FINANCIAL_RE = re.compile(
    r"\b(?:revenues?|turnover|net\s+sales|sales\s+(?:rose|fell|grew|declined|of)|"
    r"net\s+income|net\s+loss|earnings|eps|per\s+share|margins?|profits?|"
    r"cash\s+flows?|free\s+cash|guidance|outlook|forecast|market\s+(?:cap|value)|"
    r"valuation|shares?\s+outstanding|dividends?|buybacks?|ebitda|"
    r"operating\s+income|assets\s+under\s+custody|net\s+deposits)\b")


def _forbidden_background_sentence(text: str, strict: bool = False) -> bool:
    """Enforce the web card's product boundary after model generation.

    Dates, quarter labels, and numbers inside names ("Robinhood 24 Hour
    Market", "Rule 606") are never figures. In the default mode a figure is
    forbidden only when it sits next to the company's own financial vocabulary
    (revenue, margin, EPS ...) - "misled customers about its revenue sources
    ... paid $65 million" is a fine, not a financial result. strict applies to
    community and unknown-web sources: no figures at all, because a number
    from a forum post is not evidence the card can stand behind."""
    lowered = text.casefold()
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
    # One classifier decides what is a figure: dates, years, quarter labels,
    # names ("Robinhood 24 Hour Market", "Rule 606"), identifiers, and
    # citation markers are never figures; money, percentages, scaled and
    # per-share values, and plain counts are.
    figure_windows = [(span.lo, span.hi) for span in numkinds.figures(text)]
    figure_windows += [match.span() for match in _WORD_FIGURE_RE.finditer(text)]
    if not figure_windows:
        return bool(advice_or_prediction)
    if strict:
        return True
    for lo, hi in figure_windows:
        window = lowered[max(0, lo - 70):hi + 70]
        if _COMPANY_FINANCIAL_RE.search(window):
            return True
    return bool(advice_or_prediction)
    if strict:
        return True
    for figure in figures:
        window = lowered[max(0, figure.start() - 70):figure.end() + 70]
        if _COMPANY_FINANCIAL_RE.search(window):
            return True
    return bool(advice_or_prediction)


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


_FOLLOWUPS_RE = re.compile(r"^\s*(?:\*\*)?follow[- ]?ups?(?:\*\*)?\s*:?\s*$", re.IGNORECASE | re.MULTILINE)
_FOLLOWUP_LINE_RE = re.compile(r"^\s*(?:[-*\u2022]|\d+[.)])\s*\(?(?P<kind>filings?|web)\)?\s*[:\-\u00b7]?\s*(?P<text>.+?)\s*$", re.IGNORECASE)
_DATE_PREFIX_RE = re.compile(r"^(?P<date>(?:19|20)\d{2}(?:-\d{2}(?:-\d{2})?)?)\s*[\u00b7|:\-]\s*")
_WHO_IS_RE = re.compile(r"^(?:who|what)\s+(?:is|are|was)\b", re.IGNORECASE)


def split_followups(text: str) -> tuple[str, list[dict]]:
    """Separate the trailing FOLLOW-UPS section from the bullet text.

    Returns the bullet text (offsets unchanged, so citations still apply)
    and up to four {"text", "kind"} follow-ups, kind "filings" or "web"."""
    match = _FOLLOWUPS_RE.search(text)
    if not match:
        return text, []
    body, tail = text[:match.start()], text[match.end():]
    followups: list[dict] = []
    seen: set[str] = set()
    for line in tail.splitlines():
        parsed = _FOLLOWUP_LINE_RE.match(line)
        if not parsed:
            continue
        question = _clean_sentence(parsed.group("text")).strip()
        if not question.endswith("?"):
            question += "?"
        key = question.casefold()
        if len(question) > 160 or key in seen:
            continue
        seen.add(key)
        kind = "filings" if parsed.group("kind").lower().startswith("filing") else "web"
        followups.append({"text": question, "kind": kind})
        if len(followups) == 4:
            break
    return body, followups


def _unit_date(unit: str) -> str | None:
    match = _DATE_PREFIX_RE.match(re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s+", "", unit))
    return match.group("date") if match else None


def _order_units(units: list[tuple[str, list[str], str]]) -> list[tuple[str, list[str], str]]:
    """Who-is line first, then dated units newest first, then the rest."""
    who = [unit for unit in units if _WHO_IS_RE.match(unit[0])]
    rest = [unit for unit in units if unit not in who]
    dated_rest = sorted((unit for unit in rest if _unit_date(unit[0])),
                        key=lambda unit: _unit_date(unit[0]) or "", reverse=True)
    undated = [unit for unit in rest if not _unit_date(unit[0])]
    return who + dated_rest + undated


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
    tiers: tuple[str, ...] | None = None,
) -> dict | None:
    """Keep only units (bullets or sentences) carrying a citation whose
    source tier is allowed, and apply that tier's writing rules.

    Filtering a source must also filter every claim attributed to that source.
    This prevents an untrusted sentence from remaining beside a credible but
    unrelated source list. tiers defaults to the historical allowlist
    (official and press); callers pass the user's setting.
    """
    if not text.strip() or "NO_BACKGROUND" in text:
        return None
    allowed = tuple(tiers) if tiers else ("official", "press")
    rank = {tier: index for index, tier in enumerate(TIERS)}
    eligible: list[dict] = []
    for annotation in annotations:
        url = str(annotation.get("url") or "")
        start, end = annotation.get("start"), annotation.get("end")
        if not url or start is None or end is None:
            continue
        tier = tier_of(url, extra_domains)
        if tier not in allowed:
            continue
        eligible.append({**annotation, "tier": tier})

    used_urls: list[str] = []
    tier_by_url: dict[str, str] = {}
    supported: list[tuple[str, list[str], str]] = []
    dropped = 0
    dropped_examples: list[dict] = []   # why units vanished, for the benchmark

    def drop(unit: str, reason: str) -> None:
        nonlocal dropped
        dropped += 1
        if len(dropped_examples) < 6:
            dropped_examples.append({"reason": reason, "unit": _clean_sentence(unit)[:200]})
        rule = ("web_no_citation" if reason == "no citation"
                else "web_source_tier" if reason.startswith("source tier")
                else "web_figure_rule")
        rule_events.record(rule, "fail", _clean_sentence(unit), reason=reason)

    for start, end, unit in _unit_spans(text):
        unit_urls: list[str] = []
        blocked_tiers: list[str] = []
        for annotation in annotations:
            if not (annotation.get("start") is not None and annotation.get("end") is not None
                    and annotation["start"] < end and start < annotation["end"]):
                continue
            url = str(annotation.get("url") or "")
            tier = tier_of(url, extra_domains)
            if tier not in allowed:
                blocked_tiers.append(tier)
                continue
            if url not in unit_urls:
                unit_urls.append(url)
            tier_by_url.setdefault(url, tier)
        if not unit_urls:
            drop(unit, ("source tier not allowed: " + ",".join(sorted(set(blocked_tiers))))
                 if blocked_tiers else "no citation")
            continue
        # A unit is as trustworthy as its best source.
        unit_tier = min((tier_by_url[url] for url in unit_urls), key=lambda tier: rank[tier])
        cleaned = _clean_sentence(unit)
        if not cleaned:
            drop(unit, "empty")
            continue
        if _forbidden_background_sentence(cleaned, strict=unit_tier in ("community", "web")):
            drop(unit, f"forbidden wording for {unit_tier} tier")
            continue
        for url in unit_urls:
            if url not in used_urls:
                used_urls.append(url)
        supported.append((cleaned, unit_urls, unit_tier))
        if len(supported) == 7:
            break
    if not supported:
        return None

    supported = _order_units(supported)
    # Number sources in display order, so [W1] is the first bullet's source.
    used_urls = []
    for _sentence, urls, _tier in supported:
        for url in urls:
            if url not in used_urls:
                used_urls.append(url)
    number_by_url = {url: index + 1 for index, url in enumerate(used_urls)}
    first_by_url = {annotation["url"]: annotation for annotation in eligible}
    rendered = []
    prefix = "- " if len(supported) > 1 else ""
    for sentence, urls, _tier in supported:
        markers = " ".join(f"[W{number_by_url[url]}]" for url in urls)
        rendered.append(f"{prefix}{sentence} {markers}")
    # Cut on whole units, never mid-sentence, and keep only the sources
    # still cited.
    lines: list[str] = []
    total = 0
    for line in rendered:
        if lines and total + len(line) + 1 > 3600:
            break
        lines.append(line)
        total += len(line) + 1
    kept_markers = {int(number) for number in re.findall(r"\[W(\d+)\]", "\n".join(lines))}
    sources = [
        {
            "n": number_by_url[url],
            "title": _display_title(first_by_url[url].get("title") or "", url),
            "url": _clean_url(url),
            "domain": _domain(url),
            "tier": tier_by_url[url],
        }
        for url in used_urls if number_by_url[url] in kept_markers
    ]
    return {"text": "\n".join(lines), "sources": sources,
            "tiers": sorted({source["tier"] for source in sources}, key=lambda tier: rank[tier]),
            "dropped_units": dropped, "dropped_examples": dropped_examples}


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


def _annotation_dict(annotation) -> dict | None:
    if getattr(annotation, "type", "") != "url_citation":
        return None
    return {"title": getattr(annotation, "title", "") or "",
            "url": getattr(annotation, "url", "") or "",
            "start": getattr(annotation, "start_index", None),
            "end": getattr(annotation, "end_index", None)}


def _collect_output(response) -> tuple[str, list[dict]]:
    """Text and url_citation annotations from a completed Responses object."""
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
                parsed = _annotation_dict(annotation)
                if parsed:
                    annotations.append(parsed)
    return text, annotations


def consume_stream(events, on_lines=None) -> tuple[str, list[dict], object]:
    """Fold Responses streaming events into (text, annotations, final).

    on_lines(text_so_far) is called each time a new complete line has
    arrived, so a caller can render bullets as they finish. Annotations for
    a line arrive with or just after its text, which is why rendering waits
    for the following line to begin rather than for the newline itself.
    """
    text = ""
    annotations: list[dict] = []
    final = None
    last_rendered: tuple[int, int] | None = None

    def maybe_render() -> None:
        nonlocal last_rendered
        if on_lines is None or "\n" not in text:
            return
        ready = text[:text.rfind("\n")]
        key = (len(ready), len(annotations))
        if key == last_rendered:
            return
        last_rendered = key
        try:
            on_lines(ready, list(annotations))
        except Exception:
            pass

    for event in events:
        kind = getattr(event, "type", "")
        if kind == "response.output_text.delta":
            text += getattr(event, "delta", "") or ""
            maybe_render()
        elif kind == "response.output_text.annotation.added":
            parsed = _annotation_dict(getattr(event, "annotation", None))
            if parsed:
                annotations.append(parsed)
                maybe_render()
        elif kind == "response.completed":
            final = getattr(event, "response", None)
    return text, annotations, final


def assemble_card(text: str, annotations: list[dict], *, tiers: tuple[str, ...],
                  extra_domains: frozenset[str] | set[str] = frozenset(),
                  company_names: list[str] | None = None,
                  tickers: list[str] | None = None) -> dict | None:
    """Bullets filtered by source tier plus the parsed follow-ups."""
    body, followups = split_followups(text)
    result = source_bound_background(body, annotations, extra_domains=extra_domains,
                                     tiers=tiers)
    if result and not _mentions_company(result["text"], company_names or [], tickers):
        return None
    if result:
        result["followups"] = followups
    return result


def drop_shown(card: dict | None, exclude_urls: list[str] | set[str] | None) -> dict | None:
    """Remove bullets whose every source the conversation already showed,
    and the sources no remaining bullet cites. A bullet that also cites a
    new source stays: it carries something new."""
    if not card or not exclude_urls:
        return card
    excluded = {_clean_url(str(url)) for url in exclude_urls}
    by_number = {int(source["n"]): source for source in card.get("sources") or []}
    kept_lines: list[str] = []
    for line in str(card.get("text") or "").split("\n"):
        numbers = [int(n) for n in re.findall(r"\[W(\d+)\]", line)]
        urls = [by_number[n]["url"] for n in numbers if n in by_number]
        if urls and all(_clean_url(str(url)) in excluded for url in urls):
            continue
        kept_lines.append(line)
    kept_numbers = {int(n) for n in re.findall(r"\[W(\d+)\]", "\n".join(kept_lines))}
    sources = [source for source in card.get("sources") or [] if int(source["n"]) in kept_numbers]
    if not kept_lines or not sources:
        return None
    rank = {tier: index for index, tier in enumerate(TIERS)}
    return {**card, "text": "\n".join(kept_lines), "sources": sources,
            "tiers": sorted({s["tier"] for s in sources}, key=lambda tier: rank.get(tier, 99))}


def _shown_block(shown_titles: list[str], exclude_urls: list[str]) -> str:
    if not (shown_titles or exclude_urls):
        return ""
    return ("\n\nALREADY SHOWN TO THIS READER EARLIER IN THE CONVERSATION (do not repeat these "
            "items or their sources; find what is new for this question):\n"
            + "\n".join(f"- {title[:100]}" for title in shown_titles[-10:])
            + ("\n" if shown_titles else "")
            + "\n".join(f"- {url}" for url in exclude_urls[-10:]))


def _community_pass(client, *, question: str, company: str,
                    company_domains: frozenset[str] | set[str],
                    company_names: list[str] | None, tickers: list[str] | None,
                    exclude_urls: list[str], shown_titles: list[str]) -> tuple[dict | None, dict | None]:
    """A second, community-only search when the first cited no forum or
    social discussion. The search is restricted to the community hosts at
    the tool level, so the model cannot drift back to press; the card is
    then bound to community sources only, under that tier's writing rules.
    Any failure leaves the first card as it was."""
    prompt = _COMMUNITY_PROMPT.format(question=question, company=company) + _shown_block(shown_titles, exclude_urls)
    tool = {"type": "web_search",
            "search_context_size": settings.enrich_search_context_size or "medium",
            "filters": {"allowed_domains": list(COMMUNITY_SEARCH_DOMAINS)}}
    model = settings.enrich_model or settings.gen_model
    try:
        consume_provider_request([prompt])
        response = client.responses.create(model=model, tools=[tool], input=prompt,
                                           max_output_tokens=settings.enrich_max_output_tokens)
    except Exception:
        return None, None
    text, annotations = _collect_output(response)
    card = drop_shown(assemble_card(text, annotations, tiers=("community",), extra_domains=company_domains,
                                    company_names=company_names, tickers=tickers), exclude_urls)
    return card, usage_of(response, str(model or ""))


def _bulleted(text: str) -> list[str]:
    # A single-unit card renders without the bullet prefix; merged cards
    # always show bullets.
    return [line if line.startswith("- ") else "- " + line
            for line in str(text or "").split("\n") if line.strip()]


def _merge_cards(first: dict, extra: dict) -> dict:
    """Append the community bullets after the first card's, renumbering their
    source markers to continue the first card's numbering. A URL both cards
    cite keeps its first number. Follow-ups stay the first card's."""
    number_by_url = {source["url"]: int(source["n"]) for source in first.get("sources") or []}
    next_number = max(number_by_url.values(), default=0) + 1
    sources = list(first.get("sources") or [])
    remap: dict[int, int] = {}
    for source in extra.get("sources") or []:
        if source["url"] in number_by_url:
            remap[int(source["n"])] = number_by_url[source["url"]]
            continue
        number_by_url[source["url"]] = next_number
        remap[int(source["n"])] = next_number
        sources.append({**source, "n": next_number})
        next_number += 1
    renumbered = re.sub(r"\[W(\d+)\]", lambda match: f"[W{remap.get(int(match.group(1)), int(match.group(1)))}]",
                        str(extra.get("text") or ""))
    rank = {tier: index for index, tier in enumerate(TIERS)}
    return {**first, "text": "\n".join(_bulleted(first.get("text") or "") + _bulleted(renumbered)),
            "sources": sources,
            "tiers": sorted({source["tier"] for source in sources}, key=lambda tier: rank.get(tier, 99))}


def _sum_usage(first: dict | None, second: dict | None) -> dict | None:
    if not first or not second:
        return first or second
    return {**first, **{key: int(first.get(key, 0) or 0) + int(second.get(key, 0) or 0)
                        for key in ("input_tokens", "output_tokens", "cached_tokens", "web_search_calls")}}


def enrich(question: str, grounded_answer: str, company: str,
           api_key: str | None = None, movements: str = "",
           tickers: list[str] | None = None,
           company_names: list[str] | None = None,
           tiers: tuple[str, ...] | None = None,
           on_partial=None,
           exclude_urls: list[str] | None = None,
           shown_titles: list[str] | None = None) -> dict | None:
    """One web-searching model call. Returns {text, sources, tiers, followups}
    or None. tiers is the user's source setting; on_partial, when given,
    receives a provisional card each time a bullet completes. exclude_urls
    and shown_titles are what this conversation already showed: the model
    is asked for new items and any bullet resting only on shown sources is
    dropped."""
    tiers = tuple(tiers) if tiers else TIERS
    exclude_urls = list(exclude_urls or [])
    shown_titles = [title for title in (shown_titles or []) if title]
    shown_key = hashlib.sha256("|".join(sorted(exclude_urls)).encode("utf-8")).hexdigest()[:12] if exclude_urls else ""
    cache_key = _cache_key(question, company, f"{movements}|{','.join(tiers)}|{shown_key}")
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
        tier_instruction=_tier_instruction(tiers),
    )
    prompt += _shown_block(shown_titles, exclude_urls)
    company_domains = _company_domains(tickers)
    # Filter at search time only when the user narrowed the tiers: the API
    # takes an allowlist of at most 20 domains, which cannot express "the
    # open web minus lookalikes"; the tier classifier does that afterwards.
    allowed_domains: list[str] | None = None
    if "community" not in tiers and "web" not in tiers:
        preferred = (sorted(company_domains) + sorted(_operator_domains())
                     + _PREFERRED_SEARCH_DOMAINS)
        if "press" not in tiers:
            preferred = sorted(company_domains) + [
                d for d in _PREFERRED_SEARCH_DOMAINS if tier_of(f"https://{d}/") == "official"]
        allowed_domains = list(dict.fromkeys(preferred))[:20]

    def partial(text_so_far: str, annotations_so_far: list[dict]) -> None:
        if on_partial is None or _FOLLOWUPS_RE.search(text_so_far):
            return
        card = drop_shown(assemble_card(text_so_far, annotations_so_far, tiers=tiers,
                                        extra_domains=company_domains,
                                        company_names=company_names, tickers=tickers), exclude_urls)
        if card:
            on_partial({**card, "streaming": True})

    text, annotations = "", []
    got_response = False
    final_response = None
    for tool_type in ("web_search", "web_search_preview"):
        tool: dict = {"type": tool_type,
                      "search_context_size": settings.enrich_search_context_size or "medium"}
        if tool_type == "web_search" and allowed_domains:
            tool["filters"] = {"allowed_domains": allowed_domains}
        kwargs = dict(model=settings.enrich_model or settings.gen_model, tools=[tool], input=prompt,
                      # Not the general chat cap: a reasoning model spends this
                      # budget on hidden reasoning plus its own web searches
                      # before writing anything.
                      max_output_tokens=settings.enrich_max_output_tokens)
        try:
            consume_provider_request([prompt])
            if on_partial is not None:
                events = client.responses.create(stream=True, **kwargs)
                text, annotations, final_response = consume_stream(events, on_lines=partial)
            else:
                final_response = client.responses.create(**kwargs)
                text, annotations = _collect_output(final_response)
            got_response = True
            break
        except Exception:
            continue
    if not got_response:
        return None

    result = drop_shown(assemble_card(text, annotations, tiers=tiers, extra_domains=company_domains,
                                      company_names=company_names, tickers=tickers), exclude_urls)
    usage = usage_of(final_response, str(kwargs.get("model") or ""))
    if result and "community" in tiers and "community" not in (result.get("tiers") or []):
        # The open-web search rarely surfaces forums; ask for them explicitly.
        extra, extra_usage = _community_pass(
            client, question=question, company=company, company_domains=company_domains,
            company_names=company_names, tickers=tickers, exclude_urls=exclude_urls,
            shown_titles=shown_titles)
        if extra:
            result = _merge_cards(result, extra)
        usage = _sum_usage(usage, extra_usage)
    if result:
        _cache_store(cache_key, result)
        if usage:
            # A fresh call's usage travels with the card so the answer's cost
            # includes it; a cached card costs nothing and carries none.
            result = {**result, "usage": usage}
    return result


def usage_of(response, model: str) -> dict | None:
    """Tokens and web searches of one Responses API call, or None."""
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    try:
        details = getattr(usage, "input_tokens_details", None)
        return {"model": model,
                "input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
                "output_tokens": int(getattr(usage, "output_tokens", 0) or 0),
                "cached_tokens": int(getattr(details, "cached_tokens", 0) or 0) if details is not None else 0,
                "web_search_calls": sum(1 for item in (getattr(response, "output", None) or [])
                                        if getattr(item, "type", "") == "web_search_call")}
    except Exception:
        return None
