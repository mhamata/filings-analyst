"""One classifier for every number that appears in a sentence.

The verifier and the web card both need the same judgment: is this digit
string a figure the passage must support, or is it part of a date, a name
("Robinhood 24 Hour Market", "Rule 606"), an identifier ("EA26002",
"10-K"), a citation marker, or an ordinal? Deciding that by an exception
list ("every integer is a claim unless it looks like X") failed every time
a new surface form appeared. This module decides it by positive definition
instead: each digit run is classified by the symbols and words around it,
and only the kinds in CLAIM_KINDS are quantities that require evidence.

Kinds:
  citation    [1], [F1], [W1], footnote markers like (1)
  date        2025-03-07, 3/7/2025, March 7, 2025, 7 March 2025
  year        a bare year 1900-2100
  period      Q4 2025, FY2025, fiscal 2025, 2H 2025
  identifier  letters fused to digits (EA26002, 10b5-1, 3D, 401(k)),
              hyphen/slash codes (10-K, 24/7), No. 24, #24, accession numbers
  compound    2-year, 30-day (adjectival measures, not filed figures)
  ordinal     1st, 2nd, 3rd, 4th
  per_share   $1.65 per share, 0.62 per diluted share
  money       $45 million, USD 999 million, $2.1B
  percent     43%, 20 percent, 25 basis points
  scaled      1.2 billion, 500 thousand (no currency)
  name        a number inside a proper name or a rule reference:
              Robinhood 24 Hour Market, S&P 500, Model 3, Rule 606, Item 7
  duration    a span of time: 12 months, 24 hours, five-year (as digits: 5 years)
  count       a plain quantity: 24 data centers, employs 1,200, grew to 24
"""
from __future__ import annotations

import re
from dataclasses import dataclass

CLAIM_KINDS = frozenset({"per_share", "money", "percent", "scaled", "count"})

_DIGITS_RE = re.compile(r"\d(?:[\d,]*\d)?(?:\.\d+)?")
_MONTHS = ("january|february|march|april|may|june|july|august|september|october|"
           "november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec")
_MONTH_BEFORE_RE = re.compile(rf"\b(?:{_MONTHS})\.?\s+$", re.IGNORECASE)
_MONTH_AFTER_RE = re.compile(rf"^\s+(?:{_MONTHS})\b", re.IGNORECASE)
_DAY_MONTH_BEFORE_RE = re.compile(
    rf"\b(?:{_MONTHS})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?(?:\s*[-–]\s*\d{{1,2}})?,?\s+$",
    re.IGNORECASE)
_CURRENCY_BEFORE_RE = re.compile(r"(?:\$|us\$|€|£|\busd|\bcad|\beur|\bgbp)\s?\(?-?$", re.IGNORECASE)
_MONEY_AFTER_RE = re.compile(r"^\s*(?:dollars?|usd)\b", re.IGNORECASE)
_SCALE_AFTER_RE = re.compile(
    r"^\)?\s*(?:trillion|billion|million|thousand|tn|bn|mm)\b(?:\s+shares?)?", re.IGNORECASE)
_SCALE_LETTER_AFTER_RE = re.compile(r"^\)?\s?(?:[BMKbmk])\b")
_PERCENT_AFTER_RE = re.compile(r"^\s*(?:%|percent|per\s+cent|percentage\s+points?|basis\s+points?|bps)\b|^\s*%",
                               re.IGNORECASE)
