"""Verify the Census advance retail total against one dated PDF snapshot.

Only the combined retail-and-food-services row is supported. The two printed
adjusted tables, headline, revision clause and summary card must agree. Unknown
layouts withhold readings instead of selecting similarly named subset rows.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import re
from zoneinfo import ZoneInfo

from api.economic_release_schemas import EconomicComparison, EconomicReading, EconomicRelease
from api.services.economic_retail_pdf_reader import MAX_PAGES, MAX_TEXT_CHARS, RETAIL_PDF_URL, RetailDocument

MONTH = "(?:" + "|".join(calendar.month_name[1:]) + ")"
NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)"
DECIMAL = r"\d+\.\d"
CHANGE = rf"(?:(?:up|down) {DECIMAL}(?: percent)?|virtually unchanged) \(±{DECIMAL} percent\)\*?"
HEADING = "ADVANCE MONTHLY SALES FOR RETAIL AND FOOD SERVICES, "
TOTAL_ROOT = r"(?im)^Retail & food services,\s*\n[ \t]*total\b"


def _compact(text: str) -> str:
    return " ".join(text.split())


def _one(pattern: str, text: str, what: str, flags=0):
    matches = list(re.finditer(pattern, text, flags))
    if len(matches) != 1:
        raise ValueError(f"The Census PDF lacks one unambiguous {what}.")
    return matches[0]


def _offset(month: date, offset: int) -> date:
    year, index = divmod(month.year * 12 + month.month - 1 + offset, 12)
    return date(year, index + 1, 1)


def _month(name: str) -> int:
    return list(calendar.month_name).index(name.title())


def _publication(first: str, whole: str, document: RetailDocument, now: datetime):
    if len(re.findall("FOR RELEASE AT", whole, re.I)) != 1 or len(re.findall(re.escape(HEADING), whole, re.I)) != 1:
        raise ValueError("The Census publication or measured-period identity is duplicated.")
    # Bind the whole clock-to-heading block; wrapped qualifiers cannot leave a
    # clean date substring that would incorrectly establish publication time.
    block = _one(r"FOR RELEASE AT (.+?) " + re.escape(HEADING), first, "publication block")
    clock = re.fullmatch(rf"(\d{{1,2}}):(\d{{2}}) (AM|PM) (EDT|EST), ([A-Z]+), ({MONTH.upper()}) (\d{{1,2}}), (20\d{{2}})", block[1])
    if not clock or not 1 <= int(clock[1]) <= 12:
        raise ValueError("The Census publication clock is unsupported or qualified.")
    hour = int(clock[1]) % 12 + (12 if clock[3] == "PM" else 0)
    published = datetime(int(clock[8]), _month(clock[6]), int(clock[7]), hour, int(clock[2]), tzinfo=ZoneInfo("America/New_York"))
    if (published.strftime("%A").upper() != clock[5] or published.tzname() != clock[4]
            or published > now or published > document.retrieved_at):
        raise ValueError("The Census publication weekday, zone or availability disagrees.")
    title = _one(re.escape(HEADING) + rf"({MONTH.upper()}) (20\d{{2}}) Release Number: CB(\d{{2}})-(\d+) ", first, "release title and number")
    measured = date(int(title[2]), _month(title[1]), 1)
    if int(title[3]) != published.year % 100 or _offset(measured, 1) > published.date():
        raise ValueError("The Census release number or completed reference month disagrees.")
    dateline = f"{published:%B} {published.day}, {published.year} — The U.S. Census Bureau announced the following advance estimates of U.S. retail and food services sales for {measured:%B %Y}:"
    if first.count(dateline) != 1:
        raise ValueError("The Census dateline does not bind the release to its reference month.")
    return published, measured


def _table(pages: tuple[str, ...], number: int, title: str, columns: int):
    pattern = rf"Table {number}\.\s+{re.escape(title)}"
    candidates = [page for page in pages if re.search(pattern, page, re.I)]
    if sum(len(re.findall(pattern, page, re.I)) for page in pages) != 1:
        raise ValueError("The Census source has duplicate supported table identities.")
    if len(candidates) != 1:
        raise ValueError("The Census source has a missing or duplicate supported table.")
    page = candidates[0]
    root = _one(TOTAL_ROOT, page, "combined retail total row")
    row = _one(TOTAL_ROOT + r"[ .…]*([^\n]+)", page, "combined retail total values")
    values = row[1].strip().split()
    if len(values) != columns or any(not re.fullmatch(
            NUMBER if number == 1 and index != 1 else r"-?\d+\.\d", value) for index, value in enumerate(values)):
        raise ValueError("The combined retail total row has unsupported numeric columns.")
    return page, _compact(page[:root.start()]), [Decimal(value.replace(",", "")) for value in values], _compact(row[0])


def _tables(pages: tuple[str, ...], measured: date, published: datetime):
    levels, header, values, excerpt = _table(pages, 1, "Estimated Monthly Sales for Retail and Food Services, by Kind of Business", 12)
    # The current and archived Jan/Feb/Dec PDFs establish these split header
    # layouts. January prints extra year groups before the month columns.
    current, prior, earlier = [value.strftime("%b").rstrip(".") + ("" if value.month == 5 else ".") for value in (measured, _offset(measured, -1), _offset(measured, -2))]
    y = measured.year
    expected_header = ("Table 1. Estimated Monthly Sales for Retail and Food Services, by Kind of Business "
        "(Total sales estimates are shown in millions of dollars and are based on data from the Advance Monthly Retail Trade Survey, Monthly Retail Trade Survey, and administrative records.) "
        f"NAICS1 " + (f"{y} {y-2} {y} {y-2} " if measured.month == 1 else "") + f"code % Chg. {current} 3 {prior} {earlier} {current} {prior} {current} 3 {prior} {earlier} {current} {prior} "
        f"{y} {y-1} (a) (p) (r) (a) (p) (r) (r) (r)")
    # Census omits periods on May; preserve observed punctuation for each month.
    def punctuation(text):
        return re.sub(r"\bMay\.", "May", text)
    if punctuation(header) != punctuation(expected_header):
        raise ValueError("The Census dollar table column periods or units are unsupported.")
    compact = _compact(levels)
    footer_root = f"Kind of Business Not Adjusted {measured.month} Month Total Adjusted2 "
    year_groups = [f"{y-1} {y-1}"] if measured.month == 1 else [f"{y} {y-1} {y} {y-1}", f"{y-1}{y} {y} {y-1}"]
    adjustment = "Estimates are concurrently adjusted for seasonal variation and for holiday and trading day differences, but not for price changes."
    if (not any(compact.endswith(footer_root + years) for years in year_groups) or adjustment not in compact
            or "(a) Advance estimate (p) Preliminary estimate (r) Revised estimate" not in compact
            or any(value <= 0 or value != value.to_integral_value() for i, value in enumerate(values) if i != 1)):
        raise ValueError("The Census adjusted level mapping, precision or estimate stages are unsupported.")
    adjusted_note = _one(r"\(2\) (.+?) \(3\)", compact, "complete adjustment footnote")
    expected_note = (adjustment + " Concurrent seasonal adjustment uses all available unadjusted estimates as input to the X-13ARIMA-SEATS program. "
        "The factors derived from the program are used in calculating all seasonally adjusted estimates shown in this table. "
        "Year-to-date seasonally adjusted sales estimates are not tabulated. Adjustment factors and explanatory material can be found on the Internet at <http://www.census.gov/retail>.")
    if adjusted_note[1] != expected_note:
        raise ValueError("The Census adjustment footnote has unsupported qualifications.")
    changes, header, rates, change_excerpt = _table(pages, 2, "Estimated Change in Monthly Sales for Retail and Food Services, by Kind of Business", 6)
    def short(value):
        return value.strftime("%b").rstrip(".") + ("" if value.month == 5 else ".") + f" {value.year}"
    cur, prev, prev2 = [short(_offset(measured, delta)) for delta in (0, -1, -2)]
    year_cur, year_prev = short(_offset(measured, -12)), short(_offset(measured, -13))
    quarter_start, quarter_end = short(_offset(measured, -5)), short(_offset(measured, -3))
    year_start = short(_offset(measured, -14))
    expected = ("Table 2. Estimated Change in Monthly Sales for Retail and Food Services, by Kind of Business and administrative records.) "
        f"{prev2} {cur} Advance {prev} Preliminary through NAICS from -- from -- {cur} from -- code {quarter_start} {year_start} "
        f"{prev} {year_cur} {prev2} {year_prev} through through (p) (r) (r) (r) {quarter_end} {year_cur}")
    if header != expected:
        raise ValueError("The Census change table does not bind current and prior comparison periods.")
    if ("Estimates shown in this table are derived from adjusted estimates provided in Table 1 of this report." not in _compact(changes)
            or not _compact(changes).endswith("Kind of Business Percent Change1 (Estimates are shown as percents and are based on data from the Advance Monthly Retail Trade Survey, Monthly Retail Trade Survey,")):
        raise ValueError("The Census percentage table does not establish adjusted percentage units.")
    change_note = _one(r"\(1\) (.+?) Source:", _compact(changes), "complete change-table basis footnote")
    if change_note[1] != "Estimates shown in this table are derived from adjusted estimates provided in Table 1 of this report.":
        raise ValueError("The Census change-table basis has unsupported qualifications.")
    source = f"Source: U.S. Census Bureau, Advance Monthly Retail Trade Survey, {published:%B} {published.day}, {published.year}."
    if any(_compact(page).count(source) != 1 for page in (levels, changes)):
        raise ValueError("The Census tables do not share the publication identity.")
    adjusted = values[7:]
    pairs = [(adjusted[0], adjusted[1]), (adjusted[0], adjusted[3]), (adjusted[1], adjusted[2]), (adjusted[1], adjusted[4])]
    # Inputs are rounded millions. Verify that the printed one-decimal rate is
    # possible within each input's half-million rounding interval.
    for (current_value, prior_value), rate in zip(pairs, rates):
        low = ((current_value - Decimal('.5')) / (prior_value + Decimal('.5')) - 1) * 100
        high = ((current_value + Decimal('.5')) / (prior_value - Decimal('.5')) - 1) * 100
        if high < rate - Decimal('.05') or low > rate + Decimal('.05'):
            raise ValueError("The Census levels and published percentage changes disagree.")
    return adjusted, rates, values[1], excerpt + " " + change_excerpt


def _signed(direction: str, number: str) -> Decimal:
    return Decimal(number) * (-1 if direction == "down" else 1)


def _uncertainty(value: Decimal, margin: str, star: str | None) -> str:
    includes_zero = abs(value) <= Decimal(margin)
    if includes_zero != bool(star):
        raise ValueError("The Census uncertainty marker and printed interval disagree.")
    return f"Printed 90% sampling margin: ±{margin} percentage points." + (
        " The interval includes zero; the source finds insufficient evidence that this change differs from zero." if star else "")


def _change(text: str):
    match = re.fullmatch(rf"(?:(up|down) ({DECIMAL})(?: percent)?|(virtually unchanged)) \(±({DECIMAL}) percent\)(\*)?", text)
    if not match:
        raise ValueError("The Census change wording is unsupported.")
    value = Decimal(0) if match[3] else _signed(match[1], match[2])
    return value, _uncertainty(value, match[4], match[5]), bool(match[5])


def _narrative(first: str, whole: str, measured: date, values: list[Decimal], rates: list[Decimal], annual_change: Decimal):
    # Both the dateline and detailed aggregate statement are required; no
    # additional same-series prose can hide on an unrelated later page.
    if len(re.findall(r"retail and food services sales for", whole, re.I)) != 2:
        raise ValueError("The Census aggregate release statement is duplicated or missing.")
    start = f"Advance estimates of U.S. retail and food services sales for {measured:%B %Y}, "
    body = _one(re.escape(start) + r"(.+?) (?:GENERAL INFORMATION|General Information)", first, "complete aggregate narrative")
    prior, earlier = _offset(measured, -1), _offset(measured, -2)
    # Older source snapshots also print unrelated retail-only/industry prose.
    # Bind its whole observed shape; it cannot become an alternate total root.
    paragraph, separator, industry = body[1].partition(" Retail trade sales were ")
    if separator and not re.fullmatch(rf"{CHANGE} from {prior:%B %Y}, and {CHANGE} from last year\. Nonstore retailers were {CHANGE} from last year, while food service and drinking places were {CHANGE} from {measured:%B} {measured.year-1}\.", industry):
        raise ValueError("The Census supplemental industry paragraph is unsupported.")
    annual = (rf"Total sales for the 12 months of {measured.year} were (?P<annual>{CHANGE}) from {measured.year-1}\. " if measured.month == 12 else "")
    beginning = ("adjusted for seasonal variation and holiday and trading-day differences, but not for price changes, were "
        rf"\$(?P<level>{DECIMAL}) billion, (?P<mom>{CHANGE}) from the previous month, (?:but|and) (?P<yoy>{CHANGE}) from {measured:%B} {measured.year-1}\. "
        + annual + rf"Total sales for the {earlier:%B %Y} through {measured:%B %Y} period were (?P<quarter>{CHANGE}) from the same period a year ago\. "
        rf"The {earlier:%B %Y} to {prior:%B %Y} percent change was (?P<revision>.+)\.")
    match = re.fullmatch(beginning, paragraph)
    if not match:
        raise ValueError("The Census aggregate narrative's period, basis or qualifications are unsupported.")
    current_mom, current_yoy, quarter_yoy = [_change(match[name]) for name in ("mom", "yoy", "quarter")]
    rounded = lambda millions: (millions / 1000).quantize(Decimal('.1'), rounding=ROUND_HALF_UP)
    if Decimal(match["level"]) != rounded(values[0]) or [current_mom[0], current_yoy[0], quarter_yoy[0]] != [rates[0], rates[1], rates[5]]:
        raise ValueError("The Census headline differs from the adjusted tables.")
    if measured.month == 12 and _change(match["annual"])[0] != annual_change:
        raise ValueError("The separate full-year total change differs from the unadjusted annual table column.")
    revision = re.fullmatch(rf"unrevised from ({CHANGE})", match["revision"])
    before = None
    if revision:
        prior_value, margin, prior_star = _change(revision[1])
        prior_note = "The prior monthly change was explicitly unrevised. " + margin
    else:
        revision = re.fullmatch(rf"revised from ({CHANGE}) to ({CHANGE})", match["revision"])
        if not revision:
            raise ValueError("The Census prior change revision is unsupported.")
        old_value, old_margin, _ = _change(revision[1])
        prior_value, margin, prior_star = _change(revision[2])
        if old_value == prior_value:
            raise ValueError("The Census revision clause does not establish a changed prior estimate.")
        before = EconomicComparison(value=float(old_value), period_label=prior.strftime("%B %Y"),
            note="Prior month's monthly change before the explicitly printed revision. " + old_margin)
        prior_note = "The prior monthly change was revised in this release. " + margin
    if prior_value != rates[2]:
        raise ValueError("The Census prior revised or unrevised change differs from Table 2.")
    card = _one(rf"ADVANCE MONTHLY SALES {measured:%B %Y} \$({DECIMAL}) billion ([+-]?{DECIMAL})%(\*)? "
        rf"{prior:%B %Y} \(revised\) \$({DECIMAL}) billion ([+-]?{DECIMAL})%(\*)? Next release:", first, "summary card")
    if ([Decimal(card[1]), Decimal(card[2]), Decimal(card[4]), Decimal(card[5])] != [rounded(values[0]), rates[0], rounded(values[1]), rates[2]]
            or bool(card[3]) != current_mom[2] or bool(card[6]) != prior_star):
        raise ValueError("The Census summary card conflicts with the tables or uncertainty markers.")
    if ("The margin of sampling error, as used on page 1, gives a range about the estimate which is a 90 percent confidence interval." not in whole
            or "The 90 percent confidence interval includes zero. There is insufficient statistical evidence to conclude that the actual change is different from zero." not in whole
            or "they contain sampling error and nonsampling error." not in whole):
        raise ValueError("The Census sampling-error qualifications are not established.")
    return start + paragraph, [current_mom[1], current_yoy[1]], prior_note, before


def parse_retail_pdf(document: RetailDocument, *, now: datetime) -> EconomicRelease:
    if (not 1 <= len(document.pages) <= MAX_PAGES or sum(map(len, document.pages)) > MAX_TEXT_CHARS
            or not re.fullmatch(r"[0-9a-f]{64}", document.sha256) or now.utcoffset() is None
            or document.retrieved_at.utcoffset() is None or document.retrieved_at > now):
        raise ValueError("The Census snapshot lacks bounded text, a fingerprint or valid retrieval clock.")
    whole, first = _compact(" ".join(document.pages)), _compact(document.pages[0])
    if re.search(r"\b(?:CORRECTED RELEASE|CORRECTION|ERRATUM|WITHDRAWN|SUPERSEDED|REISSUED)\b", whole, re.I):
        raise ValueError("A corrected or qualified Census release requires separate source review.")
    published, measured = _publication(first, whole, document, now)
    values, rates, annual_change, table_excerpt = _tables(document.pages, measured, published)
    excerpt, uncertainty, prior_note, before = _narrative(first, whole, measured, values, rates, annual_change)
    prior = _offset(measured, -1).strftime("%B %Y")
    basis = "Adjusted for seasonal variation and holiday/trading-day differences, not price changes. Nominal monthly sales; not annualized."
    readings = [EconomicReading(id="retail_food_services_sales", label="Retail and food services · total sales",
        value=int(values[0] * 1_000_000), unit="USD", change_basis="monthly_total", seasonal_adjustment="seasonally_adjusted",
        prior_period=EconomicComparison(value=int(values[1] * 1_000_000), period_label=prior, estimate_stage="preliminary",
            note="Prior monthly level from this same release. Table 1 marks it preliminary; the summary card labels the level revised. No former dollar level is printed."),
        source_excerpt=excerpt + " " + table_excerpt,
        reason=basis + " Table 1 prints millions of dollars; the displayed dollar amount retains that million-dollar precision. The headline rounds to billions. Survey estimates contain sampling and nonsampling error; no month-specific dollar interval is supplied here.")]
    for index, change_basis in enumerate(("mom", "yoy")):
        readings.append(EconomicReading(id=f"retail_food_services_{change_basis}", label="Retail and food services · total sales change",
            value=float(rates[index]), change_basis=change_basis, seasonal_adjustment="seasonally_adjusted",
            prior_period=EconomicComparison(value=float(rates[index + 2]), period_label=prior, estimate_stage="preliminary",
                note=prior_note if index == 0 else "Prior month's sales compared with the same month one year earlier, printed in this release's adjusted Table 2. No former annual-change estimate or month-specific prior annual sampling margin is printed."),
            prior_period_unrevised=before if index == 0 else None,
            source_excerpt=excerpt + " " + table_excerpt,
            reason=basis + " " + uncertainty[index] + (" Compared with the same month one year earlier; not a cumulative annual sales total." if index else "")))
    return EconomicRelease(id=f"census-retail-{published.date()}-{document.sha256[:16]}", family="retail_sales",
        title=f"Advance Monthly Sales for Retail and Food Services — {measured:%B %Y}", published_at=published.astimezone(timezone.utc),
        reference_period_label=measured.strftime("%B %Y"), reference_period_basis="reference_month", estimate_stage="advance",
        is_latest_release=True, readings=readings, source_url=RETAIL_PDF_URL, retrieved_at=document.retrieved_at,
        source_updated_at=document.source_updated_at,
        vintage_note="Snapshot of the latest available official Census advance retail PDF when retrieved. Same-release prior readings include their printed preliminary/revised status; this is not an immutable original vintage or the latest revised time series.",
        notes=["The current PDF URL is mutable. Retrieval time and PDF fingerprint identify this snapshot; HTTP Last-Modified is not publication time.",
            "PDF SHA-256: " + document.sha256,
            "Only combined retail-and-food-services nominal adjusted sales are covered. Other retail subsets, unadjusted totals and year-to-date totals are different series.",
            "The printed reference month is retained without inventing exact survey observation boundaries.",
            "Printed percentage changes are retained and checked against rounded-million table inputs; headline billions are less precise than Table 1.",
            "Printed 90% sampling margins and includes-zero qualifiers remain with the readings. Table 3 median variability and revision statistics describe multiple historical months, not this month's dollar confidence interval or revision.",
            "Verified table layouts include December, January and February year crossings; unknown or conflicting headers withhold readings pending source review. No complete historical archive, consensus forecast or annualized total is supplied."])
