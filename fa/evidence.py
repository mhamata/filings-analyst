"""Normalise filing prose before a figure is bound to it.

Filings pack several facts into one sentence in ways a per-figure binder
cannot read:

* distributive lists: "we repurchased 70 million and 262 million shares for
  $12.6 billion and $36.7 billion during the third quarter and first nine
  months of fiscal year 2026, respectively" - the unit attaches to the last
  item and each period belongs to one figure;
* appositive pairs: "increased $89 million, or 2%" - two figures, one fact;
* explanatory tails: "... increased $89 million, driven by higher costs
  partially offset by an increase in revenue" - other metrics named as
  causes, not as subjects;
* parenthetical conversions: "a €2.4 billion ($2.7 billion as of June 27,
  2017) fine" - a second figure for the same fact.

These functions rewrite such sentences into the simple one-figure-one-
subject-one-period shape the binder verifies, without exception lists tied
to particular companies or metrics.
"""
from __future__ import annotations

import re

_FIG = (r"(?:[$€£¥]\s?)?\(?-?\d[\d,]*(?:\.\d+)?\)?(?:\s*(?:trillion|billion|million|thousand|bn|mm|tn))?"
        r"(?:\s*%|\s+percent)?")
# One list item: a figure, optionally with its appositive ("$61 million, or 16%").
_ITEM = rf"{_FIG}(?:,\s*or\s+{_FIG})?"
_FIGURE_GROUP_RE = re.compile(
    rf"(?P<items>{_ITEM}(?:,\s*{_ITEM})*),?\s+and\s+(?P<last>{_ITEM})(?!\s*(?:%|percent|trillion|billion|million|thousand))",
    re.IGNORECASE)
_PERIOD_NOUN = (r"(?:(?:first|second|third|fourth)\s+(?:quarter|half)|"
                r"(?:first|last)\s+(?:three|six|nine|twelve)\s+months|"
                r"(?:three|six|nine|twelve)\s+months|(?:fiscal\s+)?years?|"
                r"(?:first|second|third|fourth)\s+(?:fiscal\s+)?quarters?)")
_PERIOD_GROUP_RE = re.compile(
    rf"(?P<lead>(?:the\s+|in\s+the\s+|during\s+the\s+)?)"
    rf"(?P<items>{_PERIOD_NOUN}(?:,\s*{_PERIOD_NOUN})*),?\s+and\s+(?P<last>{_PERIOD_NOUN})"
    rf"(?P<tail>(?:\s+(?:of|ended|ending)\s+[^,;.]+?)?)(?=[,;.]|\s+(?:we|our|the|increased|decreased|compared)\b|$)",
    re.IGNORECASE)
# "three and six months ended June 30, 2026": a shared noun after the list.
_SHORT_PERIOD_GROUP_RE = re.compile(
    r"(?P<items>(?:three|six|nine|twelve)(?:,\s*(?:three|six|nine|twelve))*),?\s+and\s+"
    r"(?P<last>three|six|nine|twelve)\s+(?P<noun>months(?:\s+(?:ended|ending)\s+[A-Z][a-z]+\s+\d{1,2},\s+\d{4})?)",
    re.IGNORECASE)
_RESPECTIVELY_RE = re.compile(r",?\s*respectively\b", re.IGNORECASE)
_CAUSAL_RE = re.compile(
    r",?\s*(?:primarily\s+|mainly\s+|largely\s+)?(?:driven\s+by|due\s+to|reflecting|attributable\s+to|"
    r"as\s+a\s+result\s+of|because\s+of|because|owing\s+to|led\s+by|partially\s+offset\s+by|"
    r"offset\s+by|resulting\s+from|on\s+the\s+strength\s+of|helped\s+by|hurt\s+by)\b",
    re.IGNORECASE)
_CONVERSION_RE = re.compile(
    r"\s*\((?:approximately\s+|about\s+)?[$€£¥]\s?\d[\d,]*(?:\.\d+)?\s*(?:trillion|billion|million|thousand)?"
    r"(?:\s+(?:as\s+of|at|on)\s+[^)]*)?\)")


