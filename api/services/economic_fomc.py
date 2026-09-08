"""Dated FOMC target ranges from two explicitly linked official statements.

This is a decision history, not a live market rate. The fixed calendar owns
statement selection; its Statement links never become implementation-note,
projection, strategy or minutes reads. Conflicting latest evidence cannot be
replaced by an older decision.
"""
from __future__ import annotations

import calendar
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import re
import threading
import time
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Comment
import requests

from api.economic_release_schemas import EconomicComparison, EconomicReading, EconomicRelease, EconomicReleasesOut
from api.runtime import Availability
from api.services.calendar_cache import cached_calendar_read

CALENDAR_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
ORIGIN = "https://www.federalreserve.gov"
MAX_BYTES = 750_000
MAX_STATEMENT_BYTES = 250_000
EASTERN = ZoneInfo("America/New_York")
_READ_SLOTS = threading.BoundedSemaphore(2)
MONTH = "(?:" + "|".join(calendar.month_name[1:]) + ")"
DAY = rf"{MONTH} \d{{1,2}}, 20\d{{2}}"
RATE = r"(?:\d{1,2}(?:-\d/[24]|\.\d{1,3})?|\d/[24])"
QUALIFIER = re.compile(r"\b(?:correct\w*|withdraw\w*|supersed\w*|reissu\w*|postpon\w*|reschedul\w*|cancel\w*)\b", re.I)


@dataclass(frozen=True)
class FomcDocument:
    url: str
    content: str
    retrieved_at: datetime
    sha256: str
    source_updated_at: str | None = None
    source_bytes: bytes | None = None
    source_content_type: str | None = None


@dataclass(frozen=True)
class StatementLink:
    url: str
    decision_date: date


def _statement_url(value: str) -> tuple[str, date]:
    absolute = urljoin(ORIGIN, value)
    match = re.fullmatch(r"https://www\.federalreserve\.gov/newsevents/pressreleases/monetary(20\d{6})a\.htm", absolute)
    if not match:
        raise ValueError("FOMC reads require a uniquely linked official policy statement URL.")
    return absolute, datetime.strptime(match[1], "%Y%m%d").date()


def read_fomc(url: str) -> FomcDocument:
    if url != CALENDAR_URL and _statement_url(url)[0] != url:
        raise ValueError("FOMC reads require the fixed calendar or an absolute official statement URL.")
    limit = MAX_BYTES if url == CALENDAR_URL else MAX_STATEMENT_BYTES
    if not _READ_SLOTS.acquire(blocking=False):
        raise RuntimeError("FOMC source reads are busy. Retry shortly.")
    started = time.monotonic()
    try:
        with requests.get(url, timeout=(3, 6), allow_redirects=False, stream=True,
                          headers={"User-Agent": "FilingsAnalyst/0.1 official FOMC reader"}) as response:
            if response.status_code != 200 or response.headers.get("Content-Type", "").split(";", 1)[0].lower() != "text/html":
                raise ValueError("The official FOMC source is unavailable or has an unsupported content type.")
            length = response.headers.get("Content-Length")
            if length and (not length.isdigit() or int(length) > limit):
                raise ValueError("The FOMC source exceeds its declared size limit.")
            parts, size = [], 0
            for part in response.iter_content(16_384):
                size += len(part)
                if size > limit or time.monotonic() - started > 8:
                    raise ValueError("The FOMC source exceeded its read bounds.")
                parts.append(part)
            content = b"".join(parts)
            return FomcDocument(url, content.decode("utf-8-sig"), datetime.now(timezone.utc), hashlib.sha256(content).hexdigest(),
                                (response.headers.get("Last-Modified") or "")[:200] or None,
                                content, response.headers.get("Content-Type"))
    finally:
        _READ_SLOTS.release()


def _text(node) -> str:
    return " ".join(node.get_text(" ", strip=True).split())


def _soup(document: FomcDocument, now: datetime):
    limit = MAX_BYTES if document.url == CALENDAR_URL else MAX_STATEMENT_BYTES
    if (len(document.content.encode("utf-8")) > limit or not re.fullmatch(r"[0-9a-f]{64}", document.sha256)
            or now.utcoffset() is None or document.retrieved_at.utcoffset() is None or document.retrieved_at > now):
        raise ValueError("The FOMC snapshot is unbounded or lacks a valid source clock/fingerprint.")
    soup = BeautifulSoup(document.content, "html.parser")
    for node in soup.select("script, style, template, [hidden]"):
        node.decompose()
    articles = soup.select("#article")
    if len(articles) != 1 or len(articles[0].find_all(True)) > 8000:
        raise ValueError("The FOMC source body is ambiguous or exceeds its element bounds.")
    if articles[0].find(["del", "s", "strike", "ins"]) or QUALIFIER.search(_text(articles[0])):
        raise ValueError("The FOMC source contains corrected or withdrawn material requiring review.")
    return soup, articles[0]


