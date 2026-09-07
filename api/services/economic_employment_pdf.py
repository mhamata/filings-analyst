"""Cross-check two Employment Situation headlines against dated summary tables.

These are a retrieved release snapshot, not a revised historical series. The
survey reference month is explicit; a common start/end interval would be false.
Changed or ambiguous source layouts withhold readings until separately reviewed.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from api.economic_release_schemas import EconomicComparison, EconomicReading, EconomicRelease
from api.services import economic_employment as feed
from api.services.economic_employment_pdf_reader import (
    EMPLOYMENT_PDF_URL, MAX_PAGES, MAX_TEXT_CHARS, EmploymentDocument,
)

MONTH = "(?:" + "|".join(calendar.month_name[1:]) + ")"
TABLE_MONTH = "(?:" + "|".join(sorted(
    {re.escape(name) for name in calendar.month_name[1:]} |
    {re.escape(name) + r"\.?" for name in calendar.month_abbr[1:]}, key=len, reverse=True)) + ")"
COUNT = feed.COUNT
SIGNED = rf"[+-]?{COUNT}"
TABLE_NUMBER = r"[+-]?(?:0|[1-9]\d*)(?:\.\d+)?"
RATE = r"(?:0|[1-9]\d*)(?:\.\d+)?"
EASTERN = ZoneInfo("America/New_York")
HOUSEHOLD_TITLE = "Summary table A. Household data, seasonally adjusted"
PAYROLL_TITLE = "Summary table B. Establishment data, seasonally adjusted"
RATE_VERB = r"(?:was unchanged at|changed little at|rose to|increased to|fell to|declined to|decreased to|edged up to|edged down to)"


def _compact(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _one(pattern: str, text: str, description: str, flags: int = 0):
    matches = list(re.finditer(pattern, text, flags))
    if len(matches) != 1:
        raise ValueError(f"The Employment PDF needs one unambiguous {description}.")
    return matches[0]


def _month(value: str) -> int:
    for index in range(1, 13):
        if value.rstrip(".") in (calendar.month_name[index], calendar.month_abbr[index]):
            return index
    raise ValueError("The Employment reference month is unsupported.")


def _offset_month(measured: date, offset: int) -> date:
    year, month = divmod(measured.year * 12 + measured.month - 1 + offset, 12)
    return date(year, month + 1, 1)


def _publication(first: str, now: datetime, retrieved: datetime) -> datetime:
    match = re.match(
        rf"Transmission of material in this news release is embargoed until USDL-(\d{{2}})-\d{{4}} "
        rf"(\d{{1,2}}):(\d{{2}}) (a\.m\.|p\.m\.) \(ET\) "
        rf"(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), ({MONTH}) (\d{{1,2}}), (20\d{{2}}) Technical information:", first)
    if not match:
        raise ValueError("The Employment publication block is unsupported or qualified.")
    short_year, hour, minute, meridiem, weekday, month, day, year = match.groups()
    if int(short_year) != int(year) % 100 or not 1 <= int(hour) <= 12 or not 0 <= int(minute) <= 59:
        raise ValueError("The Employment publication clock or report year disagrees.")
    published = datetime(int(year), _month(month), int(day), int(hour) % 12 + (12 if meridiem == "p.m." else 0),
                         int(minute), tzinfo=EASTERN)
    if (published.strftime("%A") != weekday or published > now or published > retrieved
            or published.replace(fold=1).utcoffset() != published.utcoffset()):
        raise ValueError("The Employment publication date is inconsistent or still in the future.")
    return published


def _table(pages: tuple[str, ...], title: str, stop: str, measured: date, household: bool) -> tuple[str, str, list[bool], int]:
    candidates = [(index, page) for index, page in enumerate(pages) if title in page]
    if len(candidates) != 1 or candidates[0][1].count(title) != 1:
        raise ValueError("The Employment summary table is missing or duplicated.")
    index, page = candidates[0]
    text = _compact(page).split(title, 1)[1].strip()
    if text.count(stop) != 1:
        raise ValueError("The Employment summary table section is ambiguous.")
    header, body = text.split(stop, 1)
    column = rf"({TABLE_MONTH}) (20\d{{2}})(p?)"
    prefix = r"\[Numbers in thousands\] " if household else ""
    suffix = rf" Change from: ({TABLE_MONTH}) (20\d{{2}})- ({TABLE_MONTH}) (20\d{{2}})" if household else ""
    columns = re.fullmatch(prefix + "Category " + " ".join([column] * 4) + suffix + " ", header)
    if not columns:
        raise ValueError("The Employment table units, column dates or qualifiers are unsupported.")
    values = columns.groups()
    dates = [date(int(values[i + 1]), _month(values[i]), 1) for i in range(0, 12, 3)]
    expected = [_offset_month(measured, -12), _offset_month(measured, -2), _offset_month(measured, -1), measured]
    if dates != expected or (household and (
            date(int(values[13]), _month(values[12]), 1) != expected[-2]
            or date(int(values[15]), _month(values[14]), 1) != measured)):
        raise ValueError("The Employment table dates disagree with the printed reference month/year.")
    preliminary = [values[i] == "p" for i in (2, 5, 8, 11)]
    if (household and any(preliminary)) or (any(preliminary) and not re.search(r"\bp Preliminary\b", page)):
        raise ValueError("The Employment table's preliminary flags lack their supported key.")
    # Keep physical row boundaries: a substring such as "Men: Unemployment
    # rate" must never become the aggregate unemployment-rate row.
    raw_body = page.split(stop, 1)[1]
    if re.search(r"\b(?:not seasonally adjusted|seasonally unadjusted|unadjusted data)\b", _compact(raw_body), re.I):
        raise ValueError("The Employment summary has conflicting adjustment qualifications.")
    return raw_body, header.strip(), preliminary, index + 1


def _row(body: str, label: str, columns: int) -> tuple[list[Decimal], str]:
    # Dot leaders belong to the label; decimal points belong to each value.
    match = _one(r"^[ \t]*" + re.escape(label) + r"(?:\.[ \t]*){2,}(" + TABLE_NUMBER +
                 (r"[ \t]+" + TABLE_NUMBER) * (columns - 1) + r")[ \t]*$", body, label + " row", re.M)
    return [Decimal(value) for value in match[1].split()], _compact(match[0])


def _rate_direction(statement: str, current: Decimal, prior: Decimal) -> None:
    if (("unchanged at" in statement and current != prior)
            or (re.search(r"(?:rose|increased|edged up) to", statement) and current <= prior)
            or (re.search(r"(?:fell|declined|decreased|edged down) to", statement) and current >= prior)):
        raise ValueError("The unemployment rate direction disagrees with the dated table.")


def _headlines(first: str, narrative: str, measured: date, jobs: int, rates: list[Decimal]) -> str:
    heading = f"THE EMPLOYMENT SITUATION — {measured:%B %Y}".upper()
    opening = first.split(heading, 1)[1].strip()
    end = ", the U.S. Bureau of Labor Statistics reported today."
    if opening.count(end) != 1:
        raise ValueError("The Employment headline publisher statement is missing or ambiguous.")
    headline = opening.split(end, 1)[0] + "."
    parsed = feed._summary(headline)
    if (parsed["jobs"] != jobs or Decimal(str(parsed["rate"])) != rates[3]
            or parsed["month"] != measured.month or parsed["year"] not in (None, measured.year)):
        raise ValueError("The Employment headline and summary tables disagree.")
    _rate_direction(headline.split("unemployment rate", 1)[1], rates[3], rates[2])
    household = _one(rf"The unemployment rate ({RATE_VERB}) ({RATE}) percent in ({MONTH})(?=,|\.)",
                     narrative, "household headline")
    if Decimal(household[2]) != rates[3] or _month(household[3]) != measured.month:
        raise ValueError("The household narrative and summary table disagree.")
    _rate_direction(household[1], rates[3], rates[2])
    establishment = narrative.split("Establishment Survey Data")
    if len(establishment) != 2:
        raise ValueError("The establishment survey narrative boundary is unsupported.")
    statement = re.match(rf" Total nonfarm payroll employment (?P<verb>increased|rose|decreased|declined|fell|edged up|edged down) by (?P<jobs>{COUNT}) in (?P<month>{MONTH})(?=,|\.)", establishment[1])
    if not statement:
        raise ValueError("The establishment payroll headline is unsupported.")
    signed = int(statement["jobs"].replace(",", "")) * (-1 if statement["verb"] in ("decreased", "declined", "fell", "edged down") else 1)
    if signed != jobs or _month(statement["month"]) != measured.month:
        raise ValueError("The establishment narrative and summary table disagree.")
    if len(re.findall(r"Total nonfarm payroll employment (?:increased|rose|decreased|declined|fell|edged up|edged down)\b", narrative)) != 2:
        raise ValueError("The Employment PDF has additional or ambiguous payroll headlines.")
    return headline + " " + household[0] + ". " + statement[0].strip() + "."


def _revisions(narrative: str, measured: date, payroll: list[int]) -> tuple[int, str]:
    # Both prior months and the combined revision must reconcile to Summary B.
    clause = rf"({MONTH}) was revised (up|down) by ({COUNT}), from ({SIGNED}) to ({SIGNED})"
    match = _one(r"The change in total nonfarm payroll employment for " + clause +
                 r", and the change for " + clause + rf"\. With these revisions, employment in ({MONTH}) and ({MONTH}) combined is ({COUNT}) (higher|lower) than previously reported\.",
                 narrative, "two-month payroll revision statement")
    parts = match.groups()
    deltas, before_values = [], []
    for index, offset in ((0, -2), (5, -1)):
        month, direction, delta, before, after = parts[index:index + 5]
        before, after, delta = (int(value.replace(",", "")) for value in (before, after, delta))
        delta *= 1 if direction == "up" else -1
        if (_month(month) != _offset_month(measured, offset).month or after - before != delta
                or delta == 0 or after != payroll[3 + offset] or max(abs(before), abs(after)) > 1_000_000_000):
            raise ValueError("The Employment payroll revision dates, direction or arithmetic disagree.")
        deltas.append(delta)
        before_values.append(before)
    if ([_month(parts[10]), _month(parts[11])] != [_offset_month(measured, -2).month, _offset_month(measured, -1).month]
            or sum(deltas) != int(parts[12].replace(",", "")) * (1 if parts[13] == "higher" else -1)):
        raise ValueError("The combined payroll revision does not reconcile.")
    return before_values[-1], match[0]


def _aggregate_identity(whole: str) -> None:
    # Additional aggregate statements anywhere in this bounded document cannot
    # be hidden by appending them after the two summary tables.
    roots = ((r"Total nonfarm payroll employment (?:increased|rose|decreased|declined|fell|edged up|edged down)\b", 2),
             (rf"\b(?:the|The) unemployment rate {RATE_VERB}\b", 2),
             (r"Establishment Survey Data", 1),
             (r"The change in total nonfarm payroll employment for", 1))
    if any(len(re.findall(pattern, whole, re.I)) != count for pattern, count in roots):
        raise ValueError("The Employment PDF contains additional or unsupported aggregate statements.")


def parse_employment_pdf(document: EmploymentDocument, *, now: datetime) -> EconomicRelease:
    if (not 1 <= len(document.pages) <= MAX_PAGES or sum(map(len, document.pages)) > MAX_TEXT_CHARS
            or not re.fullmatch(r"[0-9a-f]{64}", document.sha256)
            or now.utcoffset() is None or document.retrieved_at.utcoffset() is None or document.retrieved_at > now):
        raise ValueError("The Employment snapshot lacks bounded text, a fingerprint or valid retrieval clock.")
    whole = _compact(" ".join(document.pages))
    _aggregate_identity(whole)
    if re.search(r"\b(?:CORRECTED|CORRECTION|ERRATUM|WITHDRAWN|SUPERSEDED|REISSUED|REVISED RELEASE)\b", whole, re.I):
        raise ValueError("A corrected or withdrawn Employment release requires separate source review.")
    if len(re.findall("is embargoed until", whole, re.I)) != 1:
        raise ValueError("The Employment PDF contains duplicate or missing publication identities.")
    first = _compact(document.pages[0])
    published = _publication(first, now, document.retrieved_at)
    heading = _one(r"THE EMPLOYMENT SITUATION — ([A-Z]+) (20\d{2})", whole, "reference heading")
    if whole.count("THE EMPLOYMENT SITUATION —") != 1 or heading[0] not in first:
        raise ValueError("The Employment reference heading is duplicated or misplaced.")
    measured = date(int(heading[2]), _month(heading[1].title()), 1)
    if not measured < published.date() or _offset_month(measured, 1) > published.date():
        raise ValueError("The Employment reference month is not completed at publication.")
    household, household_header, _, household_page = _table(document.pages, HOUSEHOLD_TITLE, "Employment status", measured, True)
    rates, rate_row = _row(household, "Unemployment rate", 5)
    totals, _ = _row(household, "Total, 16 years and over", 5)
    if rates != totals or any(not 0 <= rate <= 100 for rate in rates[:4]) or rates[3] - rates[2] != rates[4]:
        raise ValueError("The household unemployment rates or percentage-point change disagree.")
    payroll, payroll_header, flags, payroll_page = _table(document.pages, PAYROLL_TITLE, "EMPLOYMENT BY SELECTED INDUSTRY", measured, False)
    section = re.match(r"\s*\(Over-the-month change, in thousands\)\s*\n(.+?)\n\(3-month average change, in thousands\)", payroll, re.S)
    if not section:
        raise ValueError("The payroll monthly-change unit boundary is unsupported.")
    counts, count_row = _row(section[1], "Total nonfarm", 4)
    scaled = [value * 1000 for value in counts]
    if any(value != value.to_integral_value() or abs(value) > 1_000_000_000 for value in scaled):
        raise ValueError("The monthly payroll row does not represent supported whole job counts.")
    jobs = [int(value) for value in scaled]
    narrative = _compact(" ".join(document.pages[:min(household_page, payroll_page) - 1]))
    headline = _headlines(first, narrative, measured, jobs[3], rates)
    before, revision = _revisions(narrative, measured, jobs)
    prior_label = _offset_month(measured, -1).strftime("%B %Y")
    readings = [EconomicReading(
        id="nonfarm_payroll_change", label="Total nonfarm payroll employment", value=jobs[3], unit="jobs", change_basis="mom",
        seasonal_adjustment="seasonally_adjusted", reason="Preliminary monthly change." if flags[3] else "Monthly change as printed in this release.",
        prior_period=EconomicComparison(value=jobs[2], period_label=prior_label, estimate_stage="revised",
            note="Revised monthly payroll change printed in this release." + (" Still preliminary." if flags[2] else "")),
        prior_period_unrevised=EconomicComparison(value=before, period_label=prior_label, estimate_stage="before_revision",
            note="Earlier monthly payroll change quoted in this release's revision statement; not an earlier estimate for the current month."),
        source_excerpt=headline + f" Summary B, page {payroll_page}, seasonally adjusted; {payroll_header}. Over-the-month change, in thousands: " + count_row + ". " + revision),
        EconomicReading(id="unemployment_rate", label="Unemployment rate", value=float(rates[3]), unit="percent", change_basis="monthly_level",
            seasonal_adjustment="seasonally_adjusted", prior_period=EconomicComparison(value=float(rates[2]), period_label=prior_label,
                note="Prior unemployment rate level printed in this release's seasonally adjusted household summary table."),
            source_excerpt=headline + f" Summary A, page {household_page}, seasonally adjusted; {household_header}. " + rate_row + ". The final column is the change in percentage points; the rate is not scaled by the table's thousands heading.")]
    return EconomicRelease(id=f"bls-employment-{published.date()}-{document.sha256[:16]}", family="employment",
        title=f"Employment Situation — {measured:%B %Y}", published_at=published.astimezone(timezone.utc),
        reference_period_label=measured.strftime("%B %Y"), reference_period_basis="reference_month", estimate_stage="monthly_release",
        is_latest_release=True, readings=readings, source_url=EMPLOYMENT_PDF_URL, retrieved_at=document.retrieved_at,
        source_updated_at=document.source_updated_at,
        vintage_note="Snapshot of the latest available BLS PDF when retrieved, not an immutable original release vintage or a complete revised time series. Current readings and prior-month revisions come from the same document.",
        notes=["The source URL is mutable and can later serve a different release. Retrieval time and the downloaded PDF's hash identify this snapshot.",
            "PDF SHA-256: " + document.sha256,
            "Publication time comes from the dated release embargo, not HTTP Last-Modified or a feed timestamp.",
            "Payrolls count jobs in the establishment survey. The unemployment rate comes from the separate household survey. Their reference periods differ; the printed reference month does not establish a common start/end interval.",
            "Only two headline measures are covered. No consensus forecast, prior estimate for the current month, or complete historical release archive is supplied."])
