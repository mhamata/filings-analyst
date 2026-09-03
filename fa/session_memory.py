"""What a conversation has already put in front of the reader.

The chat checkpoints every turn, but until now only the rewrite step read
the history, and only to turn a follow-up into a standalone question. The
generator, the web background card, the risk flags, and the report card
each ran as if the question were the first of the session, so a third
answer restated the second: the same management explanation, the same
regulatory penalties on the web card, the same headline table.

This module is the memory the writer hears. `digest` records what one turn
covered (facts, passages, findings, headings, the sentences themselves, and
the web items shown); `merge` folds a session's turns into one view;
`repeated` finds sentences of a new draft that restate an earlier answer;
`already_said_block` renders the compact reminder the generator receives.
Pure functions over the checkpointed history: no model, no database.
"""
from __future__ import annotations

import hashlib
import re

_MARKER_RE = re.compile(r"\[(?:F|D|W)?\d+\]", re.IGNORECASE)
_WORD_RE = re.compile(r"[a-z0-9][a-z0-9.%$'-]*")
_STOPWORDS = frozenset("""
a an the and or but of to in on at for from by with as is was were be been are it its
this that these those than then so which who whom whose what when where how also into
over under between while because about after before during against per versus vs
""".split())
MAX_SENTENCES = 80
REPEAT_THRESHOLD = 0.8
_FLAGS_HEADING_RE = re.compile(r"(?im)^\s*what the filings flag:\s*$")
_HEADING_LINE_RE = re.compile(r"^[^\n]{2,90}:\s*$")


def normalize_sentence(text: str) -> str:
    plain = _MARKER_RE.sub(" ", text)
    plain = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", plain)
    return " ".join(plain.casefold().replace("’", "'").split())


def _tokens(sentence: str) -> frozenset[str]:
    return frozenset(word for word in _WORD_RE.findall(sentence) if word not in _STOPWORDS)


def sentences_of(answer: str) -> list[str]:
    """The answer's sentences, normalized, headings and short fragments
    dropped, at most MAX_SENTENCES."""
    out: list[str] = []
    for line in (answer or "").split("\n"):
        stripped = line.strip()
        if not stripped or _HEADING_LINE_RE.match(stripped):
            continue
        for piece in re.split(r"(?<=[.!?])\s+(?=[A-Z\"'“(\[])", stripped):
            normalized = normalize_sentence(piece)
            if len(_tokens(normalized)) >= 5:
                out.append(normalized)
    return out[:MAX_SENTENCES]