def _month(name: str) -> int:
    matches = [number for number in range(1, 13) if name in (calendar.month_name[number], calendar.month_abbr[number])]
    if len(matches) != 1:
        raise ValueError("The FOMC meeting month is unsupported.")
    return matches[0]


def statement_links(document: FomcDocument, *, now: datetime) -> list[StatementLink]:
    if document.url != CALENDAR_URL:
        raise ValueError("FOMC selection requires its official meeting calendar.")
    _, article = _soup(document, now)
    # Inventory policy links independently of the supported row geometry. An
    # unrecognised latest row must not silently promote an older decision.
    policy_links = []
    for anchor in article.find_all("a", href=True):
        href = str(anchor["href"])
        if re.search(r"/newsevents/pressreleases/monetary20\d{6}a\.htm", href, re.I):
            policy_links.append(_statement_url(href)[0])
    if len(policy_links) != len(set(policy_links)):
        raise ValueError("The FOMC calendar repeats a policy statement link.")
    panels = article.select(":scope > .panel")
    if not panels or len(panels) > 15:
        raise ValueError("The FOMC calendar year sections are unavailable.")
    candidates = []
    years, source_dates, urls, strategy_urls = set(), set(), set(), set()
    for panel in panels:
        headings = panel.select(":scope > .panel-heading h4")
        if len(headings) != 1:
            raise ValueError("The FOMC calendar year heading is ambiguous.")
        year = re.fullmatch(r"(20\d{2}) FOMC Meetings", _text(headings[0]))
        if not year or int(year[1]) in years:
            raise ValueError("The FOMC calendar year identity is duplicated or unsupported.")
        year = int(year[1]); years.add(year)
        rows = panel.select(":scope > .fomc-meeting")
        if len(rows) > 16:
            raise ValueError("The FOMC calendar has too many meetings in one year.")
        for row in rows:
            owners = [node for node in row.find_all("div", recursive=False)
                      if any(_text(label) == "Statement:" for label in node.find_all("strong", recursive=False))]
            if not owners:
                # A notation vote explicitly links a strategy statement using
                # the same a.htm suffix. Its printed role/date can exclude it;
                # an unlabeled policy link cannot receive this exception.
                strategy = [anchor for anchor in row.find_all("a")
                            if _text(anchor) == "Statement on Longer-Run Goals and Monetary Policy Strategy"]
                months, days = row.select(":scope > .fomc-meeting__month"), row.select(":scope > .fomc-meeting__date")
                if len(strategy) == len(months) == len(days) == 1 and strategy[0].parent.parent is row:
                    day = re.fullmatch(r"(\d{1,2}) \(notation vote\)", _text(days[0]))
                    if day:
                        url, linked_date = _statement_url(str(strategy[0].get("href", "")))
                        if linked_date != date(year, _month(_text(months[0])), int(day[1])):
                            raise ValueError("The strategy statement differs from its notation-vote date.")
                        strategy_urls.add(url)
                continue  # Future meetings and strategy-only notation votes are not policy statements.
            if len(owners) != 1:
                raise ValueError("A FOMC meeting has ambiguous Statement sections.")
            owner = owners[0]
            links = [link for link in owner.find_all("a") if _text(link) == "HTML"]
            if len(links) != 1:
                raise ValueError("A FOMC meeting lacks one explicit HTML Statement link.")
            url, linked_date = _statement_url(str(links[0].get("href", "")))
            months, days = row.select(":scope > .fomc-meeting__month"), row.select(":scope > .fomc-meeting__date")
            if len(months) != 1 or len(days) != 1:
                raise ValueError("The FOMC statement is not bound to one meeting date.")
            month_parts = _text(months[0]).split("/")
            day = re.fullmatch(r"(\d{1,2})(?:-(\d{1,2}))?\*?(?: \((?:unscheduled|notation vote)\))?", _text(days[0]))
            if not day or len(month_parts) > 2:
                raise ValueError("The FOMC meeting date has unsupported qualifications.")
            start_month, end_month = _month(month_parts[0]), _month(month_parts[-1])
            start = date(year, start_month, int(day[1]))
            end = date(year, end_month, int(day[2] or day[1]))
            if not start <= end or (end - start).days > 3 or linked_date != end:
                raise ValueError("The linked FOMC statement date disagrees with its owning meeting.")
            pdfs = [link for link in owner.find_all("a") if _text(link) == "PDF"]
            if len(pdfs) != 1 or urljoin(ORIGIN, str(pdfs[0].get("href", ""))) != f"{ORIGIN}/monetarypolicy/files/monetary{end:%Y%m%d}a1.pdf":
                raise ValueError("The FOMC statement's paired PDF identity disagrees.")
            if url in urls or end in source_dates:
                raise ValueError("The FOMC calendar contains duplicate statement identities.")
            urls.add(url); source_dates.add(end)
            if end <= now.astimezone(EASTERN).date():
                candidates.append(StatementLink(url, end))
    if set(policy_links) != urls | strategy_urls:
        raise ValueError("A policy statement link has unsupported calendar ownership or row structure.")
    if now.astimezone(EASTERN).year not in years or not candidates:
        raise ValueError("The current FOMC calendar has no verifiable published policy statements.")
    return sorted(candidates, key=lambda link: link.decision_date, reverse=True)[:2]