_PER_SHARE_AFTER_RE = re.compile(r"^\)?\s+per\s+(?:basic\s+|diluted\s+)?share\b", re.IGNORECASE)
_ORDINAL_AFTER_RE = re.compile(r"^(?:st|nd|rd|th)\b", re.IGNORECASE)
_QUARTER_BEFORE_RE = re.compile(r"(?:\bq|\bquarter\s+)$", re.IGNORECASE)
_FISCAL_BEFORE_RE = re.compile(r"\b(?:fy|fiscal(?:\s+year)?)\s*$", re.IGNORECASE)
_HALF_AFTER_RE = re.compile(r"^H\b")
_REFERENCE_BEFORE_RE = re.compile(r"(?:\b(?:no|nos|number|numbers)\.?\s+|#\s?)$", re.IGNORECASE)
_RULE_WORDS = frozenset("""
rule rules regulation regulations reg section sections article articles item items form forms
note notes part parts schedule schedules release releases notice notices series class tier
phase type level model chapter title table exhibit exhibits figure appendix version generation
gen code suite floor room route highway building zone district unit units act paragraph clause
step grade group segment stage round area
""".split())
_FUNCTION_WORDS = frozenset("""
the a an in on at of for with about its our their this that these those by to from over under
only approximately about roughly nearly almost around some another additional and or but as
than then when while where which who whose was were is are had has have be been being
between across within after before during through until up down more less fewer many few all
both every each no not including plus minus versus into onto per via than since
""".split())
# Words that mark the number before or after them as a quantity: "delivered
# 467,762 Model 3/Y vehicles" is a count of vehicles, not part of a name.
_QUANTITY_WORDS = frozenset("""
delivered deliver delivers delivering produced produce produces producing sold sell sells
selling shipped ship ships shipping operates operate operated operating employs employ
employed employing owns own owned serves serve served serving added opened closed acquired
hired reduced cut approximately about roughly nearly almost over than least most up to of by
from was were is are had has have totaled totaling totalled totalling total totals reached rose
fell increased decreased grew declined another additional remaining only just some around each
per averaging averaged exceeding exceeded roughly estimated reported recorded disclosed identified
listed counted held holds includes included including comprised comprising represents represented
generated incurred paid received issued repurchased granted launched completed signed entered
eliminated between across within
""".split())
_MEASURE_WORDS = frozenset("""
year years month months week weeks day days hour hours minute minutes second seconds
percent point points share shares unit units
""".split())
_DURATION_AFTER_RE = re.compile(
    r"^-?\s*(?:calendar\s+|fiscal\s+|business\s+|trading\s+|consecutive\s+)?"
    r"(?:years?|months?|weeks?|days?|hours?|minutes?|quarters?|decades?)\b", re.IGNORECASE)


@dataclass(frozen=True)
class NumberSpan:
    lo: int
    hi: int
    text: str
    kind: str
    value: float | None = None

    # The verifier's binders take regex match objects; NumberSpan speaks the
    # same interface so the classifier can replace the old count regex.
    def start(self) -> int:
        return self.lo

    def end(self) -> int:
        return self.hi

    def span(self) -> tuple[int, int]:
        return (self.lo, self.hi)

    def group(self, index: int = 0) -> str:
        return self.text


def _value(text: str) -> float | None:
    digits = re.search(r"-?\d[\d,]*(?:\.\d+)?", text)
    if not digits:
        return None
    try:
        return float(digits.group(0).replace(",", ""))
    except ValueError:
        return None


def _previous_word(left: str) -> str:
    match = re.search(r"([A-Za-z][A-Za-z&'.-]*)\s*$", left)
    return match.group(1) if match else ""


def _next_word(right: str) -> str:
    match = re.match(r"\s*([A-Za-z][A-Za-z&'.-]*)", right)
    return match.group(1) if match else ""


def _has_upper(word: str) -> bool:
    return any(character.isupper() for character in word)


def classify_numbers(text: str) -> list[NumberSpan]:
    """Classify every digit run in text, left to right, without overlaps."""
    spans: list[NumberSpan] = []
    position = 0
    for match in _DIGITS_RE.finditer(text):
        if match.start() < position:
            continue
        span = _classify_at(text, match)
        spans.append(span)
        position = span.hi
    return spans


