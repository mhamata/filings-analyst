"""Alert rules: validation and pure matching (PHASE-8-SPEC D8.3).

Nothing here reads a database or the network. The evaluator
(``fa/alerts/evaluator.py``) supplies rules, discovered filings and corpus
fact rows and stores what these functions return.

Rule kinds:

* ``filing``: a new filing of the chosen forms (amendments included unless
  ``include_amendments`` is false).
* ``8k_items``: an 8-K or 8-K/A whose items intersect the chosen set.
* ``guidance_disclosure``: an 8-K or 8-K/A with Item 2.02 or 7.01. No cited,
  period-tagged guidance values exist in the corpus (``pr_facts`` holds
  reported results only; the GUID window is full-text search), so the event
  says the filing may contain guidance and that the guidance itself was not
  compared. ``guidance_changed`` is not offered until such values exist.
* ``figure_revised``: corpus ``facts`` hold a later filing's value for the
  same concept, unit and period that differs from the latest earlier filing's
  value. Both filed values and both accessions are given; no percentage is
  derived.
* ``thesis_check_changed``: a saved thesis checklist's re-graded verdict
  differs from its last saved grade (needs the phase 7 grader).
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from fa.alerts.items import GUIDANCE_ITEMS, item_label, parse_items, valid_item

RULE_KINDS = ("filing", "8k_items", "guidance_disclosure", "figure_revised", "thesis_check_changed")
FILING_FORMS = ("8-K", "10-Q", "10-K")
DEFAULT_FILING_FORMS = ("10-Q", "10-K")
TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,9}$")
# figure_revised compares default_revision_concepts() unless a rule names its own.
MAX_CONCEPTS = 40
MAX_REVISIONS_IN_EVENT = 25
GUIDANCE_NOT_COMPARED = "may contain guidance; the guidance itself was not compared"


class RuleError(ValueError):
    """A rule's kind or parameters are not acceptable."""


def default_revision_concepts() -> tuple[str, ...]:
    """Every us-gaap concept a metric (fa.facts.METRICS) or a statement line
    (fa.statements.LINE_ITEMS, fallbacks included) reads: a revision the
    product would show."""
    from fa import facts, statements

    concepts = [concept for names in facts.METRICS.values() for concept in names]
    for item in statements.LINE_ITEMS:
        concepts.extend(item.concepts)
        concepts.extend(item.fallback_concepts)
    return tuple(dict.fromkeys(concepts))


