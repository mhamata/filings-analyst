"""Sweep real filing text through the number classifier.

Two checks that find the next "24 Hour Market" before a user does:
  1. Every capitalised phrase that contains a digit ("Robinhood 24 Hour
     Market", "Model 3", "Series 2025", "Rule 606") must not classify as a
     plain count.
  2. The overall kind distribution over a sample of chunks is printed, so a
     sudden jump in "count" or "identifier" shows a regression.

Read-only against the local corpus. Usage: python -m eval.number_sweep --chunks 3000
"""
from __future__ import annotations

import argparse
import collections
import json
import re

from fa import db, numbers

# A capitalised word (brand, product, rule word) next to a number, with the
# number not preceded by a quantity word: the shapes that are names.
_NAME_PHRASE_RE = re.compile(
    r"\b(?:(?:[A-Z][A-Za-z&'.-]*\s+)\d{1,4}(?:\s+[A-Z][A-Za-z]+)?|\d{1,3}\s+[A-Z][a-z]+\s+[A-Z][a-z]+)\b")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])")


def sentences(text: str):
    """Prose sentences only: in a flattened table row a value runs straight
    into the next row's capitalised label ("3,309 Net Pricing"), which is a
    quantity, not a name, and would swamp the name check with false alarms."""
    for sentence in _SENTENCE_RE.split(" ".join(text.split())):
        if 20 <= len(sentence) <= 600 and " | " not in sentence:
            yield sentence


def run(limit: int) -> dict:
    conn = db.connect()
    try:
        rows = conn.execute(
            "select content from chunks where length(content) > 200 order by random() limit %s",
            (limit,)).fetchall()
    finally:
        conn.close()
    kinds = collections.Counter()
    offenders: list[dict] = []
    checked_phrases = 0
    for (text,) in rows:
        for sentence in sentences(text):
            spans = numbers.classify_numbers(sentence)
            kinds.update(span.kind for span in spans)
            for phrase in _NAME_PHRASE_RE.finditer(sentence):
                previous = re.search(r"([A-Za-z]+)\s*$", sentence[:phrase.start()])
                if previous and previous.group(1).lower() in numbers._QUANTITY_WORDS:
                    continue
                # "Includes 207,498,721 shares": a quantity word or a
                # comma-grouped value is a count however it is capitalised.
                leading = re.match(r"([A-Za-z&'.-]+)\s", phrase.group(0))
                if leading and leading.group(1).lower() in (numbers._QUANTITY_WORDS | numbers._FUNCTION_WORDS):
                    continue
                if re.search(r"\d,\d", sentence[phrase.start():phrase.end() + 4]):
                    continue
                digit = re.search(r"\d+", phrase.group(0))
                position = phrase.start() + digit.start()
                span = next((s for s in spans if s.lo <= position < s.hi), None)
                if span is None:
                    continue
                checked_phrases += 1
                if span.kind == "count" and len(offenders) < 40:
                    offenders.append({"phrase": phrase.group(0), "sentence": sentence[:160]})
    total = sum(kinds.values()) or 1
    report = {
        "chunks": len(rows),
        "numbers": total,
        "distribution": {kind: round(count / total, 3) for kind, count in kinds.most_common()},
        "capitalised_phrases_checked": checked_phrases,
        "capitalised_phrases_classified_as_count": len(offenders),
        "examples": offenders[:15],
    }
    print(json.dumps(report, indent=1))
    return report


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chunks", type=int, default=3000)
    args = parser.parse_args(argv)
    run(args.chunks)


if __name__ == "__main__":
    main()
