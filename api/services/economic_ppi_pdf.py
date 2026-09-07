"""Four exact final-demand changes from one dated BLS PPI PDF snapshot.

Table 1's annual column is unadjusted despite its seasonally adjusted title.
The exclusion aggregate is FD49116, not the different less-foods-and-energy
series. Printed rates remain primary; rounded Table 3 indexes corroborate the
monthly rates, without inventing annual priors or original release vintages.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from api.economic_release_schemas import EconomicComparison, EconomicReading, EconomicRelease
from api.services.economic_ppi_pdf_reader import MAX_PAGES, MAX_TEXT_CHARS, PPI_PDF_URL, PpiDocument

EASTERN = ZoneInfo("America/New_York")
MONTH = "(?:" + "|".join(calendar.month_name[1:]) + ")"
NUMBER = r"(?:0|[1-9]\d*)\.\d"
RATE = r"-?(?:0|[1-9]\d*)\.\d"
UP = r"(?:increased|rose|advanced|edged up|inched up|moved up)"
DOWN = r"(?:decreased|fell|declined|edged down|inched down|moved down)"
CHANGE = rf"(?:(?:{UP}|{DOWN}) {NUMBER} percent|was unchanged|were unchanged)"
PRIOR = rf"(?:(?:inching up|edging up|rising|increasing|advancing|moving up|inching down|edging down|falling|decreasing|declining|moving down) {NUMBER} percent|being unchanged)"
EXCLUSION = "Final demand less foods, energy, and trade services"
TITLES = {
    1: "Table 1. Producer price index percentage changes and weights for Final Demand-Intermediate Demand groupings, seasonally adjusted",
    2: "Table 2. Producer price index percentage changes for selected commodity groupings by Final Demand- Intermediate Demand category, seasonally adjusted",
    3: "Table 3. Producer price indexes for Final Demand-Intermediate Demand groupings, seasonally adjusted",
}
REVISION = ("All indexes are subject to revision for 4 months after their originally scheduled publication to incorporate late reports and corrections by survey respondents. "
            "In addition, seasonally adjusted indexes are subject to change for up to 5 years due to the recalculation of seasonal factors published each January.")
FOODS = ("The PPI definition of foods does not include food and beverages for immediate consumption. PPI defines food and beverages for immediate consumption as the service of preparing "
         "meals, snacks, and beverages to customer order for immediate on-premises and off-premises consumption.")
TABLE_ONE_NOTES = ("1 Comprehensive relative importance figures are initially computed after the publication of December indexes and are recalculated after final December indexes are available. "
    "Individual items and subtotals may not add exactly to totals because of rounding differences. 2 " + REVISION +
    " 3 PPI defines Total finished as including only the personal consumption and private capital investment portions of final demand. "
    "4 Trade indexes measure changes in margins received by wholesalers and retailers. 5 " + FOODS +
    " 6 Distributive services include transportation, warehousing, and trade of goods. 7 Includes intermediate trade, transportation, and warehousing services. "
    "8 Includes crude petroleum. 9 Excludes crude petroleum. p Preliminary ″ -″ Data not available.")


def _compact(text: str) -> str:
    # These ligatures represent letters, never missing digits or punctuation.
    return re.sub(r"\s+", " ", text.replace("ﬁ", "fi").replace("ﬂ", "fl")).strip()


def _one(pattern: str, text: str, description: str, flags: int = 0):
    matches = list(re.finditer(pattern, text, flags))
    if len(matches) != 1:
        raise ValueError(f"The PPI PDF needs one unambiguous {description}.")
    return matches[0]


def _offset(value: date, months: int) -> date:
    year, month = divmod(value.year * 12 + value.month - 1 + months, 12)
    return date(year, month + 1, 1)


def _month(value: str) -> int:
    if value not in calendar.month_name:
        raise ValueError("The PPI reference month is unsupported.")
    return list(calendar.month_name).index(value)


def _printed_month(value: date) -> str:
    return rf"(?:{calendar.month_name[value.month]}|{calendar.month_abbr[value.month]}\.?" + (r"|Sept\." if value.month == 9 else "") + ")"


def _publication(first: str, whole: str, now: datetime, retrieved: datetime) -> datetime:
    if len(re.findall("is embargoed until", whole, re.I)) != 1:
        raise ValueError("The PPI publication identity is missing or duplicated.")
    match = re.match(rf"(?:1 )?Transmission of material in this release is embargoed until USDL (\d{{2}})-\d{{4}} "
        rf"(\d{{1,2}}):(\d{{2}}) (a\.m\.|p\.m\.) \(ET\) "
        rf"(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), ({MONTH}) (\d{{1,2}}), (20\d{{2}}) Technical information:", first)
    if not match:
        raise ValueError("The PPI publication block is unsupported or qualified.")
    short_year, hour, minute, meridiem, weekday, month, day, year = match.groups()
    if int(short_year) != int(year) % 100 or not 1 <= int(hour) <= 12 or not 0 <= int(minute) <= 59:
        raise ValueError("The PPI report year or publication clock disagrees.")
    published = datetime(int(year), _month(month), int(day), int(hour) % 12 + (12 if meridiem == "p.m." else 0), int(minute), tzinfo=EASTERN)
    if (published.strftime("%A") != weekday or published > now or published > retrieved
            or published.replace(fold=1).utcoffset() != published.utcoffset()):
        raise ValueError("The PPI publication date is inconsistent or still in the future.")
    return published


def _table_header(number: int, measured: date, continued: bool) -> str:
    header = re.escape(TITLES[number] + (" — Continued" if continued else ""))
    if number == 3:
        header += re.escape(f" [{measured:%B %Y}, Index base Nov. 2009=100, unless otherwise indicated] Grouping Other index base Commodity code Seasonally adjusted index 1 Group code Item code ")
        return header + " ".join(_printed_month(_offset(measured, offset)) + f" {_offset(measured, offset).year}" + ("p" if offset > -4 else "") for offset in range(-4, 1))
    header += re.escape(f" [{measured:%B %Y}] Grouping Commodity code ")
    if number == 1:
        header += re.escape(f"Relative Impor- tance Dec. {measured.year - 1}1 ")
    note = 2 if number == 1 else 1
    header += re.escape(f"Unadjusted 12-month percent change{note} Seasonally adjusted 1-month percent change {note} Group code Item code ")
    header += _printed_month(measured) + f" {measured.year - 1} to " + _printed_month(measured) + f" {measured.year} p "
    return header + " ".join(_printed_month(_offset(measured, offset - 1)) + " to " + _printed_month(_offset(measured, offset)) + ("p" if offset > -4 else "") for offset in range(-4, 1))


def _table_pages(pages: tuple[str, ...], number: int, measured: date) -> list[tuple[int, str, str]]:
    # Inspect every occurrence, including unsupported lowercase or moved
    # headings; an unrecognized current table cannot silently become absent.
    candidates = [(index + 1, page) for index, page in enumerate(pages)
                  if re.search(rf"(?m)^\s*Table {number}\.", page, re.I)]
    if not candidates or [index for index, _ in candidates] != list(range(candidates[0][0], candidates[-1][0] + 1)):
        raise ValueError("The PPI table's continuation pages are missing or reordered.")
    result = []
    for position, (index, page) in enumerate(candidates):
        compact = _compact(page)
        match = re.match(_table_header(number, measured, position > 0) + r"(?= )", compact)
        if (not match or len(re.findall(rf"Table {number}\.", compact, re.I)) != 1
                or not re.search(rf"\s{index}$", compact)):
            raise ValueError("The PPI table's dates, bases, continuation or page identity disagree.")
        result.append((index, page, match[0]))
    return result


def _row(group: list[tuple[int, str, str]], label: str, code: str, *, footnote: str = "", index_base: str = "", digits: int = 1, count: int = 7):
    # Count by source code before exact extraction. A lowercase, footnoted or
    # otherwise unsupported second row is a conflict, not a row to ignore.
    if sum(len(re.findall(r"\bFD\s+" + code + r"\b", page, re.I)) for _, page, _ in group) != 1:
        raise ValueError("The selected PPI series code is missing or duplicated.")
    matches = []
    pattern = (r"^[ \t]*" + re.escape(label + footnote) + r"(?:\.[ \t]*){2,}" + re.escape(index_base) +
               r"FD[ \t]+" + code + r"[ \t]+(" + r"-?\d+\.\d+" + (r"[ \t]+-?\d+\.\d+") * (count - 1) + r")[ \t]*$")
    for page_number, page, header in group:
        normalized_page = page.replace("ﬁ", "fi")
        for match in re.finditer(pattern, normalized_page, re.M):
            previous = next((line.strip() for line in reversed(normalized_page[:match.start()].splitlines()) if line.strip()), "")
            # A wrapped prefix immediately preceding the selected row is part
            # of its label, unless it is an observed section heading/header or
            # a completed preceding dot-leader data row.
            if (previous != "Final Demand" and previous != "Special Groupings of Final Demand"
                    and previous != "Final Demand Special Groupings"
                    and not re.search(r"(?:\.[ \t]*){2,}.*\d$", previous)
                    and not header.endswith(previous)):
                raise ValueError("The selected PPI row has an unsupported wrapped label or qualification.")
            matches.append((match, page_number, header))
    if len(matches) != 1:
        raise ValueError("The exact PPI aggregate code and unqualified row label are missing or duplicated.")
    match, page_number, header = matches[0]
    tokens = match[1].split()
    if any(not re.fullmatch(rf"-?(?:0|[1-9]\d*)\.\d{{{3 if count == 7 and position == 0 else digits}}}", value)
           for position, value in enumerate(tokens)):
        raise ValueError("The PPI row has unsupported printed numeric precision.")
    values = list(map(Decimal, tokens))
    if any(not -100 < value <= 1000 for value in values) or (digits == 3 and any(value <= 0 for value in values)):
        raise ValueError("The PPI row contains unsupported rates or index levels.")
    return values, f"Table {1 if count == 7 else 2 if count == 6 else 3}, page {page_number}. {header}. {_compact(match[0])}", match[0]


def _revision_notes(group: list[tuple[int, str, str]]) -> str:
    last_number, last_page, _ = group[-1]
    match = _one(r"(?m)^1 Comprehensive relative importance", last_page, "Table 1 footnote block")
    notes = re.sub(rf"\s+{last_number}$", "", _compact(last_page[match.start():]))
    if notes != TABLE_ONE_NOTES:
        raise ValueError("The PPI table has unsupported preliminary, revision or basket qualifications.")
    for page_number, page, _ in group[:-1]:
        if not _compact(page).endswith(f"See footnotes at end of table. {page_number}"):
            raise ValueError("The PPI table continuation footer is unsupported.")
    return notes


def _table_qualifications(pages: tuple[str, ...], tables: dict) -> None:
    # From the first data table onward every page belongs to a supported
    # table or its exact continued footnotes. Do not discard a late extra page.
    first = tables[1][0][0]
    owned = [number for key in (1, 2, 3) for number, _, _ in tables[key]]
    last = tables[3][-1][0]
    if owned != list(range(first, last + 1)) or len(pages) not in (last, last + 1):
        raise ValueError("The PPI source has an unsupported table or trailing page.")
    two_notes = ("1 " + REVISION + " 2 Seasonal tests did not indicate the presence of seasonality. Data shown is not seasonally adjusted. "
        "3 Trade indexes measure changes in margins received by wholesalers and retailers. p Preliminary ″ -″ Data not available. NOTE: The term ″ (partial)″ denotes incomplete coverage of the index category.")
    three_notes = ("1 " + REVISION + " 2 PPI defines Total finished as including only the personal consumption and private capital investment portions of final demand. "
        "3 Trade indexes measure changes in margins received by wholesalers and retailers. 4 " + FOODS +
        " 5 Distributive services include transportation, warehousing, and trade of goods. 6 Includes intermediate trade, transportation, and warehousing services. "
        "7 Includes crude petroleum. 8 Excludes crude petroleum. p Preliminary ″ -″ Data not available.")
    for key, expected in ((2, two_notes), (3, three_notes)):
        number, page, _ = tables[key][-1]
        start = _one(r"(?m)^1 All indexes", page, f"Table {key} revision footnotes").start()
        notes = re.sub(rf"\s+{number}$", "", _compact(page[start:]))
        if key == 3 and len(pages) == last + 1:
            notes += " " + re.sub(rf"\s+{last + 1}$", "", _compact(pages[-1]))
        if notes != expected:
            raise ValueError("The PPI index/rate table has unsupported source qualifications.")
    for group in tables.values():
        for number, page, header in group:
            lines = page.splitlines()
            header_end = next((index for index in range(len(lines)) if _compact("\n".join(lines[:index + 1])) == header), None)
            if header_end is None:
                raise ValueError("The PPI table header does not end at a source line boundary.")
            body = "\n".join(lines[header_end + 1:])
            body = re.split(r"(?m)^1 (?:Comprehensive|All indexes)", body)[0]
            # Dot-leader rows and wrapped labels are the observed table
            # grammar. Unbound prose between the header, rows and footnotes
            # cannot qualify the selected series unnoticed.
            body = re.sub(r"(?m)^.*(?:\.[ \t]*){2,}.*$", "", body)
            body = body.replace("See footnotes at end of table.", "").replace("Gov. purchased services", "Government purchased services")
            if (re.search(r"[.!?]", body)
                    or re.search(r"\b(?:not seasonally adjusted|unadjusted|annualized|provisional|qualifies|supersedes|note\s*:|this table|these figures|figures above)\b", body, re.I)
                    or re.search(r"(?m)^\s*(?:excluding|excludes)\b", body, re.I)):
                raise ValueError("The PPI table contains unsupported prose outside its footnotes.")


def _corroborate_indexes(rates: list[Decimal], indexes: list[Decimal]) -> None:
    # Both current and earlier indexes are rounded to 0.001 and rates to 0.1.
    # Intersect their possible intervals instead of deriving a new rate from
    # rounded levels, notably the printed unchanged final-demand value.
    for position in range(1, 5):
        prior, current, printed = indexes[position - 1], indexes[position], rates[position + 2]
        lower = ((current - Decimal("0.0005")) / (prior + Decimal("0.0005")) - 1) * 100
        upper = ((current + Decimal("0.0005")) / (prior - Decimal("0.0005")) - 1) * 100
        if lower > printed + Decimal("0.05") or upper < printed - Decimal("0.05"):
            raise ValueError("The PPI printed monthly rates conflict with the dated rounded indexes.")


def _change(value: str) -> Decimal:
    if value in ("was unchanged", "were unchanged", "being unchanged"):
        return Decimal("0.0")
    match = re.fullmatch(rf"(.+) ({NUMBER}) percent", value)
    if not match:
        raise ValueError("The PPI narrative change is unsupported.")
    negative = re.search(r"down|fell|falling|decreas|declin", match[1]) is not None
    return Decimal(match[2]) * (-1 if negative else 1)


def _component_bridge(text: str, measured: date, rows: dict) -> None:
    component = r"(?:goods|services|construction)"
    direction = r"(?:increase|advance|decrease|decline)"
    three = re.fullmatch(rf"In {measured:%B}, a ({NUMBER})-percent ({direction}) in the index for final demand ({component}) and a ({NUMBER})-percent ({direction}) in prices for final demand ({component}) offset a ({NUMBER})-percent ({direction}) in the index for final demand ({component})\.", text)
    if three:
        components = [three[index] for index in (3, 6, 9)]
        signed = [Decimal(three[index]) * (-1 if three[index + 1] in ("decrease", "decline") else 1) for index in (1, 4, 7)]
        if len(set(components)) == 3 and signed == [rows[key][6] for key in components]:
            return
    two = re.fullmatch(rf"The {measured:%B} (increase|decrease) in prices for final demand can be traced to a ({NUMBER})-percent ({direction}) in the index for final demand ({component})\. In contrast, prices for final demand ({component}) ({CHANGE})\.", text)
    if two:
        signed = Decimal(two[2]) * (-1 if two[3] in ("decrease", "decline") else 1)
        headline = rows["final_demand"][6]
        if (two[4] != two[5] and signed == rows[two[4]][6] and _change(two[6]) == rows[two[5]][6]
                and (headline > 0 if two[1] == "increase" else headline < 0)):
            return
    raise ValueError("The PPI component bridge is unsupported or conflicts with its dated component rows.")


def _narrative(first: str, measured: date, rows: dict) -> tuple[dict[str, str], str]:
    heading = f"PRODUCER PRICE INDEXES – {measured:%B %Y}".upper()
    start = first.index(heading) + len(heading)
    end = first.find("Chart 1.", start)
    if end < 0:
        raise ValueError("The complete PPI headline source block is unavailable.")
    block = first[start:end].strip()
    # Separate the aggregate clauses from their known component bridge. Every
    # clause remains consumed and source checked, while incidental positive
    # streak counts and the component ordering need not stay July-specific.
    main = re.match(rf"The Producer Price Index for final demand (?P<current>{CHANGE}) in (?P<month>{MONTH}), seasonally adjusted, the U\.S\. Bureau of Labor Statistics reported today\. "
        rf"Final demand prices (?P<prior>{CHANGE}) in (?P<prior_month>{MONTH})(?: (?P<prior_year>20\d{{2}}))? and (?P<previous>{CHANGE}|{NUMBER} percent) in (?P<previous_month>{MONTH})(?: (?P<previous_year>20\d{{2}}))?\. \(See table A\.\) "
        rf"On an unadjusted basis, the index for final demand (?P<annual>{CHANGE}) for the 12 months ended (?:in )?(?P<annual_month>{MONTH})(?: (?P<annual_year>20\d{{2}}))?\. ", block)
    if not main:
        raise ValueError("The complete PPI headline final-demand clauses are unsupported.")
    prior, previous = _offset(measured, -1), _offset(measured, -2)
    previous_change = main["previous"]
    if re.fullmatch(NUMBER + " percent", previous_change):
        # An omitted repeated verb retains only the preceding explicit verb.
        verb = re.fullmatch(rf"(.+) {NUMBER} percent", main["prior"])
        if not verb:
            raise ValueError("The PPI prior shared direction is ambiguous.")
        previous_change = verb[1] + " " + previous_change
    if ([main["month"], main["prior_month"], main["previous_month"], main["annual_month"]] !=
            [measured.strftime("%B"), prior.strftime("%B"), previous.strftime("%B"), measured.strftime("%B")]
            or any(main[key] is not None and int(main[key]) != expected for key, expected in
                   (("prior_year", prior.year), ("previous_year", previous.year), ("annual_year", measured.year)))
            or [_change(main["current"]), _change(main["prior"]), _change(previous_change), _change(main["annual"])] !=
               [rows["final_demand"][6], rows["final_demand"][5], rows["final_demand"][4], rows["final_demand"][1]]):
        raise ValueError("The PPI final-demand narrative and dated rows disagree.")
    exclusion_start = _one(r"(?:Prices for|The index for) final demand less foods, energy, and trade services ", block[main.end():], "exclusion headline").start() + main.end()
    _component_bridge(block[main.end():exclusion_start].strip(), measured, rows)
    exclusion_text = block[exclusion_start:]
    ordinal = r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|[1-9]\d{0,2}(?:st|nd|rd|th))"
    exclusion = re.fullmatch(rf"(?:Prices for|The index for) final demand less foods, energy, and trade services (?P<current>{CHANGE}) in (?P<month>{MONTH})"
        rf"(?: after (?P<prior>{PRIOR}) in (?P<prior_month>{MONTH})|, the {ordinal} consecutive (?P<direction>increase|decrease))\. "
        rf"For the 12 months ended in (?P<annual_month>{MONTH}), (?:the index for|prices for) final demand less foods, energy, and trade services (?P<annual>{CHANGE})\.", exclusion_text)
    if not exclusion:
        raise ValueError("The complete PPI exclusion aggregate clauses are unsupported or qualified.")
    current_rate = rows["ex_food_energy_trade"][6]
    if ([exclusion["month"], exclusion["annual_month"]] != [measured.strftime("%B")] * 2
            or [_change(exclusion["current"]), _change(exclusion["annual"])] != [current_rate, rows["ex_food_energy_trade"][1]]
            or exclusion["prior"] and (exclusion["prior_month"] != prior.strftime("%B") or _change(exclusion["prior"]) != rows["ex_food_energy_trade"][5])
            or exclusion["direction"] and not (current_rate > 0 if exclusion["direction"] == "increase" else current_rate < 0)):
        raise ValueError("The PPI exclusion narrative dates, signed changes or direction conflict.")
    return {"final_demand": main[0].strip(), "ex_food_energy_trade": exclusion_text}, block


def _seasonal_reanalysis(whole: str, measured: date) -> tuple[str, str]:
    if "PPI Recalculates Seasonal Adjustment Factors" not in whole:
        return "", ""
    if measured.month != 1:
        raise ValueError("The PPI seasonal-reanalysis notice has an unsupported current period.")
    prior = measured.year - 1
    vintage_note = (f"Tables E and F provide seasonally adjusted percent changes for major FD-ID system indexes in {prior}, based on former and recalculated seasonal factors. "
        f"These percent changes are based on PPI data through December {prior}, which include final price data through August {prior} and revised interim data for September through November. "
        f"This differs from values shown in tables A through C of this release for January {measured.year}, which include final price data through September {prior} and revised interim data for October through December.")
    table_heading = (f"Table E. Over-the-month percent changes in major final demand indexes, seasonally adjusted, using former and recalculated seasonal factors for {prior} "
        "Final demand Final demand goods Final demand services Final demand less foods, energy, and trade services Month Former Recalculated Former Recalculated Former Recalculated Former Recalculated")
    _one(re.escape(vintage_note + " " + table_heading), whole, "separate seasonal-reanalysis vintage and table header")
    return "Annual seasonal reanalysis is explicitly disclosed. Tables E/F use a separate vintage and are not used for the current readings or their priors. Source: " + vintage_note, table_heading


def _qualifications(whole: str, narrative: str, table_rows: list[str], reanalysis_heading: str) -> None:
    remaining = whole.replace(narrative, "", 1)
    remaining = remaining.replace(REVISION, "")
    if reanalysis_heading:
        remaining = remaining.replace(reanalysis_heading, "", 1)
    for row in table_rows:
        remaining = remaining.replace(_compact(row), "", 1)
    # Remaining exact aggregate assertions cannot be discarded merely because
    # they use a different verb, occur late in technical notes, or are lowercase.
    if (re.search(re.escape(EXCLUSION), remaining, re.I)
            or re.search(r"\bfinal[ -]demand(?: index| prices| rate| change| figures)? (?:was|were|is|are|has|rose|fell|increased|decreased|declined|advanced|edged|inched|moved|unchanged|instead|should|must|\d)", remaining, re.I)
            or re.search(r"\b(?:CORRECTED|CORRECTION|ERRATUM|WITHDRAWN|SUPERSEDED|REISSUED|REVISED RELEASE|annualized|provisional)\b", whole, re.I)
            or re.search(r"\b(?:the|these|all) (?:monthly |annual |headline |reported )?(?:figures|readings|estimates|results|values|changes|rates|indexes|index readings)(?: (?:above|shown|reported|in this release|in this table))? (?:are|were|have been|represent|reflect|exclude|include|apply|should)\b", remaining, re.I)
            or re.search(r"\b(?:preceding|above|reported|current) (?:Table \d+ )?(?:indexes|figures|readings|changes|rates) (?:are|were|have been|exclude|include|should)\b", remaining, re.I)
            or re.search(r"\b(?:release|publication) (?:time|date|clock) (?:above |shown )?(?:is|was|remains|has)\b", remaining, re.I)):
        raise ValueError("The PPI source contains an unsupported aggregate or publication qualification.")


def parse_ppi_pdf(document: PpiDocument, *, now: datetime | None = None) -> EconomicRelease:
    now = now or datetime.now(timezone.utc)
    if (not 1 <= len(document.pages) <= MAX_PAGES or any(not isinstance(page, str) for page in document.pages)
            or sum(map(len, document.pages)) > MAX_TEXT_CHARS or not re.fullmatch(r"[0-9a-f]{64}", document.sha256)
            or now.utcoffset() is None or document.retrieved_at.utcoffset() is None or document.retrieved_at > now):
        raise ValueError("The PPI snapshot lacks bounded text, a source hash or valid retrieval clock.")
    pages = document.pages
    whole, first = _compact(" ".join(pages)), _compact(pages[0])
    published = _publication(first, whole, now, document.retrieved_at)
    heading = _one(r"PRODUCER PRICE INDEXES – ([A-Z]+) (20\d{2})", whole, "reference heading")
    if heading[0] not in first or len(re.findall(r"PRODUCER PRICE INDEXES [–—-]", whole, re.I)) != 1:
        raise ValueError("The PPI reference heading is duplicated or misplaced.")
    measured = date(int(heading[2]), _month(heading[1].title()), 1)
    if _offset(measured, 1) > published.date():
        raise ValueError("The PPI reference month is not completed at publication.")
    tables = {number: _table_pages(pages, number, measured) for number in (1, 2, 3)}
    revision_notes = _revision_notes(tables[1])
    _table_qualifications(pages, tables)
    rows, excerpts, source_rows = {}, {}, []
    for key, label, code in (("final_demand", "Final demand", "4"), ("ex_food_energy_trade", EXCLUSION, "49116")):
        exclusion = key != "final_demand"
        row, excerpt, raw = _row(tables[1], label, code, footnote=" 5" if exclusion else "")
        if not 0 < row[0] <= 100 or not exclusion and row[0] != 100:
            raise ValueError("The PPI row does not represent its stated aggregate population.")
        indexes, index_excerpt, index_raw = _row(tables[3], label, code, footnote=" 4" if exclusion else "",
                                                index_base="08/13 " if exclusion else "", digits=3, count=5)
        _corroborate_indexes(row, indexes)
        rows[key], excerpts[key] = row, excerpt + " " + index_excerpt
        source_rows.extend([raw, index_raw])
    repeated, _, raw = _row(tables[2], "Final demand", "4", count=6)
    if repeated != rows["final_demand"][1:]:
        raise ValueError("The repeated PPI final-demand table conflicts with Table 1.")
    source_rows.append(raw)
    for key, code in (("goods", "41"), ("services", "42"), ("construction", "43")):
        rows[key], _, _ = _row(tables[1], "Final demand " + key, code)
    narratives, narrative = _narrative(first, measured, rows)
    reanalysis_note, reanalysis_heading = _seasonal_reanalysis(whole, measured)
    _qualifications(whole, narrative, source_rows, reanalysis_heading)
    readings = []
    preliminary = "The current and prior monthly columns and current annual column are marked p (Preliminary). " + REVISION
    for key, label in (("final_demand", "Final demand"), ("ex_food_energy_trade", EXCLUSION)):
        for basis in ("mom", "yoy"):
            monthly = basis == "mom"
            readings.append(EconomicReading(id=f"ppi_{key}_{basis}", label=label,
                value=float(rows[key][6 if monthly else 1]), change_basis=basis,
                seasonal_adjustment="seasonally_adjusted" if monthly else "not_seasonally_adjusted",
                prior_period=EconomicComparison(value=float(rows[key][5]), period_label=_offset(measured, -1).strftime("%B %Y"),
                    note="Preliminary monthly change as printed in this release; it may differ from the original prior release.") if monthly else None,
                source_excerpt=narratives[key] + " " + excerpts[key] + " Table 1 footnotes: " + revision_notes,
                reason="Preliminary; subject to respondent and seasonal revisions. See Versions and revision policy." +
                    (" No earlier annual comparison is supplied." if not monthly else "")))
    return EconomicRelease(id=f"bls-ppi-{published.date()}-{document.sha256[:16]}", family="ppi",
        title=f"Producer Price Indexes — {measured:%B %Y}", published_at=published.astimezone(timezone.utc),
        reference_period_label=measured.strftime("%B %Y"), reference_period_basis="reference_month", estimate_stage="monthly_release",
        is_latest_release=True, readings=readings, source_url=PPI_PDF_URL, retrieved_at=document.retrieved_at,
        source_updated_at=document.source_updated_at, source_sha256=document.sha256,
        vintage_note="Snapshot of the latest available official PPI PDF at retrieval, not an immutable original release vintage or a complete revised time series. Monthly priors are printed in this same PDF.",
        notes=["The fixed source URL is mutable. Retrieval time and the PDF SHA-256 identify the downloaded snapshot.",
            "Publication is the explicit release embargo clock. The HTTP update header and the next scheduled release notice are separate clocks.",
            "Only final demand and final demand less foods, energy, and trade services are covered. Less foods and energy alone is a different aggregate.",
            "Monthly changes are seasonally adjusted; annual changes are unadjusted 12-month changes, not annualized monthly rates. No consensus estimates are supplied.",
            "The reference month does not establish exact observation dates for all producer prices. Table 3's rounded adjusted indexes corroborate monthly rates but do not replace the printed percentages.",
            preliminary, FOODS, *([reanalysis_note] if reanalysis_note else [])])
