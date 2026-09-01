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

import os
import re
from urllib.parse import urlparse

from fa.config import settings
from fa.model_budget import consume_provider_request, provider_max_retries

# Credibility allowlist: our stand-in for a ranking stack. Wire services and
# papers of record, official sources, and reference sites. Subdomains match.
CREDIBLE_DOMAINS = {
    "sec.gov", "federalreserve.gov", "justice.gov", "ftc.gov", "treasury.gov",
    "reuters.com", "apnews.com", "bloomberg.com", "wsj.com", "ft.com",
    "nytimes.com", "cnbc.com", "economist.com", "axios.com", "barrons.com",
    "theverge.com", "arstechnica.com", "techcrunch.com", "wired.com",
    "wikipedia.org", "cisa.gov", "nist.gov",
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

Rules:
- First infer the user's underlying intent - why they are asking - then
  search to serve that intent: causes and consequences, competitive context,
  definitions of terms, and what the filing leaves unnamed.
- Write 2 to 5 sentences of background only: identify entities, explain
  context, name what the filing leaves unnamed. Plain everyday language.
- Every sentence must come from the web sources you found; cite your web
  sources for every claim.
- Prefer official sources, wire services, and major outlets.
- Use no figures at all: no digits, amounts, percentages, or spelled-out
  quantities anywhere except years and quarter names like Q1 2026. Describe
  magnitudes in words ("a one-time tariff benefit", "higher aluminum
  costs"); the filings-grounded answer owns every number. If a web source
  conflicts with a filing, the filing governs.
- No investment advice, price talk, or predictions. Plain prose, no markdown.
- If you cannot find reliable background, reply exactly NO_BACKGROUND."""


def _domain(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def is_credible(url: str) -> bool:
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
    allowed = CREDIBLE_DOMAINS | _operator_domains()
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
    text = re.sub(r"\s*\(\[[^\]]*\]\([^)]*\)\)", "", text)
    text = re.sub(r"\[([^\]]*)\]\((?:https?://)[^)]*\)", r"\1", text)
    text = re.sub(r"\s*\[W\d+\]", "", text, flags=re.IGNORECASE)
    return re.sub(r"[ \t]{2,}", " ", text.replace("**", "")).strip()


def _forbidden_background_sentence(text: str) -> bool:
    """Enforce the web card's product boundary after model generation."""
    lowered = text.casefold()
    advice_or_prediction = re.search(
        r"\b(?:invest[a-z]*|accumulat[a-z]*|acquir[a-z]*|own[a-z]*|"
        r"merit[a-z]*|opportunit[a-z]*|holders?|traders?|analysts?|buy|sell|"
        r"hold|purchase|purchasing|dispose|reduce|add|trim|exit|avoid|divest|"
        r"worth|recommend(?:s|ed|ing|ation)?|suggest(?:s|ed|ing)?|"
        r"advis(?:e|es|ed|ing)|ratings?|rated|upgrade|downgrade|overweight|"
        r"underweight|investment advice|price target|target price|stock price|"
        r"share price|security|securities|entry point|attractive|unattractive|"
        r"compelling|appealing|favorable|unfavorable|opportunity|upside|downside|"
        r"cheap|expensive|undervalued|overvalued|bullish|bearish|bargain|steal|"
        r"risk.reward|portfolio|position|exposure|should|"
        r"will (?:rise|fall|double|drop|increase|decrease)|"
        r"expected to|forecast|predicts?|likely to|outperform|underperform)\b",
        lowered,
    )
    # The boundary is FIGURES, not the financial lexicon: this card exists to
    # explain financial context in prose, so topic words (revenue, quarter,
    # guidance) are fine while every number stays in the filing-grounded
    # path. Digits are permitted only in period shapes - years, quarter
    # labels, and month-day dates - because a sentence about "Q1 2026" is
    # context, not a figure.
    stripped = re.sub(r"\b(?:19|20)\d{2}\b", " ", lowered)
    stripped = re.sub(r"\bq[1-4]\b", " ", stripped)
    stripped = re.sub(
        r"\b(?:january|february|march|april|may|june|july|august|september|"
        r"october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|"
        r"oct|nov|dec)\.?\s+\d{1,2}\b",
        " ",
        stripped,
    )
    figure = re.search(
        r"[\d$%€£]|\b(?:usd|dollars?|percent|per\s+cent|hundred|thousand|"
        r"million|billion|trillion|dozen|score|basis\s+points?|bps)\b",
        stripped,
    )
    return bool(advice_or_prediction or figure)


def source_bound_background(text: str, annotations: list[dict]) -> dict | None:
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
        if not is_credible(url) or not isinstance(end, int):
            continue
        if not 0 < end <= len(text):
            continue
        eligible.append(annotation)

    if not eligible:
        return None

    used_urls: list[str] = []
    supported_sentences: list[tuple[str, list[str]]] = []
    for start, end, sentence in _sentence_spans(text):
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
        if len(supported_sentences) == 4:
            break

    if not supported_sentences:
        return None

    number_by_url = {url: index + 1 for index, url in enumerate(used_urls)}
    first_by_url = {annotation["url"]: annotation for annotation in eligible}
    sources = [
        {
            "n": number_by_url[url],
            "title": first_by_url[url].get("title") or _domain(url),
            "url": url,
            "domain": _domain(url),
        }
        for url in used_urls
    ]
    rendered = []
    for sentence, urls in supported_sentences:
        markers = " ".join(f"[W{number_by_url[url]}]" for url in urls)
        rendered.append(f"{sentence} {markers}")
    return {"text": " ".join(rendered)[:1600], "sources": sources}


def enrich(question: str, grounded_answer: str, company: str,
           api_key: str | None = None) -> dict | None:
    """One web-searching model call. Returns {text, sources} or None."""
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
    )
    response = None
    for tool_type in ("web_search", "web_search_preview"):
        try:
            consume_provider_request([prompt])
            # Not the general chat cap: a reasoning model spends this budget
            # on hidden reasoning plus its own web searches before writing
            # anything; the 1200-token chat cap starves the call every time.
            response = client.responses.create(
                model=settings.gen_model,
                tools=[{"type": tool_type}],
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

    return source_bound_background(text, annotations)
