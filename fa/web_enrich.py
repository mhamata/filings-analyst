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

import re
from urllib.parse import urlparse

from fa.config import settings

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
    "netflix.com",
}

_PROMPT = """A user asked about SEC filings and received a filings-grounded
answer. Search the web for background that satisfies the user's underlying
intent beyond what the filing states, then write it up.

User's question: {question}
Company: {company}
The filings-grounded answer they already have (do not restate it):
{grounded}

Rules:
- Write 2 to 4 sentences of background only: identify entities, explain
  context, name what the filing leaves unnamed.
- Every sentence must come from the web sources you found; cite your web
  sources for every claim.
- Prefer official sources, wire services, and major outlets.
- Never state financial figures for {company}; the filings govern those. If a
  web source conflicts with a filing, the filing governs.
- No investment advice, price talk, or predictions. Plain prose, no markdown.
- If you cannot find reliable background, reply exactly NO_BACKGROUND."""


def _domain(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def is_credible(url: str) -> bool:
    host = _domain(url)
    return any(host == d or host.endswith("." + d) for d in CREDIBLE_DOMAINS)


def filter_credible(sources: list[dict]) -> list[dict]:
    """Allowlisted sources only, deduplicated by URL, first-use order kept."""
    seen: set[str] = set()
    kept = []
    for source in sources:
        url = source.get("url") or ""
        if not is_credible(url) or url in seen:
            continue
        seen.add(url)
        kept.append({"n": len(kept) + 1, "title": source.get("title") or _domain(url),
                     "url": url, "domain": _domain(url)})
    return kept[:4]


def enrich(question: str, grounded_answer: str, company: str,
           api_key: str | None = None) -> dict | None:
    """One web-searching model call. Returns {text, sources} or None."""
    from openai import OpenAI
    client = OpenAI(api_key=api_key or settings.openai_api_key)

    response = None
    for tool_type in ("web_search", "web_search_preview"):
        try:
            response = client.responses.create(
                model=settings.gen_model,
                tools=[{"type": tool_type}],
                input=_PROMPT.format(question=question, company=company,
                                     grounded=grounded_answer[:700]))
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
                        "end": getattr(annotation, "end_index", None)})

    if not text.strip() or "NO_BACKGROUND" in text:
        return None
    sources = filter_credible(annotations)
    if not sources:  # nothing credible survived: no unattributed background
        return None

    number_by_url = {s["url"]: s["n"] for s in sources}
    placed: set[tuple] = set()
    for annotation in sorted(annotations,
                             key=lambda a: -(a["end"] or 0)):
        n = number_by_url.get(annotation["url"])
        if n is None or annotation["end"] is None:
            continue
        key = (annotation["url"], annotation["end"])
        if key in placed or annotation["end"] > len(text):
            continue
        placed.add(key)
        text = text[:annotation["end"]] + f" [W{n}]" + text[annotation["end"]:]

    # The [Wn] markers now carry attribution; the model's inline markdown
    # links duplicate them (and render as clutter), so strip them after
    # insertion, when character offsets no longer matter.
    text = re.sub(r"\s*\(\[[^\]]*\]\([^)]*\)\)", "", text)     # ([site](url))
    text = re.sub(r"\[([^\]]*)\]\((?:https?://)[^)]*\)", r"\1", text)  # [t](url)
    text = re.sub(r"[ \t]{2,}", " ", text.replace("**", "")).strip()
    return {"text": text[:1600], "sources": sources}