def _rate(text: str) -> Decimal:
    if not re.fullmatch(RATE, text):
        raise ValueError("The policy target uses an unsupported numeric form.")
    if "/" not in text:
        return Decimal(text)
    integer, fraction = text.split("-", 1) if "-" in text else ("0", text)
    numerator, denominator = fraction.split("/")
    if not 0 < int(numerator) < int(denominator):
        raise ValueError("The policy target fraction is not proper.")
    return Decimal(integer) + Decimal(numerator) / Decimal(denominator)


def parse_statement(document: FomcDocument, link: StatementLink, *, now: datetime, latest: bool) -> EconomicRelease:
    if document.url != link.url or _statement_url(document.url)[1] != link.decision_date:
        raise ValueError("The fetched policy statement differs from its calendar identity.")
    _, article = _soup(document, now)
    headings = article.select(":scope > .heading")
    bodies = [node for node in article.find_all("div", recursive=False)
              if "col-md-8" in (node.get("class") or []) and "heading" not in (node.get("class") or [])]
    if len(headings) != 1 or len(bodies) != 1:
        raise ValueError("The policy statement source structure is ambiguous.")
    heading, body = headings[0], bodies[0]
    if any(not isinstance(node, Comment) and not getattr(node, "name", None) and str(node).strip() for node in article.children):
        raise ValueError("The policy statement has unstructured article qualifications.")
    if any(node is not heading and node is not body and _text(node) for node in article.find_all(recursive=False)):
        raise ValueError("The policy statement has additional visible source columns requiring review.")
    titles, dates, clocks = heading.select("h3"), heading.select(".article__time"), heading.select(".releaseTime")
    if len(titles) != 1 or _text(titles[0]) != "Federal Reserve issues FOMC statement" or len(dates) != 1 or len(clocks) != 1:
        raise ValueError("The policy statement title or publication identity is unsupported.")
    remaining_heading = BeautifulSoup(str(heading), "html.parser")
    for field in remaining_heading.select("h3, .article__time, .releaseTime"):
        field.decompose()
    if _text(remaining_heading):
        raise ValueError("The policy statement heading has additional source qualifications.")
    decision = datetime.strptime(_text(dates[0]), "%B %d, %Y").date()
    # The source nests its Share toolbar inside releaseTime. Remove only that
    # observed toolbar; remaining wrapped text must fully match the clock.
    clock_node = BeautifulSoup(str(clocks[0]), "html.parser")
    for toolbar in clock_node.select(".releaseTime > ul.list-unstyled"):
        toolbar.decompose()
    clock = re.fullmatch(r"For release at (\d{1,2}):(\d{2}) ([ap])\.m\. (EDT|EST)", _text(clock_node))
    if not clock or not 1 <= int(clock[1]) <= 12 or decision != link.decision_date:
        raise ValueError("The policy statement date or full publication clock disagrees.")
    published = datetime(decision.year, decision.month, decision.day, int(clock[1]) % 12 + (12 if clock[3] == "p" else 0), int(clock[2]), tzinfo=EASTERN)
    if clock[4] != published.tzname() or published > now or published > document.retrieved_at:
        raise ValueError("The policy statement publication zone or availability disagrees.")
    children = [node for node in body.find_all(recursive=False) if _text(node)]
    if len(children) > 40 or any(node.name != "p" for node in children) or body.find(["blockquote", "table", "q"]):
        raise ValueError("The policy statement body has unsupported evidence structure.")
    if any(not isinstance(node, Comment) and not getattr(node, "name", None) and str(node).strip() for node in body.children):
        raise ValueError("The policy statement has unstructured body qualifications.")
    paragraphs = [_text(node) for node in children]
    adoption = [text for text in paragraphs if re.search(r"\bCommittee decided\b", text, re.I)]
    if len(adoption) != 1:
        raise ValueError("The policy statement lacks one adopted target decision.")
    pattern = (rf"(?:The|In support of (?:these|its) goals, the) Committee decided to (?P<action>maintain|raise|lower) the target range for the federal funds rate "
        rf"(?:(?:by (?P<change>{RATE}) percentage points? )?to|at) (?P<lower>{RATE}) to (?P<upper>{RATE}) percent"
        rf"(?:, effective (?P<effective>{DAY}))?(?:, in support of the Federal Reserve's dual mandate)?\."
        r"(?: The Committee (?:is continuing|reaffirmed) its policy of maintaining ample reserves in the banking system\.)?")
    adopted = re.fullmatch(pattern, adoption[0])
    if not adopted:
        raise ValueError("The adopted target range contains unsupported action or qualifications.")
    lower, upper = _rate(adopted["lower"]), _rate(adopted["upper"])
    if lower > upper or adopted["action"] == "maintain" and adopted["change"]:
        raise ValueError("The adopted target range or change direction is inconsistent.")
    effective = datetime.strptime(adopted["effective"], "%B %d, %Y").date() if adopted["effective"] else None
    # Dissenting preferences and the standard future-policy sentence are
    # separate prose, never candidates for the committee's adopted endpoints.
    dissent = rf"Voting against the monetary policy action (?:was|were) [A-Za-z .,'’–-]+, who preferred to (?:raise|lower) the target range for the federal funds rate by {RATE} percentage points? at this meeting\."
    future = "In considering the extent and timing of additional adjustments to the target range for the federal funds rate, the Committee will carefully assess incoming data, the evolving outlook, and the balance of risks."
    approval = r"The Federal Open Market Committee approved the following statement for release by a \d{1,2} [–-] \d{1,2} vote:"
    if sum(bool(re.fullmatch(approval, paragraph)) for paragraph in paragraphs) > 1:
        raise ValueError("The policy statement repeats its approval identity.")
    for paragraph in paragraphs:
        if paragraph == adoption[0] or re.fullmatch(dissent, paragraph) or paragraph == future or re.fullmatch(approval, paragraph):
            continue
        if re.search(r"\b(?:target range|federal funds|this range|these rates|decision|statement|release time|effective|conditional|subject to|instead)\b", paragraph, re.I):
            raise ValueError("Another paragraph qualifies or conflicts with the adopted policy range.")
    # Duplicate release clocks or adoption claims outside the main column must
    # not be ignored merely because the first source selector still matches.
    if len(re.findall(r"\bCommittee decided\b", _text(article), re.I)) != 1 or len(re.findall("For release at", _text(article), re.I)) != 1:
        raise ValueError("The policy statement contains another publication or adoption identity.")
    return EconomicRelease(id=f"fomc-{decision}-{document.sha256[:16]}", family="fomc", title="FOMC policy decision",
        published_at=published.astimezone(timezone.utc), reference_period_label=f"Decision · {decision:%B} {decision.day}, {decision.year}",
        reference_period_basis="policy_decision", decision_date=decision, effective_date=effective, estimate_stage="policy_decision",
        is_latest_release=latest, readings=[EconomicReading(id="federal_funds_target_range", label="Federal funds target range",
            value=float(lower), upper_value=float(upper), change_basis="target_range", source_excerpt=adoption[0],
            reason="Adopted range in this dated policy statement. This is not an observed market rate or a claim about the rate currently in force.")],
        source_url=document.url, retrieved_at=document.retrieved_at, source_updated_at=document.source_updated_at,
        vintage_note="Snapshot of a dated official policy statement selected from the FOMC meeting calendar. A verified preceding statement, when available, supplies its own comparison; 'maintain' alone does not establish a prior source.",
        notes=["Statement SHA-256: " + document.sha256,
               "Decision and publication dates remain distinct from an effective date. No effective date is inferred from the next day or a linked implementation note.",
               "The target range excludes interest on reserve balances, repo facilities, voting members' alternative preferences and projections.",
               "Only the latest two explicitly linked published policy statements are read. This is not a complete policy or market-rate history."])


