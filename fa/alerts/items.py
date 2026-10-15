"""Form 8-K item lists: parse SEC's item text into item numbers.

The submissions JSON gives items as ``"2.02,9.01"``; the current-filings feed
gives them as ``Item 2.02: Results of Operations ...`` lines in the entry
summary. Both become ``["2.02", "9.01"]``. Parsing is pure and never guesses:
text without an item number yields an empty list.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

# Item numbers as the SEC prints them: a section digit, a dot and two digits.
_ITEM_RE = re.compile(r"(?<![\d.])([1-9])\.(\d{2})(?![\d])")

# Titles from the Form 8-K general instructions, for alert titles.
ITEM_TITLES: dict[str, str] = {
    "1.01": "Entry into a Material Definitive Agreement",
    "1.02": "Termination of a Material Definitive Agreement",
    "1.03": "Bankruptcy or Receivership",
    "1.04": "Mine Safety",
    "1.05": "Material Cybersecurity Incidents",
    "2.01": "Completion of Acquisition or Disposition of Assets",
    "2.02": "Results of Operations and Financial Condition",
    "2.03": "Creation of a Direct Financial Obligation",
    "2.04": "Triggering Events That Accelerate a Financial Obligation",
    "2.05": "Costs Associated with Exit or Disposal Activities",
    "2.06": "Material Impairments",
    "3.01": "Notice of Delisting or Failure to Satisfy a Listing Rule",
    "3.02": "Unregistered Sales of Equity Securities",
    "3.03": "Material Modification to Rights of Security Holders",
    "4.01": "Changes in Registrant's Certifying Accountant",
    "4.02": "Non-Reliance on Previously Issued Financial Statements",
    "5.01": "Changes in Control of Registrant",
    "5.02": "Departure or Appointment of Directors or Officers",
    "5.03": "Amendments to Articles of Incorporation or Bylaws",
    "5.04": "Temporary Suspension of Trading Under Employee Benefit Plans",
    "5.05": "Amendments to the Code of Ethics",
    "5.06": "Change in Shell Company Status",
    "5.07": "Submission of Matters to a Vote of Security Holders",
    "5.08": "Shareholder Director Nominations",
    "6.01": "ABS Informational and Computational Material",
    "6.02": "Change of Servicer or Trustee",
    "6.03": "Change in Credit Enhancement",
    "6.04": "Failure to Make a Required Distribution",
    "6.05": "Securities Act Updating Disclosure",
    "7.01": "Regulation FD Disclosure",
    "8.01": "Other Events",
    "9.01": "Financial Statements and Exhibits",
}

# Items whose filing may carry forward-looking guidance (an earnings release
# under 2.02 or an investor presentation under 7.01). guidance_disclosure
# fires on these; it never claims the guidance itself was compared.
GUIDANCE_ITEMS = frozenset({"2.02", "7.01"})


def parse_items(value: str | Iterable[str] | None) -> list[str]:
    """Item numbers in first-seen order, without duplicates.

    >>> parse_items("2.02,9.01")
    ['2.02', '9.01']
    """
    if value is None:
        return []
    texts = [value] if isinstance(value, str) else [str(part) for part in value if part is not None]
    seen: dict[str, None] = {}
    for text in texts:
        for section, number in _ITEM_RE.findall(text):
            seen.setdefault(f"{section}.{number}", None)
    return list(seen)


def valid_item(value: str) -> bool:
    """Whether ``value`` is a known Form 8-K item number."""
    return value in ITEM_TITLES


def item_label(item: str) -> str:
    title = ITEM_TITLES.get(item)
    return f"Item {item} {title}" if title else f"Item {item}"