def similarity(a: str, b: str) -> float:
    """Token Jaccard over content words: 1.0 is the same sentence."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _passage_identity(block: dict) -> str:
    text = " ".join(str(block.get("text") or "").split())[:160]
    return (f"{block.get('accession') or ''}#{block.get('section') or ''}#"
            f"{hashlib.sha1(text.encode('utf-8')).hexdigest()[:10]}")


def _flag_markers(answer: str) -> set[int]:
    """The passage numbers cited under the flags heading."""
    match = _FLAGS_HEADING_RE.search(answer or "")
    if not match:
        return set()
    section = answer[match.end():]
    next_heading = re.search(r"(?m)^[^\n]{2,90}:\s*$", section)
    if next_heading:
        section = section[:next_heading.start()]
    return {int(n) for n in re.findall(r"\[(\d+)\]", section)}


def digest(answer: str, blocks: list[dict] | None, payload: dict | None,
           report: dict | None, analysis: dict | None) -> dict:
    """What this turn covered, in identities that survive renumbering."""
    analysis = analysis or {}
    answer = answer or ""
    cited_numbers = {int(n) for n in re.findall(r"\[(\d+)\]", answer)}
    passages, flags = [], []
    flag_numbers = _flag_markers(answer)
    for block in blocks or []:
        number = block.get("n")
        if number is None or int(number) not in cited_numbers:
            continue
        identity = _passage_identity(block)
        passages.append(identity)
        if int(number) in flag_numbers:
            flags.append(identity)
    used_ids = {m.group(1).upper() for m in re.finditer(r"\[([FD]\d+)\]", answer, re.IGNORECASE)}
    facts: list[str] = []
    for company in (payload or {}).get("per_company", []) or []:
        for result in company.get("results", []) or []:
            if str(result.get("evidence_id") or "").upper() in used_ids:
                facts.append(f"cell:{result.get('metric')}@{result.get('period_label') or result.get('end')}")
    for fact in (payload or {}).get("derived", []) or []:
        if str(fact.get("evidence_id") or "").upper() in used_ids:
            facts.append(f"derived:{fact.get('key')}@{fact.get('period_label')}")
    headings = [line.strip().rstrip(":") for line in answer.split("\n")
                if _HEADING_LINE_RE.match(line.strip()) and not _MARKER_RE.search(line)]
    frame = ((report or {}).get("frame") or {}).get("key") if report else None
    return {
        "tickers": list(analysis.get("tickers") or []),
        "route": analysis.get("route"),
        "frame": frame,
        "report": bool(report),
        "findings": [f.get("key") for f in (report or {}).get("findings", []) if f.get("key")],
        "facts": list(dict.fromkeys(facts)),
        "passages": list(dict.fromkeys(passages)),
        "flags": list(dict.fromkeys(flags)),
        "headings": headings,
        "sentences": sentences_of(answer),
        "urls": [],
    }


def web_digest(enrichment: dict | None) -> dict:
    sources = (enrichment or {}).get("sources") or []
    return {"urls": [str(s.get("url")) for s in sources if s.get("url")],
            "web_titles": [str(s.get("title") or "") for s in sources]}


def merge(history: list[dict] | None) -> dict:
    """Everything the session's earlier turns covered, in order."""
    merged: dict = {"tickers": [], "frames": [], "report_tickers": [], "findings": [], "facts": [],
                    "passages": [], "flags": [], "headings": [], "sentences": [], "urls": [],
                    "web_titles": [], "turns": 0}
    for entry in history or []:
        covered = entry.get("covered") if isinstance(entry, dict) else None
        if not covered:
            continue
        if entry.get("role") == "assistant":
            merged["turns"] += 1
        for key in ("tickers", "findings", "facts", "passages", "flags", "headings",
                    "sentences", "urls", "web_titles"):
            for value in covered.get(key) or []:
                if value not in merged[key]:
                    merged[key].append(value)
        if covered.get("frame"):
            merged["frames"].append(covered["frame"])
        if covered.get("report"):
            for ticker in covered.get("tickers") or []:
                if ticker not in merged["report_tickers"]:
                    merged["report_tickers"].append(ticker)
    return merged


def repeated(draft: str, covered: dict, threshold: float = REPEAT_THRESHOLD) -> list[tuple[str, float]]:
    """Sentences of the draft that restate a sentence of an earlier answer."""
    earlier = covered.get("sentences") or []
    if not earlier:
        return []
    out: list[tuple[str, float]] = []
    for sentence in sentences_of(draft):
        best = max((similarity(sentence, old) for old in earlier), default=0.0)
        if best >= threshold:
            out.append((sentence, round(best, 3)))
    return out


def already_said_block(covered: dict, limit: int = 24) -> str:
    """The reminder the generator receives: what the reader has already
    been told in this conversation."""
    sentences = covered.get("sentences") or []
    if not sentences:
        return ""
    recent = sentences[-limit:]
    lines = ["ALREADY SAID IN THIS CONVERSATION (the reader has these; do not restate them. "
             "If one is needed, refer back in a clause such as \"as covered above\" and add only "
             "what is new. Answer the new question, not the earlier ones):"]
    lines.extend(f"  - {sentence[:180]}" for sentence in recent)
    if covered.get("web_titles"):
        lines.append("  web items already shown: " + "; ".join(
            title[:60] for title in covered["web_titles"][-8:] if title))
    return "\n".join(lines)