def _response(releases, notes, availability):
    return EconomicReleasesOut(family="fomc", releases=releases, source="Federal Reserve · dated FOMC policy statements", source_url=CALENDAR_URL,
        is_synthetic=False, availability=availability, checked_at=datetime.now(timezone.utc),
        message="Federal funds target ranges are adopted policy decisions, with verified prior statements where available. They are not market rates or forecasts.",
        coverage_note="The official meeting calendar and at most its latest two explicitly linked published Statement pages. Publication, decision and any explicitly printed effective dates remain separate; no implementation notes, projections or complete historical archive are fetched.", notes=notes)


def _compatible_prior(latest: EconomicRelease, prior: EconomicRelease) -> bool:
    """Check both endpoints against the printed action, never a midpoint proxy."""
    current, previous = latest.readings[0], prior.readings[0]
    action = re.search(r"Committee decided to (maintain|raise|lower) the target range for the federal funds rate (?:(?:by (" + RATE + r") percentage points? )?to|at) ", current.source_excerpt)
    if not action:
        return False
    changes = [Decimal(str(current.value)) - Decimal(str(previous.value)),
               Decimal(str(current.upper_value)) - Decimal(str(previous.upper_value))]
    if action[1] == "maintain":
        return all(change == 0 for change in changes)
    direction = 1 if action[1] == "raise" else -1
    return all(change * direction > 0 and (not action[2] or change * direction == _rate(action[2])) for change in changes)