def _split_items(items: str, last: str) -> list[str]:
    # Split on the commas between items, never on the appositive comma inside
    # one item ("$61 million, or 16%").
    parts = [part.strip() for part in re.split(r",(?!\s*or\b)(?![^()]*\))\s*", items) if part.strip()]
    return parts + [last.strip()]


def strip_conversions(text: str) -> str:
    """Drop parenthetical currency conversions: "€2.4 billion ($2.7 billion as
    of June 27, 2017) fine" -> "€2.4 billion fine"."""
    return _CONVERSION_RE.sub("", text)


def expand_distributive(sentence: str) -> list[str]:
    """Return the sentence plus one variant per list position when it
    coordinates figures (and optionally periods) of equal count.

    "repurchased 70 million and 262 million shares ... for $12.6 billion and
    $36.7 billion during the third quarter and first nine months of fiscal
    year 2026, respectively" becomes two sentences, one per period, each with
    one share count and one dollar figure. Groups of different lengths are
    left alone; a sentence with a single coordinated group is expanded only
    when it says "respectively" or a period group pairs with it.
    """
    groups: list[tuple[int, int, list[str]]] = []
    for match in _FIGURE_GROUP_RE.finditer(sentence):
        groups.append((match.start(), match.end(), _split_items(match.group("items"), match.group("last"))))
    for match in _SHORT_PERIOD_GROUP_RE.finditer(sentence):
        noun = match.group("noun")
        items = [f"{item} {noun}" for item in _split_items(match.group("items"), match.group("last"))]
        groups.append((match.start(), match.end(), items))
    for match in _PERIOD_GROUP_RE.finditer(sentence):
        if any(start <= match.start() < end for start, end, _ in groups):
            continue
        tail = match.group("tail") or ""
        items = [f"{match.group('lead')}{item}{tail}" for item in _split_items(match.group("items"), match.group("last"))]
        groups.append((match.start(), match.end(), items))
    if not groups:
        return [sentence]
    sizes = [len(items) for _, _, items in groups]
    size = max(set(sizes), key=sizes.count)
    aligned = [group for group in groups if len(group[2]) == size]
    if size < 2 or (len(aligned) < 2 and not _RESPECTIVELY_RE.search(sentence)):
        return [sentence]
    aligned.sort()
    variants = []
    for index in range(size):
        pieces, cursor = [], 0
        for start, end, items in aligned:
            pieces.append(sentence[cursor:start])
            pieces.append(items[index])
            cursor = end
        pieces.append(sentence[cursor:])
        variant = _RESPECTIVELY_RE.sub("", "".join(pieces))
        variants.append(re.sub(r"\s{2,}", " ", variant).strip())
    return [sentence] + variants


def figure_segment(text: str, position: int) -> str:
    """The part of a sentence that states the figure at `position`: cut at
    explanatory connectors ("driven by", "partially offset by") and at
    semicolons, so metrics named as causes do not count as subjects."""
    boundaries = [0]
    for match in _CAUSAL_RE.finditer(text):
        boundaries.append(match.start())
    for match in re.finditer(r";|[\u2022\u25e6\u25aa]|\s\|\s", text):
        boundaries.append(match.end())
    boundaries.append(len(text))
    boundaries = sorted(set(boundaries))
    for start, end in zip(boundaries, boundaries[1:]):
        if start <= position < end:
            return text[start:end]
    return text


_PARENTHETICAL_RE = re.compile(r"\s*\([^()]*\)")
# A figure with a currency, percent, or scale: "(see Note 12)" is a reference.
_ANY_FIGURE_RE = re.compile(r"[$\u20ac\u00a3\u00a5]\s?\d|\d\s*(?:%|(?:percent|trillion|billion|million|thousand)\b)",
                            re.IGNORECASE)


def strip_other_parentheticals(text: str, keep: str) -> str:
    """Remove parenthetical groups that carry a figure other than `keep`:
    "increased 32% (up 31% in constant currency)" -> "increased 32%"."""
    def drop(match: re.Match) -> str:
        inner = match.group(0)
        if keep and keep in inner:
            return inner
        return "" if _ANY_FIGURE_RE.search(inner) else inner
    return _PARENTHETICAL_RE.sub(drop, text)
