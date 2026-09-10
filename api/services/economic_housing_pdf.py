"""Read the U.S. total housing-starts series from one Census/HUD NRC PDF.

Table 3a establishes the annualized rate, exact month/year spine, revised
comparators and sampling margins. Permits, completions and unadjusted counts
are separate series. Unsupported layouts withhold rather than guess columns.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timezone
from decimal import Decimal
import re
from zoneinfo import ZoneInfo

from api.economic_release_schemas import EconomicComparison, EconomicReading, EconomicRelease
from api.services.economic_housing_pdf_reader import MAX_PAGES, MAX_TEXT_CHARS, HOUSING_PDF_URL, HousingDocument

MONTH = "(?:" + "|".join(calendar.month_name[1:]) + ")"
NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)"
DECIMAL = r"\d+\.\d"
HEADING = "MONTHLY NEW RESIDENTIAL CONSTRUCTION, "
TABLE_TITLE = "New Privately-Owned Housing Units Started"
COLUMNS = "Total 1 unit 2 to 4 units 5 units or more Total 1 unit Total 1 unit Total 1 unit Total 1 unit"
TABLE_PREFIX = TABLE_TITLE + " (Thousands of Units. Detail may not add to total because of rounding.) Table 3a - Seasonally adjusted annual rate " + COLUMNS
REGIONS = "West Period United States Northeast Midwest South West Period United States Northeast Midwest South"
FOOTNOTES = ("p Preliminary r Revised S Does not meet publication standards because tests for identifiable and stable seasonality do not meet reliability standards "
    "X Not applicable 1 Average relative standard error for the latest 6-month period 2 Computed using unrounded data "
    "3 See the Explanatory Notes in the accompanying text for an explantion of 90 percent confidence intervals")
ZERO_NOTE = "* The 90 percent confidence interval includes zero. In such cases, there is insufficient statistical evidence to conclude that the actual change is different from zero."
EXPLANATORY_NOTES = (
    "In interpreting changes in the statistics in this release, note that month-to-month changes in seasonally adjusted statistics often show movements which may be irregular. "
    "It may take three months to establish an underlying trend for building permit authorizations, six months for total starts, and six months for total completions. "
    "The statistics in Table 1 in this release are based on a non-probability sample and not subject to sampling error. They are, however, still subject to nonsampling error. "
    "The total quantity response rate for these estimates is {response}%. The statistics in Tables 2-5 in this release are estimated from sample surveys and are subject to sampling variability as well as "
    "nonsampling error including bias and variance from response, nonreporting, and undercoverage. Estimated relative standard errors of the most recent data are shown in the tables. "
    "Whenever a statement such as “2.5 percent (±3.2 percent) above” appears in the text, this indicates the range (-0.7 to +5.7 percent) in which the actual percentage change is likely to have occurred. "
    "All ranges given for percentage changes are 90 percent confidence intervals and account only for sampling variability. If a range does not contain zero, the change is statistically significant. "
    "If it does contain zero, the change is not statistically significant; that is, it is uncertain whether there was an increase or decrease. The same policies apply to the confidence intervals for percentage changes shown in the tables. "
    "On average, the preliminary seasonally adjusted estimates of total building permits, housing starts and housing completions are revised {revision} percent or less. "
    "Explanations of confidence intervals and sampling variability can be found on our website. <www.census.gov/construction/nrc/methodology.html> "
    "The Census Bureau has reviewed this data product to ensure appropriate access, use, and disclosure avoidance protection of the confidential source data "
    "(Disclosure Review Board (DRB) approval number: {approval})."
)


def _compact(text: str) -> str:
    return " ".join(text.split())


def _one(pattern: str, text: str, what: str, flags=0):
    matches = list(re.finditer(pattern, text, flags))
    if len(matches) != 1:
        raise ValueError(f"The housing source lacks one unambiguous {what}.")
    return matches[0]


def _month(name: str) -> int:
    return list(calendar.month_name).index(name.title())


def _offset(month: date, offset: int) -> date:
    year, index = divmod(month.year * 12 + month.month - 1 + offset, 12)
    return date(year, index + 1, 1)


def _source_boundaries(pages: tuple[str, ...], published: datetime):
    # An appended paragraph or page can qualify an otherwise intact table.
    # Accept only the observed release/notes/table page identities and endings,
    # rather than ignoring everything after the first successful value match.
    identities = []
    for page in pages:
        text = _compact(page)
        roots = re.findall(r"FOR RELEASE AT|EXPLANATORY NOTES|Table [1-5]a\b", text)
        if len(roots) != 1 or roots[0] in identities:
            raise ValueError("The housing snapshot has unsupported or duplicate page ownership.")
        identities.append(roots[0])
        if roots[0] == "FOR RELEASE AT":
            ending = f"Source: U.S. Census Bureau, HUD, {published:%B} {published.day}, {published.year}"
        elif roots[0] == "EXPLANATORY NOTES":
            ending = ZERO_NOTE
        elif roots[0] == "Table 1a":
            ending = "Period West United States Northeast Midwest South West Period United States Northeast Midwest South"
        else:
            ending = "Period United States Northeast Midwest South West Period United States Northeast Midwest South"
        if not text.endswith(ending):
            raise ValueError("The housing source has unsupported content after its bound page footer.")
    if identities[:2] != ["FOR RELEASE AT", "EXPLANATORY NOTES"] or "Table 3a" not in identities:
        raise ValueError("The housing snapshot's source pages are incomplete or unordered.")


def _explanatory_notes(whole: str):
    # Bind the complete notes section, including text before/after the known
    # sampling sentence. A clean substring does not defeat a new qualification.
    block = _one(r"EXPLANATORY NOTES (.+?) API The Census Bureau", whole, "complete explanatory notes")
    response = _one(rf"response rate for these estimates is ({DECIMAL})%", block[1], "permit response note")
    revision = _one(rf"housing completions are revised ({DECIMAL}) percent or less", block[1], "average revision note")
    approval = _one(r"approval number: (CBDRB-FY\d{2}-\d+)\)", block[1], "disclosure approval identity")
    if block[1] != EXPLANATORY_NOTES.format(response=response[1], revision=revision[1], approval=approval[1]):
        raise ValueError("The housing explanatory notes contain unsupported qualifications.")


def _publication(first: str, whole: str, document: HousingDocument, now: datetime):
    if len(re.findall("FOR RELEASE AT", whole, re.I)) != 1 or len(re.findall(re.escape(HEADING), whole, re.I)) != 1:
        raise ValueError("The housing publication or measured-period identity is duplicated.")
    block = _one(r"FOR RELEASE AT (.+?) " + re.escape(HEADING), first, "whole publication clock")
    clock = re.fullmatch(rf"(\d{{1,2}}):(\d{{2}}) (AM|PM) (EDT|EST), ([A-Z]+), ({MONTH.upper()}) (\d{{1,2}}), (20\d{{2}})", block[1])
    if not clock or not 1 <= int(clock[1]) <= 12:
        raise ValueError("The housing publication clock is unsupported or qualified.")
    hour = int(clock[1]) % 12 + (12 if clock[3] == "PM" else 0)
    published = datetime(int(clock[8]), _month(clock[6]), int(clock[7]), hour, int(clock[2]), tzinfo=ZoneInfo("America/New_York"))
    if (published.strftime("%A").upper() != clock[5] or published.tzname() != clock[4]
            or published > now or published > document.retrieved_at):
        raise ValueError("The housing publication weekday, timezone or availability disagrees.")
    title = _one(re.escape(HEADING) + rf"({MONTH.upper()}) (20\d{{2}}) Release Number: CB(\d{{2}})-(\d+) ", first, "release title")
    measured = date(int(title[2]), _month(title[1]), 1)
    if int(title[3]) != published.year % 100 or _offset(measured, 1) > published.date():
        raise ValueError("The housing reference month or release number disagrees.")
    dateline = (f"{published:%B} {published.day}, {published.year} - The U.S. Census Bureau and the U.S. Department of Housing and Urban Development "
                f"jointly announced the following new residential construction statistics for {measured:%B %Y}: ")
    if not first[title.end():].startswith(dateline):
        raise ValueError("The housing release dateline or intervening qualifications are unsupported.")
    return published, measured


def _tokens(text: str, pattern: str) -> list[str]:
    values = text.split()
    if len(values) != 12 or any(not re.fullmatch(pattern, value) for value in values):
        raise ValueError("The housing table's twelve-column geometry is unsupported.")
    return values


def _row_levels(block: str, measured: date):
    # Years are explicit heading rows in the original table. Never borrow the
    # release year for a prior December or a comparative year.
    rows, year = {}, None
    for line in block.strip().splitlines():
        line = line.strip()
        if re.fullmatch(r"20\d{2}", line):
            year = int(line)
            continue
        row = re.fullmatch(rf"({MONTH})(?: \(([pr])\))? [ .]+({NUMBER}(?:\s+(?:{NUMBER}|S)){{11}})", line)
        if not row or year is None:
            raise ValueError("The housing table's dated level rows are unsupported.")
        period = date(year, _month(row[1]), 1)
        if period in rows:
            raise ValueError("A housing month occurs more than once in the adjusted table.")
        values = _tokens(row[3], rf"{NUMBER}|S")
        if values[0] == "S":
            raise ValueError("The total housing-starts estimate is suppressed.")
        rows[period] = ([None if value == "S" else Decimal(value.replace(",", "")) for value in values], row[2])
    if list(rows) != [_offset(measured, delta) for delta in range(-12, 1)]:
        raise ValueError("The housing table's printed year/month spine is incomplete or out of order.")
    if rows[measured][1] != "p" or rows[_offset(measured, -1)][1] != "r":
        raise ValueError("The housing current and prior estimate stages are unsupported.")
    return rows


def _tables(pages: tuple[str, ...], measured: date, published: datetime):
    if sum(len(re.findall(r"Table\s+3a\b", page, re.I)) for page in pages) != 1 or sum(len(re.findall(re.escape(TABLE_TITLE), page, re.I)) for page in pages) != 1:
        raise ValueError("The housing source has missing or conflicting starts tables.")
    page = next(page for page in pages if re.search(r"Table\s+3a\b", page, re.I))
    adjusted = _one(r"\A\s*(.*?)\n(20\d{2})\n(.*?)\n\. Average RSE \(%\)\s*1\s*([ .]+)([^\n]+)\nPercent Change2\n(.*?)Table 3b - Not seasonally adjusted", page, "complete adjusted table", re.S)
    if _compact(adjusted[1]) != TABLE_PREFIX:
        raise ValueError("The housing table's units, annualization or columns are unsupported.")
    rows = _row_levels(adjusted[2] + "\n" + adjusted[3], measured)
    _tokens(adjusted[5], rf"{NUMBER}|X|S")
    # The physical column ownership is printed after the footer in pypdf's
    # plain extraction. Bind it too, so a regional column cannot become U.S.
    expected_footer = (FOOTNOTES + f" Source: U.S. Census Bureau and U.S. Department of Housing and Urban Development, New Residential Construction, {published:%B} {published.day}, {published.year}. "
        "Additional information on the survey methodology may be found at <www.census.gov/construction/nrc/methodology.html>. " + REGIONS)
    foot = _one(r"(?m)^p\s+Preliminary\b.*\Z", page, "complete starts table footer", re.S)
    if _compact(foot[0]) != expected_footer:
        raise ValueError("The housing table's source, qualifiers or region ownership disagrees.")
    changes = adjusted[6].strip().splitlines()
    if len(changes) != 4:
        raise ValueError("The housing comparison rows have unsupported content.")
    rates, margins = [], []
    short = lambda value: value.strftime("%b") + ". " + str(value.year)
    for index, prior in enumerate((_offset(measured, -1), _offset(measured, -12))):
        rate = re.fullmatch(re.escape(f"{short(measured)} from {short(prior)}") + r" [ .]+(.+)", changes[index * 2].strip())
        margin = re.fullmatch(r"\. 90 percent confidence interval3 [ .]+(.+)", changes[index * 2 + 1].strip())
        if not rate or not margin:
            raise ValueError("The housing comparison period or confidence basis disagrees.")
        values = _tokens(rate[1], rf"-?{DECIMAL}%|S")
        intervals = _tokens(re.sub(r"±\s+", "±", margin[1]), rf"±{DECIMAL}|X")
        if values[0] == "S" or intervals[0] == "X":
            raise ValueError("The total housing change or sampling interval is suppressed.")
        rates.append(Decimal(values[0][:-1]))
        margins.append(Decimal(intervals[0][1:]))
        current_value, prior_value = rows[measured][0][0], rows[prior][0][0]
        if prior_value <= Decimal('.5'):
            raise ValueError("The housing comparator cannot establish a percentage change.")
        # Values are rounded thousands and changes use unrounded inputs. Test
        # compatible rounding intervals rather than recomputing false precision.
        low = ((current_value - Decimal('.5')) / (prior_value + Decimal('.5')) - 1) * 100
        high = ((current_value + Decimal('.5')) / (prior_value - Decimal('.5')) - 1) * 100
        if high < rates[-1] - Decimal('.05') or low > rates[-1] + Decimal('.05'):
            raise ValueError("The housing levels and published changes disagree.")
    return rows, rates, margins, _compact(adjusted[0])


def _uncertainty(value: Decimal, margin: Decimal, star: str | None) -> str:
    includes_zero = abs(value) <= margin
    if includes_zero != bool(star):
        raise ValueError("The housing change's uncertainty marker disagrees with its interval.")
    return f"Printed 90% sampling margin: ±{margin} percentage points; accounts only for sampling variability." + (
        " The interval includes zero; there is insufficient evidence that the change differs from zero." if includes_zero else "")


def _narrative(first: str, whole: str, measured: date, rows, rates, margins):
    # Count all starts references, not just the first paragraph: a later
    # correction or alternate aggregate cannot silently lose to source order.
    if len(re.findall(r"housing starts\b", whole, re.I)) != 5 or len(re.findall(r"\bstarts\b", whole, re.I)) != 7:
        raise ValueError("The housing starts narrative has an unsupported additional or missing claim.")
    body = _one(r"Housing Starts (Privately-owned housing starts .+?) Housing Completions", first, "complete starts paragraph")
    prior = _offset(measured, -1)
    change = rf"(?P<{{name}}>{DECIMAL}) percent \(±(?P<{{name}}_margin>{DECIMAL}) percent\)(?P<{{name}}_star>\*)? (?P<{{name}}_direction>above|below)"
    pattern = (rf"Privately-owned housing starts in {measured:%B} were at a seasonally adjusted annual rate of (?P<level>{NUMBER})\. This is "
        + change.format(name="mom") + rf" the revised {prior:%B} estimate of (?P<prior>{NUMBER})(?: and|, but) is "
        + change.format(name="yoy") + rf" the {measured:%B} {measured.year-1} rate of (?P<year>{NUMBER})\. "
        rf"Single-family housing starts in {measured:%B} were at a rate of (?P<single>{NUMBER}); this is "
        + change.format(name="single_change") + rf" the revised {prior:%B} figure of (?P<prior_single>{NUMBER})\. "
        rf"The {measured:%B} rate for units in buildings with five units or more was (?P<multi>{NUMBER})\.")
    match = re.fullmatch(pattern, body[1])
    if not match:
        raise ValueError("The housing narrative's measures, comparisons or qualifications are unsupported.")
    numeric = lambda name: Decimal(match[name].replace(",", ""))
    current, previous, previous_year = [rows[period][0] for period in (measured, prior, _offset(measured, -12))]
    if [numeric(name) for name in ("level", "prior", "year", "single", "prior_single", "multi")] != [value * 1000 for value in (current[0], previous[0], previous_year[0], current[1], previous[1], current[3])]:
        raise ValueError("The housing narrative and the starts table disagree.")
    uncertainty = []
    for index, name in enumerate(("mom", "yoy")):
        value = numeric(name) * (-1 if match[name + "_direction"] == "below" else 1)
        if value != rates[index] or numeric(name + "_margin") != margins[index]:
            raise ValueError("The housing narrative's rates or sampling margins disagree with Table 3a.")
        uncertainty.append(_uncertainty(value, margins[index], match[name + "_star"]))
    card = _one(rf"NEW RESIDENTIAL CONSTRUCTION {measured:%B %Y}".upper() + rf" Building Permits: {NUMBER} Housing Starts: ({NUMBER}) Housing Completions: {NUMBER} Next Release: (?:TBD|{MONTH} \d{{1,2}}, 20\d{{2}}) Seasonally Adjusted Annual Rate \(SAAR\) Source:", first, "summary card")
    if Decimal(card[1].replace(",", "")) != numeric("level"):
        raise ValueError("The housing summary card differs from Table 3a.")
    return body[1], uncertainty


def parse_housing_pdf(document: HousingDocument, *, now: datetime) -> EconomicRelease:
    if (not 1 <= len(document.pages) <= MAX_PAGES or sum(map(len, document.pages)) > MAX_TEXT_CHARS
            or not re.fullmatch(r"[0-9a-f]{64}", document.sha256) or now.utcoffset() is None
            or document.retrieved_at.utcoffset() is None or document.retrieved_at > now):
        raise ValueError("The housing snapshot lacks bounded text, a fingerprint or a valid retrieval clock.")
    whole, first = _compact(" ".join(document.pages)), _compact(document.pages[0])
    if re.search(r"\b(?:CORRECTION|CORRECTED|ERRATUM|WITHDRAWN|SUPERSEDED|REISSUED|AMENDED|HYPOTHETICAL|PROVISIONAL)\b", whole, re.I):
        raise ValueError("A corrected or qualified housing source needs separate review.")
    published, measured = _publication(first, whole, document, now)
    _source_boundaries(document.pages, published)
    _explanatory_notes(whole)
    summary_sources = re.findall(r"Source: U\.S\. Census Bureau, HUD, (.+?)(?= Building Permits| Data Inquiries|\Z)", first)
    if summary_sources != [f"{published:%B} {published.day}, {published.year}"] * 2:
        raise ValueError("The housing summary and chart source dates disagree with publication.")
    rows, rates, margins, _ = _tables(document.pages, measured, published)
    excerpt, uncertainty = _narrative(first, whole, measured, rows, rates, margins)
    sampling = ("All ranges given for percentage changes are 90 percent confidence intervals and account only for sampling variability.")
    if (whole.count(sampling) != 1 or "Tables 2-5 in this release are estimated from sample surveys and are subject to sampling variability as well as nonsampling error including bias and variance from response, nonreporting, and undercoverage." not in whole
            or ZERO_NOTE not in whole):
        raise ValueError("The housing sampling qualifications are not established.")
    current = int(rows[measured][0][0] * 1000)
    prior_month = _offset(measured, -1)
    prior = EconomicComparison(value=int(rows[prior_month][0][0] * 1000), period_label=prior_month.strftime("%B %Y"),
        estimate_stage="revised", note="Same-release revised estimate, seasonally adjusted annual rate, at printed thousand-unit precision. The earlier unrevised level is not supplied.")
    readings = [EconomicReading(id="housing_starts_saar", label="Housing starts · annualized rate", value=current,
        unit="housing_units", change_basis="annualized_monthly_level", seasonal_adjustment="seasonally_adjusted",
        prior_period=prior, source_excerpt=excerpt,
        reason="U.S. total privately-owned housing units started. Preliminary seasonally adjusted annual rate (SAAR), not an actual monthly unit count. Table 3a prints thousands, converted to units at thousand-unit precision; estimates remain subject to sampling and nonsampling error.")]
    for index, basis in enumerate(("mom", "yoy")):
        baseline = rows[prior_month if index == 0 else _offset(measured, -12)][0][0] * 1000
        label = "month over month" if index == 0 else "year over year"
        readings.append(EconomicReading(id="housing_starts_" + basis, label="Housing starts · " + label,
            value=float(rates[index]), change_basis=basis, seasonal_adjustment="seasonally_adjusted", source_excerpt=excerpt,
            reason=uncertainty[index] + f" Change in the annualized rate, not an annualized percentage change. Printed comparison level: {baseline:,.0f} units SAAR. "
            "Census computes changes using unrounded data. A prior month's comparable percentage change is not printed in this snapshot."))
    return EconomicRelease(id=f"housing-starts-{measured:%Y-%m}-{published:%Y-%m-%d}", family="housing_starts",
        title=f"New Residential Construction, {measured:%B %Y}", published_at=published.astimezone(timezone.utc),
        reference_period_label=measured.strftime("%B %Y"), reference_period_basis="reference_month",
        estimate_stage="monthly_release", vintage="release_snapshot",
        vintage_note="Dated Census/HUD release snapshot retrieved from a mutable PDF URL; this is not proof of an immutable original vintage. Revised prior estimates belong to this same snapshot.",
        is_latest_release=True, readings=readings, source_url=HOUSING_PDF_URL,
        retrieved_at=document.retrieved_at, source_updated_at=document.source_updated_at,
        notes=["Coverage: total U.S. housing starts and its two published changes only; permits, completions, regional and single-family series are separate and not included.",
            "One current PDF snapshot; no release archive or consensus estimate is inferred. The annualized rate is distinct from units actually started in one month.",
            "Publication comes from the printed release clock; an HTTP update timestamp does not identify when estimates were first released or revised.",
            "PDF SHA-256: " + document.sha256])