@cached_calendar_read(lambda result: result.availability is Availability.HEALTHY, maxsize=1)
def fomc_releases() -> EconomicReleasesOut:
    from api.services.economic_source_retention import retain_original_sources
    try:
        calendar_document = read_fomc(CALENDAR_URL)
        links = statement_links(calendar_document, now=datetime.now(timezone.utc))
    except Exception:
        return _response([], ["The official FOMC calendar could not establish an unambiguous published statement selection."], Availability.UNAVAILABLE)
    def resolve(link):
        try:
            document = read_fomc(link.url)
            release = EconomicRelease.model_validate(parse_statement(document, link, now=datetime.now(timezone.utc), latest=link == links[0]).model_dump())
            if (release.family != "fomc" or release.source_url != link.url or release.decision_date != link.decision_date
                    or release.is_latest_release != (link == links[0])):
                raise ValueError("The parsed statement did not preserve its selected source identity.")
            # Keep the verified input beside the parsed reading until any
            # prior-statement comparison has acquired its own source binding.
            return release, document
        except Exception:
            return None
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="fomc-statements") as executor:
        resolved = list(executor.map(resolve, links))
    releases = [value[0] if value is not None else None for value in resolved]
    if releases[0] is None:
        return _response([], ["The latest linked policy statement could not be verified. An older decision was not substituted."], Availability.UNAVAILABLE)
    latest = releases[0]
    def retain(release, *, comparison_documents=()):
        document = next(value[1] for value in resolved if value is not None and value[0].source_url == release.source_url)
        return retain_original_sources(release, document, media_type="html", parser_id="economic-fomc-statement-html-v1",
                                       comparison_documents=comparison_documents)
    notes = [f"Calendar checked {calendar_document.retrieved_at.isoformat()}; SHA-256: {calendar_document.sha256}."]
    if len(releases) < 2 or releases[1] is None:
        return _response([retain(latest)], [*notes, "The preceding linked statement could not be verified; the prior target range remains unavailable."], Availability.DEGRADED)
    prior = releases[1]
    if not _compatible_prior(latest, prior):
        return _response([retain(latest)], [*notes,
            "The latest adopted action and the preceding linked statement's endpoints do not establish a consistent comparison. The latest dated range remains readable; the prior comparison is withheld because an intervening decision or source inconsistency cannot be resolved within these bounded reads."], Availability.DEGRADED)
    comparison = EconomicComparison(value=prior.readings[0].value, upper_value=prior.readings[0].upper_value,
        period_label=f"Decision · {prior.decision_date:%B} {prior.decision_date.day}, {prior.decision_date.year}", estimate_stage="policy_decision",
        source_url=prior.source_url, published_at=prior.published_at,
        note="Adopted target range in the preceding explicitly linked policy statement, with its own publication clock and source. " + prior.readings[0].source_excerpt)
    updated = latest.model_dump()
    updated["readings"][0]["prior_period"] = comparison.model_dump()
    latest = EconomicRelease.model_validate(updated)
    return _response([retain(latest, comparison_documents=((prior, resolved[1][1]),)), retain(prior)], notes, Availability.HEALTHY)