def _classify_at(text: str, match: re.Match) -> NumberSpan:
    lo, hi = match.start(), match.end()
    digits = match.group(0)
    left, right = text[:lo], text[hi:]
    before = left[-1:]
    after = right[:1]

    # ---- citation markers and footnotes -------------------------------------
    if re.search(r"\[(?:F|W)?$", left, re.IGNORECASE) and after == "]":
        return NumberSpan(lo - len(re.search(r"\[(?:F|W)?$", left, re.IGNORECASE).group(0)),
                          hi + 1, text[lo - len(re.search(r"\[(?:F|W)?$", left, re.IGNORECASE).group(0)):hi + 1],
                          "citation")
    if before == "(" and after == ")" and len(digits) <= 2 and not _CURRENCY_BEFORE_RE.search(left[:-1] or " "):
        return NumberSpan(lo - 1, hi + 1, text[lo - 1:hi + 1], "citation")

    # ---- dates and periods ---------------------------------------------------
    iso = re.match(r"\d{4}-\d{2}-\d{2}", text[lo:])
    if iso and re.fullmatch(r"\d{4}", digits) and 1900 <= int(digits) <= 2100:
        return NumberSpan(lo, lo + iso.end(), iso.group(0), "date")
    iso_month = re.match(r"\d{4}-\d{2}\b(?!-)", text[lo:])
    if iso_month and re.fullmatch(r"\d{4}", digits) and 1900 <= int(digits) <= 2100:
        return NumberSpan(lo, lo + iso_month.end(), iso_month.group(0), "date")
    slash_date = re.match(r"\d{1,2}/\d{1,2}/(?:\d{4}|\d{2})\b", text[lo:])
    if slash_date:
        return NumberSpan(lo, lo + slash_date.end(), slash_date.group(0), "date")
    if _MONTH_BEFORE_RE.search(left) and len(digits) <= 2 and "," not in digits and "." not in digits:
        end = hi
        ordinal = _ORDINAL_AFTER_RE.match(right)
        if ordinal:
            end += ordinal.end()
        return NumberSpan(lo, end, text[lo:end], "date")
    if _MONTH_AFTER_RE.match(right) and len(digits) <= 2 and "." not in digits:
        return NumberSpan(lo, hi, digits, "date")
    if re.fullmatch(r"\d{4}", digits) and 1900 <= int(digits) <= 2100:
        if _previous_word(left).lower().rstrip(".") in _RULE_WORDS:
            return NumberSpan(lo, hi, digits, "name")      # Series 2025 notes
        if _DAY_MONTH_BEFORE_RE.search(left) or _MONTH_BEFORE_RE.search(left):
            return NumberSpan(lo, hi, digits, "date")
        if _FISCAL_BEFORE_RE.search(left) or re.search(r"\bq[1-4]\s+$", left, re.IGNORECASE):
            return NumberSpan(lo, hi, digits, "period")
        if not (before.isalnum() or after.isalnum()):
            return NumberSpan(lo, hi, digits, "year")
    if _QUARTER_BEFORE_RE.search(left) and re.fullmatch(r"[1-4]", digits):
        return NumberSpan(lo, hi, digits, "period")
    if re.fullmatch(r"[12]", digits) and _HALF_AFTER_RE.match(right):
        return NumberSpan(lo, hi + 1, text[lo:hi + 1], "period")
    if _FISCAL_BEFORE_RE.search(left) and re.fullmatch(r"\d{2}", digits):
        return NumberSpan(lo, hi, digits, "period")

    clock = re.match(r"\d{1,2}:\d{2}(?::\d{2})?\b", text[lo:])
    if clock:
        return NumberSpan(lo, lo + clock.end(), clock.group(0), "identifier")
    if re.match(r"x\b", right):                       # 1.5x leverage: a multiple
        return NumberSpan(lo, hi + 1, text[lo:hi + 1], "count", _value(digits))

    # ---- money, percent, per share, scaled ---------------------------------
    if _PER_SHARE_AFTER_RE.match(right):
        end = hi + _PER_SHARE_AFTER_RE.match(right).end()
        start = lo - 1 if before == "$" else lo
        return NumberSpan(start, end, text[start:end], "per_share", _value(digits))
    if _CURRENCY_BEFORE_RE.search(left):
        start = lo - len(_CURRENCY_BEFORE_RE.search(left).group(0))
        end = hi
        scale = _SCALE_AFTER_RE.match(right) or _SCALE_LETTER_AFTER_RE.match(right)
        if scale:
            end += scale.end()
        elif after == ")":
            end += 1
        return NumberSpan(start, end, text[start:end], "money", _value(digits))
    if _MONEY_AFTER_RE.match(right):
        end = hi + _MONEY_AFTER_RE.match(right).end()
        return NumberSpan(lo, end, text[lo:end], "money", _value(digits))
    percent = _PERCENT_AFTER_RE.match(right)
    if percent:
        return NumberSpan(lo, hi + percent.end(), text[lo:hi + percent.end()], "percent", _value(digits))
    scale = _SCALE_AFTER_RE.match(right)
    if scale and not (before.isalpha()):
        return NumberSpan(lo, hi + scale.end(), text[lo:hi + scale.end()], "scaled", _value(digits))

    # ---- durations: "in the next 12 months", "24 hours", "a 5-year term" -----
    if _DURATION_AFTER_RE.match(right) and not _has_upper(_next_word(right.lstrip("- "))):
        end = hi + _DURATION_AFTER_RE.match(right).end()
        return NumberSpan(lo, end, text[lo:end], "duration", _value(digits))

    # ---- identifiers, compounds, ordinals ----------------------------------
    if re.fullmatch(r"\d{3}", digits) and (
            before in ("'", "\u2018", "\u2019", "`") or _next_word(right).lower() in ("patent", "patents")):
        # the '912 patent / the 912 patent: the last three digits of a patent number
        return NumberSpan(lo, hi, digits, "identifier")
    if _ORDINAL_AFTER_RE.match(right):
        return NumberSpan(lo, hi + 2, text[lo:hi + 2], "ordinal", _value(digits))
    if before.isalpha() or (after.isalpha() and not _next_is_separate_word(right)):
        return NumberSpan(lo, hi, digits, "identifier")
    if after == "(" and re.match(r"\([a-z]\)", right, re.IGNORECASE):
        return NumberSpan(lo, hi, digits, "identifier")
    if _REFERENCE_BEFORE_RE.search(left):
        return NumberSpan(lo, hi, digits, "identifier")
    if re.fullmatch(r"\d{10}-\d{2}-\d{6}", text[lo:lo + 20]):
        return NumberSpan(lo, lo + 20, text[lo:lo + 20], "identifier")
    if re.match(r"-[A-Z]", right):
        return NumberSpan(lo, hi, digits, "identifier")  # Form 10-K, 8-K, 20-F
    if _previous_word(left).lower().rstrip(".") in _RULE_WORDS:
        return NumberSpan(lo, hi, digits, "name")       # Model 3/Y, Rule 10b5-1
    if (before and before in "-/") or (after and after in "-/" and re.match(r"[-/][A-Za-z0-9]", right)):
        # 10-K, 24/7, 10b5-1, 800-555-1212: codes; 2-year, 30-day: compounds
        if after == "-" and re.match(r"-[a-z]", right) and _next_word(right[1:]).lower() in _MEASURE_WORDS:
            return NumberSpan(lo, hi, digits, "compound", _value(digits))
        return NumberSpan(lo, hi, digits, "identifier")

    # ---- names -------------------------------------------------------------
    previous_word = _previous_word(left)
    next_word = _next_word(right)
    if previous_word.lower().rstrip(".") in _RULE_WORDS:
        return NumberSpan(lo, hi, digits, "name")
    quantity_before = previous_word.lower() in _QUANTITY_WORDS
    small = len(digits) <= 3 and "," not in digits and "." not in digits
    if previous_word and _has_upper(previous_word) and previous_word.lower() not in _FUNCTION_WORDS \
            and not quantity_before and not _sentence_initial(left, previous_word):
        return NumberSpan(lo, hi, digits, "name")
    # "24 Hour Market": a small number opening a capitalised name. A large or
    # comma-grouped number before a capitalised word is a quantity of that
    # thing ("467,762 Model 3/Y vehicles"), as is any number after a
    # quantity word ("delivered 12 Boeing aircraft").
    if small and not quantity_before and next_word and _has_upper(next_word) \
            and next_word.lower() not in _FUNCTION_WORDS and not re.match(r"\s*[.;:!?]", right):
        return NumberSpan(lo, hi, digits, "name")

    # ---- everything else is a quantity ------------------------------------
    return NumberSpan(lo, hi, digits, "count", _value(digits))