def normalize_params(kind: str, params: Mapping[str, Any] | None) -> dict[str, Any]:
    """Validated parameters in canonical form; raises RuleError."""
    if kind not in RULE_KINDS:
        raise RuleError(f"kind must be one of {', '.join(RULE_KINDS)}")
    params = dict(params or {})
    if kind == "filing":
        forms = params.get("forms", list(DEFAULT_FILING_FORMS))
        if (not isinstance(forms, list) or not forms
                or any(not isinstance(form, str) or form.upper() not in FILING_FORMS for form in forms)):
            raise RuleError(f"forms must be a non-empty list drawn from {', '.join(FILING_FORMS)}")
        amendments = params.get("include_amendments", True)
        if not isinstance(amendments, bool):
            raise RuleError("include_amendments must be true or false")
        _no_extra(params, {"forms", "include_amendments"})
        return {"forms": sorted({form.upper() for form in forms}), "include_amendments": amendments}
    if kind == "8k_items":
        items = params.get("items")
        if not isinstance(items, list) or not items or any(not isinstance(item, str) for item in items):
            raise RuleError("items must be a non-empty list of 8-K item numbers such as \"5.02\"")
        parsed = [item.strip() for item in items]
        if any(not valid_item(item) for item in parsed):
            raise RuleError("items must be Form 8-K item numbers such as \"2.02\" or \"5.02\"")
        _no_extra(params, {"items"})
        return {"items": sorted(set(parsed))}
    if kind == "guidance_disclosure":
        _no_extra(params, set())
        return {}
    if kind == "figure_revised":
        concepts = params.get("concepts")
        _no_extra(params, {"concepts"})
        if concepts is None:
            return {}
        if (not isinstance(concepts, list) or not concepts or len(concepts) > MAX_CONCEPTS
                or any(not isinstance(c, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{1,150}", c)
                       for c in concepts)):
            raise RuleError(f"concepts must be 1 to {MAX_CONCEPTS} us-gaap concept names")
        return {"concepts": sorted(set(concepts))}
    # thesis_check_changed
    lineage = params.get("thesis_lineage_id")
    # Saved-record ids follow the research account's id pattern (fa.user_work.models.RECORD_ID).
    if not isinstance(lineage, str) or not re.fullmatch(r"[A-Za-z0-9:_-]{1,160}", lineage):
        raise RuleError("thesis_lineage_id must be the saved checklist's lineage id")
    _no_extra(params, {"thesis_lineage_id"})
    return {"thesis_lineage_id": lineage}


def _no_extra(params: Mapping[str, Any], allowed: set[str]) -> None:
    extra = sorted(set(params) - allowed)
    if extra:
        raise RuleError(f"unknown parameters: {', '.join(extra)}")


def normalize_ticker(value: str) -> str:
    ticker = (value or "").strip().upper()
    if not TICKER_RE.match(ticker):
        raise RuleError("ticker must be an exchange symbol such as AAPL or BRK.B")
    return ticker


@dataclass(frozen=True)
class Rule:
    rule_id: str
    owner_id: str | None  # None for a space rule (PHASE-9-SPEC D9.7)
    ticker: str
    cik: int
    kind: str
    params: Mapping[str, Any]
    effective_from: datetime
    status: str = "active"
    space_id: str | None = None


@dataclass(frozen=True)
class FilingRow:
    """A row of ``discovered_filings``."""

    accession: str
    cik: int
    form: str
    items: tuple[str, ...]
    accepted_at: datetime | None
    discovered_at: datetime
    ciks: tuple[int, ...] = ()
    primary_url: str | None = None
    company_name: str | None = None
    sources: tuple[str, ...] = ()
    seq: int = 0

    def filers(self) -> tuple[int, ...]:
        return tuple(dict.fromkeys((self.cik, *self.ciks)))


@dataclass(frozen=True)
class EventDraft:
    rule: Rule
    dedupe_key: str
    accession: str | None
    form: str | None
    items: tuple[str, ...]
    accepted_at: datetime | None
    discovered_at: datetime | None
    title: str
    body: str
    explanation: dict[str, Any]
    source_url: str | None


def _base_form(form: str) -> str:
    return form.upper().removesuffix("/A")


def _is_8k(form: str) -> bool:
    return _base_form(form) == "8-K"


def _filing_time(filing: FilingRow) -> datetime:
    return filing.accepted_at or filing.discovered_at


def filing_index_url(cik: int, accession: str) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{accession}-index.htm"


def match_filing(rule: Rule, filing: FilingRow) -> dict[str, Any] | None:
    """What matched, or None. Only the discovery kinds match here."""
    if rule.status != "active" or rule.cik not in filing.filers():
        return None
    if _filing_time(filing) < rule.effective_from:
        return None
    if rule.kind == "filing":
        base = _base_form(filing.form)
        if base not in rule.params.get("forms", DEFAULT_FILING_FORMS):
            return None
        if filing.form.upper().endswith("/A") and not rule.params.get("include_amendments", True):
            return None
        return {"form": filing.form, "forms_watched": list(rule.params.get("forms", DEFAULT_FILING_FORMS))}
    if rule.kind == "8k_items":
        if not _is_8k(filing.form):
            return None
        hits = [item for item in filing.items if item in set(rule.params.get("items", ()))]
        if not hits:
            return None
        return {"items_matched": hits, "items_watched": list(rule.params.get("items", ()))}
    if rule.kind == "guidance_disclosure":
        if not _is_8k(filing.form):
            return None
        hits = [item for item in filing.items if item in GUIDANCE_ITEMS]
        if not hits:
            return None
        return {"items_matched": hits, "not_checked": GUIDANCE_NOT_COMPARED}
    return None


def _iso(value: datetime | date | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return value.isoformat()


def _rule_label(rule: Rule) -> str:
    if rule.kind == "filing":
        return f"New {', '.join(rule.params.get('forms', DEFAULT_FILING_FORMS))} for {rule.ticker}"
    if rule.kind == "8k_items":
        return f"{rule.ticker} 8-K items {', '.join(rule.params.get('items', ()))}"
    if rule.kind == "guidance_disclosure":
        return f"{rule.ticker} 8-K that may carry guidance (Item 2.02 or 7.01)"
    if rule.kind == "figure_revised":
        return f"{rule.ticker} reported figure revised in a later filing"
    return f"{rule.ticker} thesis check verdict changed"


def _accepted_text(accepted_at: datetime | None) -> str:
    if accepted_at is None:
        return "SEC acceptance time not reported"
    return "accepted by the SEC " + accepted_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def filing_event(rule: Rule, filing: FilingRow, matched: Mapping[str, Any], *,
                 checked_at: datetime) -> EventDraft:
    """An event for a discovery-kind match, with its explanation."""
    url = filing.primary_url or filing_index_url(filing.cik, filing.accession)
    if rule.kind == "filing":
        title = f"{rule.ticker} filed a {filing.form}"
        checked = (f"The SEC form type of accession {filing.accession} ({filing.form}) was compared with "
                   f"the forms this rule watches ({', '.join(matched['forms_watched'])}).")
    elif rule.kind == "8k_items":
        labels = "; ".join(item_label(item) for item in matched["items_matched"])
        title = f"{rule.ticker} 8-K: {labels}"
        checked = (f"The 8-K items the SEC lists for accession {filing.accession} "
                   f"({', '.join(filing.items) or 'none listed'}) were compared with the items this rule "
                   f"watches ({', '.join(matched['items_watched'])}). The filing text was not read.")
    else:
        labels = "; ".join(item_label(item) for item in matched["items_matched"])
        title = f"{rule.ticker} 8-K that may contain guidance ({labels})"
        checked = (f"The 8-K items the SEC lists for accession {filing.accession} "
                   f"({', '.join(filing.items) or 'none listed'}) include Item 2.02 or 7.01. "
                   f"This filing {GUIDANCE_NOT_COMPARED}.")
    body = f"{filing.form} {_accepted_text(filing.accepted_at)}. Rule: {_rule_label(rule)}. {checked}"
    explanation = {
        "rule": {"rule_id": rule.rule_id, "kind": rule.kind, "ticker": rule.ticker,
                 "label": _rule_label(rule), "params": dict(rule.params)},
        "filing": {"accession": filing.accession, "form": filing.form, "items": list(filing.items),
                   "accepted_at": _iso(filing.accepted_at), "discovered_at": _iso(filing.discovered_at),
                   "company": filing.company_name, "url": url, "sources": list(filing.sources)},
        "matched": dict(matched),
        "checked": checked,
        "checked_at": _iso(checked_at),
    }
    return EventDraft(rule=rule, dedupe_key=f"filing:{filing.accession}", accession=filing.accession,
                      form=filing.form, items=filing.items, accepted_at=filing.accepted_at,
                      discovered_at=filing.discovered_at, title=title, body=body,
                      explanation=explanation, source_url=url)


# ------------------------------------------------------------- revisions --

@dataclass(frozen=True)
class FactRow:
    """A corpus ``facts`` row: one filing's value for one concept and period."""

    concept: str
    unit: str
    start_date: date | None
    end_date: date
    val: Decimal
    accession: str
    form: str
    filed: date
    taxonomy: str = "us-gaap"
    fact_id: int = 0

    def period_key(self) -> tuple:
        return (self.taxonomy, self.concept, self.unit, self.start_date, self.end_date)


@dataclass(frozen=True)
class Revision:
    concept: str
    unit: str
    start_date: date | None
    end_date: date
    previous: FactRow
    revised: FactRow

    def as_dict(self) -> dict[str, Any]:
        def side(row: FactRow) -> dict[str, Any]:
            return {"value": str(row.val), "accession": row.accession, "form": row.form,
                    "filed": row.filed.isoformat()}
        return {"concept": self.concept, "unit": self.unit,
                "period_start": _iso(self.start_date), "period_end": _iso(self.end_date),
                "previous": side(self.previous), "revised": side(self.revised)}


# Two filings often tag one amount at different precision: Apple's long-term
# debt is 110,087,000,000 in a 10-Q note and 110,100,000,000 ("$110.1 billion")
# in the 10-K. Companyfacts carries no decimals attribute, so a difference is
# treated as rounding only when the coarser value equals the finer value
# rounded to the coarser value's trailing zeros AND they differ by at most
# ROUNDING_TOLERANCE of the larger magnitude. Larger or unexplained
# differences stay revisions.
ROUNDING_TOLERANCE = Decimal("0.005")


def _trailing_zeros(value: Decimal) -> int:
    if value == 0 or value != value.to_integral_value():
        return 0
    digits = str(abs(int(value)))
    return len(digits) - len(digits.rstrip("0"))


def rounding_only(first: Decimal, second: Decimal) -> bool:
    """Whether two filed values differ only by the precision they were tagged at."""
    if first == second:
        return True
    larger = max(abs(first), abs(second))
    if larger == 0 or abs(first - second) > larger * ROUNDING_TOLERANCE or (first < 0) != (second < 0):
        return False
    coarse, fine = (first, second) if _trailing_zeros(first) >= _trailing_zeros(second) else (second, first)
    zeros = _trailing_zeros(coarse)
    if zeros == 0 or zeros <= _trailing_zeros(fine):
        return False
    step = Decimal(10) ** zeros
    return (fine / step).quantize(Decimal(1), rounding="ROUND_HALF_UP") * step == coarse


def find_revisions(new_rows: Iterable[FactRow], prior_rows: Iterable[FactRow]) -> list[Revision]:
    """Revisions in a later filing's rows.

    For each new row, the comparison is with the latest row filed strictly
    earlier (by ``filed``, then accession) for the same taxonomy, concept,
    unit and period. A differing value is a revision; an equal one, or one
    that differs only by tagging precision (rounding_only), is not. A
    period with no earlier row is new, not revised. Several new rows of one
    accession for the same period (duplicate contexts) count once."""
    priors = sorted(prior_rows, key=lambda row: (row.filed, row.accession))
    by_key: dict[tuple, list[FactRow]] = {}
    for row in priors:
        by_key.setdefault(row.period_key(), []).append(row)
    revisions: dict[tuple, Revision] = {}
    for row in sorted(new_rows, key=lambda r: (r.filed, r.accession, r.concept, r.unit,
                                                r.start_date or date.min, r.end_date)):
        key = row.period_key()
        candidates = [p for p in by_key.get(key, ()) if (p.filed, p.accession) < (row.filed, row.accession)
                      and p.accession != row.accession]
        if not candidates:
            continue
        previous = candidates[-1]
        if previous.val == row.val or rounding_only(previous.val, row.val):
            continue
        revisions.setdefault((row.accession, *key), Revision(
            concept=row.concept, unit=row.unit, start_date=row.start_date, end_date=row.end_date,
            previous=previous, revised=row))
    return list(revisions.values())


def revision_event(rule: Rule, accession: str, form: str, filed: date, revisions: Sequence[Revision], *,
                   checked_at: datetime, accepted_at: datetime | None = None,
                   discovered_at: datetime | None = None, concepts_checked: int = 0) -> EventDraft:
    shown = [revision.as_dict() for revision in revisions[:MAX_REVISIONS_IN_EVENT]]
    first = revisions[0]
    url = filing_index_url(rule.cik, accession)
    title = (f"{rule.ticker} {form} revised {len(revisions)} previously filed "
             f"figure{'s' if len(revisions) != 1 else ''}")
    body = (f"{form} {accession} filed {filed.isoformat()} reports {first.concept} "
            f"({first.unit}) for the period ending {first.end_date.isoformat()} as {first.revised.val}; "
            f"{first.previous.form} {first.previous.accession} filed {first.previous.filed.isoformat()} "
            f"reported {first.previous.val}.")
    if len(revisions) > 1:
        body += f" {len(revisions) - 1} more revised figure{'s' if len(revisions) > 2 else ''} in the explanation."
    checked = (f"The XBRL facts SEC companyfacts attributes to accession {accession} were compared with the "
               f"latest earlier-filed value for the same us-gaap concept, unit and period "
               f"({concepts_checked or 'all'} concepts watched). Values are as filed; no percentage was derived.")
    explanation = {
        "rule": {"rule_id": rule.rule_id, "kind": rule.kind, "ticker": rule.ticker,
                 "label": _rule_label(rule), "params": dict(rule.params)},
        "filing": {"accession": accession, "form": form, "filed": filed.isoformat(),
                   "accepted_at": _iso(accepted_at), "url": url},
        "matched": {"revisions": shown, "revision_count": len(revisions),
                    "truncated": len(revisions) > len(shown)},
        "checked": checked,
        "checked_at": _iso(checked_at),
    }
    return EventDraft(rule=rule, dedupe_key=f"revised:{accession}", accession=accession, form=form,
                      items=(), accepted_at=accepted_at, discovered_at=discovered_at, title=title,
                      body=body, explanation=explanation, source_url=url)


__all__ = [
    "RULE_KINDS", "RuleError", "Rule", "FilingRow", "EventDraft", "FactRow", "Revision",
    "normalize_params", "normalize_ticker", "match_filing", "filing_event", "find_revisions",
    "revision_event", "default_revision_concepts", "parse_items", "GUIDANCE_NOT_COMPARED",
]
