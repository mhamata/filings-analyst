"""Verify nominal durable-goods new orders in one Census advance PDF.

Only total and excluding-transportation new orders are supported. The exact
Table 1 row/column identities, footnotes, headline and summary card must agree;
all-manufacturing revisions and similarly named shipment/capital rows cannot
supply these observations. Unknown layouts remain unavailable.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import re
from zoneinfo import ZoneInfo

from api.economic_release_schemas import EconomicComparison, EconomicReading, EconomicRelease
from api.services.economic_durable_pdf_reader import (
    DURABLE_PDF_URL, MAX_PAGES, MAX_TEXT_CHARS, DurableDocument,
)

MONTH = "(?:" + "|".join(calendar.month_name[1:]) + ")"
DECIMAL = r"\d+\.\d"
INTEGER = r"(?:\d{1,3}(?:,\d{3})+|\d+)"
HEADING = "MONTHLY ADVANCE REPORT ON DURABLE GOODS MANUFACTURERS’ SHIPMENTS, INVENTORIES AND ORDERS "
TABLE_TITLE = "Table 1. Durable Goods Manufacturers' Shipments and New Orders 1"
TABLE_UNIT = "[Estimates are shown in millions of dollars and are based on data from the Manufacturers' Shipments, Inventories, and Orders Survey.]"
COUNT = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty(?:-(?:one|two|three|four|five|six|seven|eight|nine))?)"
TREND = rf"(?:also )?(?:up|down) (?:{COUNT} of the last {COUNT} months|{COUNT} consecutive months|following {COUNT} consecutive monthly (?:increases|decreases))"
ADJUSTMENT = ("Estimates of shipments and new orders are for the duration of the period, while estimates of unfilled orders and total inventories are for the end of the period. "
    "Not seasonally adjusted estimates of shipments and new orders include adjusted data for non-calendar reporters. "
    "Seasonally adjusted estimates include concurrent adjustments for holiday and trading-day differences, where appropriate, as well as seasonal variation, "
    "based on the results of the latest annual review of the model parameters. Estimates are not adjusted for price changes.")
ADVANCE_NOTE = ("Based on advance sample. Estimates of manufacturers' shipments, inventories, and orders are subject to survey error and revision. "
    "One major component of survey error is nonsampling error, which includes errors of coverage, response and nonreporting. "
    "Since the survey panel is not a probability sample, estimates of sampling error cannot be calculated. "
    "For further details on survey design, methodology, and data limitations, see http://www.census.gov/manufacturing/m3.")
SEMICONDUCTOR_NOTE = ("Estimates and percent changes of shipments and inventories for the semiconductor industry are included in computers and electronic products, "
    "and all other applicable aggregate totals. Estimates and percent changes for new orders and unfilled orders exclude semiconductor industry data.")
STATISTICAL_NOTE = ("Statistical significance is not measurable for this survey. The Manufacturers' Shipments, Inventories, and Orders estimates are not based on a probability sample, "
    "so the sampling error of these estimates cannot be measured nor can the confidence intervals be computed.")
EXPLANATORY_NOTE = ("Figures in text are adjusted for seasonality, but not for inflation. Figures on new and unfilled orders exclude data for semiconductor manufacturing. "
    "“Virtually unchanged” indicates that the change is less than 0.05 percent for a percent increase or decrease.")
CONTACT_FOOTER = ("Data Inquiries Media Inquiries Economic Indicators Division, Shipments, Inventories, and Orders Branch (M3) Public Information Office "
    "301-763-4832 301-763-3030 eid.m3.qs@census.gov pio@census.gov")


def _compact(text: str) -> str:
    # The official PDFs emit the first letter of these three display headings
    # on a separate line. Join only the observed words, never numeric content.
    result = " ".join(text.split())
    for split, joined in (("N ew Orders", "New Orders"), ("N ext Release", "Next Release"), ("D ata adjusted", "Data adjusted")):
        result = result.replace(split, joined)
    return result


def _one(pattern: str, text: str, description: str, flags=0):
    matches = list(re.finditer(pattern, text, flags))
    if len(matches) != 1:
        raise ValueError(f"The Census Durable Goods source lacks one unambiguous {description}.")
    return matches[0]


def _offset(month: date, offset: int) -> date:
    year, index = divmod(month.year * 12 + month.month - 1 + offset, 12)
    return date(year, index + 1, 1)


def _page_layout(pages: tuple[str, ...], published: datetime, measured: date) -> None:
    # Both reviewed sources have four narrative/methodology pages followed by
    # two tables. Do not accept an anonymous extra correction page merely
    # because the shared reader safely permits longer reports from other series.
    if len(pages) != 6:
        raise ValueError("The Durable Goods PDF has an unsupported page layout.")
    cleaned = [_compact(page).replace(CONTACT_FOOTER, "").strip() for page in pages]
    graph_source = ("Source: U.S. Census Bureau, Manufacturers’ Shipments, Inventories, and Orders, "
        f"{published:%B} {published.day}, {published.year}.")
    table_source = ("Source: U.S. Census Bureau, Manufacturers’ Shipments, Inventories, and Orders (M3) Survey, "
        f"{measured:%B} Advance Report, {published:%B} {published.day}, {published.year}. "
        "Information on data sources and methodology can be found on our website at "
        "<www.census.gov/manufacturing/m3/how_the_data_are_collected/index.html>.")
    explanation_start = EXPLANATORY_NOTE.split(" “Virtually unchanged”", 1)[0]
    if (not cleaned[0].startswith("FOR RELEASE AT ") or not cleaned[0].endswith(graph_source)
            or not cleaned[1].startswith("Unfilled Orders Unfilled orders for manufactured durable goods ")
            or not cleaned[1].endswith(("<www.census.gov/m3>.", "EXPLANATORY NOTES " + explanation_start))
            or not cleaned[2].startswith(("EXPLANATORY NOTES ", "“Virtually unchanged” indicates "))
            or not cleaned[2].endswith(("Nonsampling errors are attributable to many", "will be released in the next month’s advance report. Any"))
            or not cleaned[3].startswith(("sources. The use of company or divisional reports ", "revisions made later than two months "))
            or not cleaned[3].endswith("###")
            or not cleaned[4].startswith(TABLE_TITLE + " ")
            or not cleaned[5].startswith("Table 2. Durable Goods Manufacturers' Unfilled Orders and Total Inventories 1 ")
            or any(not page.endswith(table_source) for page in cleaned[4:])):
        raise ValueError("The Census source page boundaries contain unsupported or qualified material.")


def _publication(first: str, whole: str, document: DurableDocument, now: datetime):
    if len(re.findall("FOR RELEASE AT", whole, re.I)) != 1 or len(re.findall(re.escape(HEADING), whole, re.I)) != 1:
        raise ValueError("The Census publication or reference-month heading is duplicated.")
    block = _one(r"FOR RELEASE AT (.+?) " + re.escape(HEADING), first, "complete publication block")
    clock = re.fullmatch(rf"(\d{{1,2}}):(\d{{2}}) (AM|PM) (EDT|EST), ([A-Z]+), ({MONTH.upper()}) (\d{{1,2}}), (20\d{{2}})", block[1])
    if not clock or not 1 <= int(clock[1]) <= 12:
        raise ValueError("The Census publication clock is unsupported or qualified.")
    hour = int(clock[1]) % 12 + (12 if clock[3] == "PM" else 0)
    published = datetime(int(clock[8]), list(calendar.month_name).index(clock[6].title()), int(clock[7]), hour, int(clock[2]), tzinfo=ZoneInfo("America/New_York"))
    if (published.strftime("%A").upper() != clock[5] or published.tzname() != clock[4]
            or published > now or published > document.retrieved_at):
        raise ValueError("The Census publication weekday, zone or availability disagrees.")
    title = _one(re.escape(HEADING) + rf"({MONTH.upper()}) (20\d{{2}}) Release Number: CB ?(\d{{2}})-\d+ M3-1 \((\d{{2}})\)-(\d{{2}}) ", first, "title and release identifier")
    measured = date(int(title[2]), list(calendar.month_name).index(title[1].title()), 1)
    if (int(title[3]) != published.year % 100 or int(title[4]) != measured.year % 100
            or int(title[5]) != measured.month or _offset(measured, 1) > published.date()):
        raise ValueError("The Census release identifier or completed reference month disagrees.")
    publication_date = f"{published:%B} {published.day}, {published.year}".upper()
    dateline = (f"{publication_date} — The U.S. Census Bureau "
        rf"(?:announced|announces) the {measured:%B} advance report on durable goods manufacturers’ shipments, inventories and orders:")
    _one(dateline, first, "dated Census announcement")
    if first[title.end():].split(" New Orders ", 1)[0] not in (
            f"{publication_date} — The U.S. Census Bureau {verb} the {measured:%B} advance report on durable goods manufacturers’ shipments, inventories and orders:"
            for verb in ("announced", "announces")):
        raise ValueError("The Census dateline or new-orders heading has unsupported qualifications.")
    return published, measured


def _numeric_row(line: str, name: str) -> list[Decimal]:
    row = re.fullmatch(re.escape(name) + r"[.… .]+(.+)", line.strip())
    raw = row[1].split() if row else []
    if len(raw) != 12 or any(not re.fullmatch(r"-?\d+\.\d" if index in (3, 4, 5, 11) else INTEGER, value)
                             for index, value in enumerate(raw)):
        raise ValueError("The Census row does not contain exactly twelve supported numeric columns.")
    values = [Decimal(value.replace(",", "")) for value in raw]
    if any(value <= 0 for index, value in enumerate(values) if index not in (3, 4, 5, 11)):
        raise ValueError("The Census order levels require positive printed dollar estimates.")
    return values


def _category(page: str, category: str, following: str):
    block = _one(r"^[ \t]*" + re.escape(category) + r":[ \t]*\n(.+?)^[ \t]*" + re.escape(following) + r":[ \t]*$",
        page, f"{category} row ownership", re.M | re.S)
    lines = [line.strip() for line in block[1].splitlines() if line.strip()]
    if len(lines) != 2:
        raise ValueError("The Census category has duplicate or qualified row geometry.")
    _numeric_row(lines[0], "Shipments")
    return _numeric_row(lines[1], "New Orders4"), f"{category}: {lines[1]}"


def _check_rate(current: Decimal, prior: Decimal, rate: Decimal) -> None:
    # Table inputs are rounded millions; preserve the printed one-decimal
    # percent and validate overlap of rounding intervals, not false precision.
    low = ((current - Decimal('.5')) / (prior + Decimal('.5')) - 1) * 100
    high = ((current + Decimal('.5')) / (prior - Decimal('.5')) - 1) * 100
    if high < rate - Decimal('.05') or low > rate + Decimal('.05'):
        raise ValueError("The Census dollar levels and printed monthly change disagree.")


def _table(pages: tuple[str, ...], measured: date, published: datetime):
    pattern = r"Table 1\.\s+Durable Goods Manufacturers' Shipments and New Orders\b"
    if sum(len(re.findall(pattern, page, re.I)) for page in pages) != 1:
        raise ValueError("The Census source has a missing or duplicate Table 1.")
    page = next(page for page in pages if re.search(pattern, page, re.I))
    start = _one(r"^DURABLE GOODS[ \t]*$", page, "durable-goods category", re.M)
    current, prior, earlier, oldest = [_offset(measured, offset) for offset in (0, -1, -2, -3)]
    cur, prev, prev2, prev3 = [value.strftime("%b") for value in (current, prior, earlier, oldest)]
    expected = (f"{TABLE_TITLE} {TABLE_UNIT} Seasonally Adjusted Not Seasonally Adjusted Monthly Percent Change Monthly Year to Date Item Percent "
        f"{cur} {prev} {prev2} {prev} - {prev2} - {prev3} - {cur} {prev} {cur} Change "
        f"{current.year} 2 {prior.year} r {earlier.year} {cur} 2 {prev} r {prev2} {current.year} 2 {prior.year} r {current.year-1} {current.year} {current.year-1} {current.year}/{current.year-1}")
    if _compact(page[:start.start()]) != expected:
        raise ValueError("The Census column periods, adjustment basis or million-dollar units disagree.")
    total, total_excerpt = _category(page, "Total", "Excluding transportation")
    excluding, excluding_excerpt = _category(page, "Excluding transportation", "Excluding defense")
    compact = _compact(page)
    if (compact.count("r Revised data due to late receipts and concurrent seasonal adjustment.") != 1
            or _one(r" 1 (Estimates of shipments.+?) 2 Based on advance sample\.", compact, "complete period/adjustment footnote")[1] != ADJUSTMENT
            or _one(r" 2 (Based on advance sample\..+?) 3 The Capital Goods Industries", compact, "complete advance-sample footnote")[1] != ADVANCE_NOTE
            or _one(r" 4 (Estimates and percent changes.+?) The Census Bureau has reviewed", compact, "complete semiconductor footnote")[1] != SEMICONDUCTOR_NOTE):
        raise ValueError("The Census row qualifications or revision basis are unsupported.")
    footer = (f"Source: U.S. Census Bureau, Manufacturers’ Shipments, Inventories, and Orders (M3) Survey, {measured:%B} Advance Report, "
        f"{published:%B} {published.day}, {published.year}. Information on data sources and methodology can be found on our website at "
        "<www.census.gov/manufacturing/m3/how_the_data_are_collected/index.html>.")
    if not compact.endswith(footer) or compact.count("Source:") != 1:
        raise ValueError("The Census table does not retain its one source publication identity.")
    for values in (total, excluding):
        _check_rate(values[0], values[1], values[3])
        _check_rate(values[1], values[2], values[4])
    if any(total[index] < excluding[index] for index in (0, 1, 2)):
        raise ValueError("The excluding-transportation subset exceeds the same-period durable total.")
    return total, excluding, [f"{expected} DURABLE GOODS {value} r Revised data due to late receipts and concurrent seasonal adjustment. {footer}"
                             for value in (total_excerpt, excluding_excerpt)]


def _billions(millions: Decimal) -> Decimal:
    return (millions / 1000).quantize(Decimal('.1'), rounding=ROUND_HALF_UP)


def _signed(direction: str, value: str) -> Decimal:
    return Decimal(value) * (-1 if direction in ("decreased", "decrease") else 1)


def _narrative(first: str, whole: str, measured: date, total: list[Decimal], excluding: list[Decimal]):
    paragraph = _one(r"New orders for manufactured durable goods in (.+?) Shipments Shipments of manufactured durable goods", first, "complete new-orders narrative")
    pattern = (rf"{measured:%B}, {TREND}, (?P<direction>increased|decreased) \$(?P<delta>{DECIMAL}) billion "
        rf"or (?:(?P<rate>{DECIMAL}) percent|(?P<zero>virtually unchanged)) to \$(?P<level>{DECIMAL}) billion, the U.S. Census Bureau announced today\. "
        rf"This followed a (?P<prior_rate>{DECIMAL}) percent {_offset(measured,-1):%B} (?P<prior_direction>increase|decrease)\. "
        rf"Excluding transportation, new orders (?P<ex_direction>increased|decreased) (?:(?P<ex_rate>{DECIMAL}) percent|(?P<ex_zero>virtually unchanged))\. "
        rf"Excluding defense, new orders (?:increased|decreased) (?:{DECIMAL} percent|virtually unchanged)\. "
        rf"Transportation equipment, {TREND}, (?:led|drove) the (?P<transport_direction>increase|decrease), "
        rf"\$(?P<transport_delta>{DECIMAL}) billion or (?P<transport_rate>{DECIMAL}) percent to \$(?P<transport_level>{DECIMAL}) billion\.")
    match = re.fullmatch(pattern, paragraph[1])
    if not match:
        raise ValueError("The Census new-orders narrative is ambiguous, qualified or unsupported.")
    rate = _signed(match['direction'], match['rate'] or '0')
    ex_rate = _signed(match['ex_direction'], match['ex_rate'] or '0')
    if ([rate, ex_rate, _signed(match['prior_direction'], match['prior_rate'])] != [total[3], excluding[3], total[4]]
            or Decimal(match['level']) != _billions(total[0])
            or _signed(match['direction'], match['delta']) != _billions(total[0] - total[1])
            or (match['direction'] == 'decreased') != (total[0] < total[1])
            or (match['ex_direction'] == 'decreased') != (excluding[0] < excluding[1])):
        raise ValueError("The Census headline level, direction or monthly change differs from Table 1.")
    transport = [total[index] - excluding[index] for index in (0, 1)]
    transport_rate = _signed(match['transport_direction'], match['transport_rate'])
    if (Decimal(match['transport_level']) != _billions(transport[0])
            or _signed(match['transport_direction'], match['transport_delta']) != _billions(transport[0] - transport[1])):
        raise ValueError("The Census transportation cross-check differs from the two supported categories.")
    _check_rate(transport[0], transport[1], transport_rate)
    card = _one(rf"DURABLE GOODS – NEW ORDERS {measured.strftime('%B %Y').upper()}"
        + rf" \$({DECIMAL}) billion ([+-]?{DECIMAL})%° {_offset(measured,-1).strftime('%B %Y').upper()}"
        + rf" \(revised\) \$({DECIMAL}) billion ([+-]?{DECIMAL})%° Next [Rr]elease:", first, "current/prior summary card")
    if [Decimal(card[index]) for index in (1, 2, 3, 4)] != [_billions(total[0]), total[3], _billions(total[1]), total[4]]:
        raise ValueError("The Census summary card differs from the table or revised-prior period.")
    qualification = _one(r"Data adjusted (.+?) Source:", first, "complete headline basis and uncertainty")
    if not re.fullmatch(re.escape("for seasonal variation but not for price changes. ") + r"°\s*" + re.escape(STATISTICAL_NOTE), qualification[1]):
        raise ValueError("The Census nominal adjustment or statistical qualification is unsupported.")
    # No later statement may qualify or replace the adopted aggregate. Remove
    # only the parsed narrative and the two explicitly titled display graphics.
    remainder = whole.replace(paragraph[0], "", 1)
    remainder = remainder.replace("DURABLE GOODS – NEW ORDERS", "", 1)
    remainder = re.sub(r"DURABLE GOODS NEW ORDERS 20\d{2}-20\d{2}", "", remainder, count=1)
    # This one explicitly scoped all-manufacturing revision sentence is
    # legitimate context, never a source for the durable-goods priors. Remove
    # only its complete observed form before looking for anonymous corrections.
    amount = r"\$(?:\d{1,3},)?\d+\.\d billion"
    revised_value = amount + r" \(revised from " + amount + r"\)"
    all_manufacturing = _one(rf"Revised seasonally adjusted {_offset(measured,-1):%B} figures for all manufacturing industries were: "
        rf"new orders, {revised_value}; shipments, {revised_value}; unfilled orders, {revised_value} and total inventories, {revised_value}\.",
        whole, "separately scoped all-manufacturing revision paragraph")
    remainder = remainder.replace(all_manufacturing[0], "", 1)
    if re.search(r"\b(?:new orders for (?:manufactured )?durable goods|durable(?:[ -]goods)? (?:total |new )?orders|"
                 r"total durable(?:[ -]goods)? (?:new )?orders|new orders excluding transportation|"
                 r"excluding transportation,? new orders|new orders (?:figure|reading|rate|total|estimate)s?)\b", remainder, re.I):
        raise ValueError("Additional durable new-orders claims require separate source review.")
    if re.search(rf"\b(?:all dollar values|(?:the |these )?(?:preceding|above|reported|current) (?:figures|values|totals|estimates|dollar amounts|units)|"
                 rf"(?:the )?{MONTH} (?:totals|figures|values|estimates))\b", remainder, re.I):
        raise ValueError("Additional qualifications of the reported figures require separate source review.")
    return "New orders for manufactured durable goods in " + paragraph[1], bool(match['zero']), bool(match['ex_zero'])


def parse_durable_pdf(document: DurableDocument, *, now: datetime) -> EconomicRelease:
    if (not 1 <= len(document.pages) <= MAX_PAGES or any(not isinstance(page, str) for page in document.pages)
            or sum(map(len, document.pages)) > MAX_TEXT_CHARS or not re.fullmatch(r"[0-9a-f]{64}", document.sha256)
            or now.utcoffset() is None or document.retrieved_at.utcoffset() is None or document.retrieved_at > now):
        raise ValueError("The Census Durable Goods snapshot has invalid bounds, fingerprint or retrieval clock.")
    whole, first = _compact(" ".join(document.pages)), _compact(document.pages[0])
    if re.search(r"\b(?:CORRECTED RELEASE|CORRECTION|ERRATUM|WITHDRAWN|SUPERSEDED|REISSUED|PROVISIONAL RELEASE|HYPOTHETICAL)\b", whole, re.I):
        raise ValueError("A corrected or qualified Census release requires separate source review.")
    explanation = _one(r"EXPLANATORY NOTES (.+?) The Census Bureau has reviewed", whole, "complete explanatory basis")
    # January's explanatory paragraph crosses a page boundary. Remove only
    # the exact repeated publisher contact footer, retaining all qualifications.
    if _compact(explanation[1].replace(CONTACT_FOOTER, "")) != EXPLANATORY_NOTE:
        raise ValueError("The Census explanatory seasonal, semiconductor or rounding basis is unsupported.")
    published, measured = _publication(first, whole, document, now)
    _page_layout(document.pages, published, measured)
    total, excluding, table_excerpts = _table(document.pages, measured, published)
    narrative, total_zero, excluding_zero = _narrative(first, whole, measured, total, excluding)
    prior = _offset(measured, -1).strftime("%B %Y")
    basis = ("Seasonally adjusted, including holiday/trading-day adjustments where appropriate, not adjusted for price changes. "
        "Nominal monthly new orders, net of cancellations; not annualized. New orders exclude semiconductor industry data.")
    readings = []
    for key, label, values, table_excerpt, zero in (
            ("durable_new_orders", "Durable goods · total new orders", total, table_excerpts[0], total_zero),
            ("durable_ex_transport_new_orders", "Durable goods excluding transportation · new orders", excluding, table_excerpts[1], excluding_zero)):
        excerpt = narrative + " " + table_excerpt
        readings.append(EconomicReading(id=key + "_total", label=label, value=int(values[0] * 1_000_000),
            unit="USD", change_basis="monthly_total", seasonal_adjustment="seasonally_adjusted",
            prior_period=EconomicComparison(value=int(values[1] * 1_000_000), period_label=prior, estimate_stage="revised",
                note="Revised prior monthly total from this release's Table 1; not the formerly published estimate."),
            source_excerpt=excerpt, reason=basis + " Table 1 retains million-dollar precision; headline billions are rounded. " + STATISTICAL_NOTE))
        readings.append(EconomicReading(id=key + "_mom", label=label + " change", value=float(values[3]),
            change_basis="mom", seasonal_adjustment="seasonally_adjusted",
            prior_period=EconomicComparison(value=float(values[4]), period_label=prior, estimate_stage="revised",
                note="Revised prior month's MoM change printed in this same release; no unrevised durable-goods comparison is imported from all-manufacturing revisions."),
            source_excerpt=excerpt, reason=basis + " " + STATISTICAL_NOTE + (
                " The source describes the current change as virtually unchanged: a rounded 0.0%, not exact equality." if zero else "")))
    return EconomicRelease(id=f"census-durable-{published.date()}-{document.sha256[:16]}", family="durable_goods",
        title=f"Advance Durable Goods — {measured:%B %Y}", published_at=published.astimezone(timezone.utc),
        reference_period_label=measured.strftime("%B %Y"), reference_period_basis="reference_month", estimate_stage="advance",
        is_latest_release=True, readings=readings, source_url=DURABLE_PDF_URL, retrieved_at=document.retrieved_at,
        source_updated_at=document.source_updated_at,
        vintage_note="Snapshot of the latest available official Census advance Durable Goods PDF. Prior values retain this release's revisions; this is not the subsequent full manufacturing report or an immutable original vintage.",
        notes=["The current PDF URL is mutable. The printed publication clock is separate from retrieval and HTTP Last-Modified.",
            "PDF SHA-256: " + document.sha256,
            "Coverage is total and excluding-transportation new orders only. Shipments, unfilled orders, inventories, core capital goods, defense subsets and NSA/YTD columns are separate measures.",
            "The printed reference month is retained without inventing exact survey observation boundaries. No consensus forecast or complete historical archive is supplied.",
            "Percentages are the printed MoM changes checked against rounded-million inputs. No YoY figure is inferred from the Table 1 year-to-date percentage column.",
            "The all-manufacturing prior-revision paragraph cannot supply a formerly published durable-goods estimate. Former durable values remain unavailable.",
            STATISTICAL_NOTE])