def _next_is_separate_word(right: str) -> bool:
    return bool(re.match(r"\s", right))


def _sentence_initial(left: str, previous_word: str) -> bool:
    """A capitalised word that opens the sentence is a name signal only when
    it is not an ordinary sentence opener: "Gemini 3 integrates" names a
    product, "Approximately 24 employees" and "Between 3 and 5" do not."""
    stripped = left.rstrip()
    head = stripped[:len(stripped) - len(previous_word)].rstrip()
    opens = head == "" or head.endswith((".", "!", "?", ":", "\n", "- ", "\u2022"))
    return opens and previous_word.lower() in (_FUNCTION_WORDS | _QUANTITY_WORDS)


def figures(text: str) -> list[NumberSpan]:
    """Spans that state a quantity and therefore need evidence."""
    return [span for span in classify_numbers(text) if span.kind in CLAIM_KINDS]


def counts(text: str) -> list[NumberSpan]:
    """Plain quantities only (money, percent, scaled, and per-share figures
    have their own binder)."""
    return [span for span in classify_numbers(text) if span.kind == "count"]


def neighbourhood(text: str, span: NumberSpan, words: int = 1) -> list[str]:
    """The number with up to `words` neighbours on each side, casefolded and
    whitespace-normalised, as candidate strings for verbatim lookup."""
    before = re.findall(r"[A-Za-z0-9$%&'.-]+", text[:span.lo])[-words:]
    after = re.findall(r"[A-Za-z0-9$%&'.-]+", text[span.hi:])[:words]
    candidates = []
    if before and after:
        candidates.append(" ".join(before + [span.text] + after))
    if before:
        candidates.append(" ".join(before + [span.text]))
    if after:
        candidates.append(" ".join([span.text] + after))
    return [" ".join(candidate.casefold().split()) for candidate in candidates]
