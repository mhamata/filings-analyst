"""Four national CPI-U changes from one identified official PDF snapshot.

Published percentages remain the values returned. Table indexes corroborate
unadjusted changes within their printed precision; they never replace the
seasonally adjusted monthly rates or manufacture a historical release vintage.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from api.economic_release_schemas import EconomicComparison, EconomicReading, EconomicRelease
from api.services.economic_cpi_pdf_reader import CPI_PDF_URL, MAX_PAGES, MAX_TEXT_CHARS, CpiDocument

MONTH = "(?:" + "|".join(calendar.month_name[1:]) + ")"
NUMBER = r"(?:0|[1-9]\d*)\.\d"
CHANGE = rf"(?:(?:increased|rose|fell|decreased|declined) {NUMBER} percent|was unchanged)"
PRIOR_CHANGE = rf"(?:(?:rising|increasing|falling|decreasing|declining) {NUMBER} percent|being unchanged)"
TABLE_NUMBER = r"-?(?:0|[1-9]\d*)\.\d{1,3}"
TABLE_ONE = "Table 1. Consumer Price Index for All Urban Consumers (CPI-U): U.S. city average, by expenditure category,"
TABLE_FIVE = "Table 5. Chained Consumer Price Index for All Urban Consumers (C-CPI-U) and the Consumer Price Index for All Urban Consumers (CPI-U): U.S. city average, all items index,"
CPI_NAME = "Consumer Price Index for All Urban Consumers (CPI-U)"
CORE_NAME = "all items less food and energy"
EASTERN = ZoneInfo("America/New_York")


def _compact(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _one(pattern: str, text: str, description: str, flags: int = 0):
    matches = list(re.finditer(pattern, text, flags))
    if len(matches) != 1:
        raise ValueError(f"The CPI PDF needs one unambiguous {description}.")
    return matches[0]


def _month(value: str) -> int:
    if value not in calendar.month_name:
        raise ValueError("The CPI reference month is unsupported.")
    return list(calendar.month_name).index(value)


def _offset(measured: date, offset: int) -> date:
    year, month = divmod(measured.year * 12 + measured.month - 1 + offset, 12)
    return date(year, month + 1, 1)


def _date_pattern(value: date) -> str:
    return rf"(?:{calendar.month_name[value.month]}|{calendar.month_abbr[value.month]}\.?) {value.year}"


def _change(text: str) -> Decimal:
    if text in ("was unchanged", "being unchanged"):
        return Decimal("0.0")
    match = re.fullmatch(rf"(increased|rose|fell|decreased|declined|rising|increasing|falling|decreasing|declining) ({NUMBER}) percent", text)
    if not match:
        raise ValueError("The CPI percentage change has unsupported precision or direction.")
    value = Decimal(match[2]) * (-1 if match[1] in ("fell", "decreased", "declined", "falling", "decreasing", "declining") else 1)
    if not -100 < value <= 1000:
        raise ValueError("The CPI percentage change is outside the supported range.")
    return value


def _publication(first: str, now: datetime, retrieved: datetime) -> datetime:
    match = re.match(rf"Transmission of material in this release is embargoed until USDL-(\d{{2}})-\d{{4}} "
        rf"(\d{{1,2}}):(\d{{2}}) (a\.m\.|p\.m\.) \(ET\) "
        rf"(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), ({MONTH}) (\d{{1,2}}), (20\d{{2}}) Technical information:", first)
    if not match:
        raise ValueError("The CPI publication block is unsupported or qualified.")
    short_year, hour, minute, meridiem, weekday, month, day, year = match.groups()
    if int(short_year) != int(year) % 100 or not 1 <= int(hour) <= 12 or not 0 <= int(minute) <= 59:
        raise ValueError("The CPI report year or publication clock disagrees.")
    published = datetime(int(year), _month(month), int(day), int(hour) % 12 + (12 if meridiem == "p.m." else 0), int(minute), tzinfo=EASTERN)
    if (published.strftime("%A") != weekday or published > now or published > retrieved
            or published.replace(fold=1).utcoffset() != published.utcoffset()):
        raise ValueError("The CPI publication date is inconsistent or still in the future.")
    return published


def _row(page: str, label: str, count: int):
    # Keep line boundaries and the entire row label. Qualified subgroups and
    # footnoted rows cannot impersonate the national aggregate CPI-U series.
    return _one(r"^[ \t]*" + re.escape(label) + r"(?:\.[ \t]*){2,}(" + TABLE_NUMBER +
        (r"[ \t]+" + TABLE_NUMBER) * (count - 1) + r")[ \t]*$", page, label + " row", re.M)


def _table_page(pages: tuple[str, ...], title: str) -> tuple[str, int]:
    candidates = [(page, index + 1) for index, page in enumerate(pages) if title in _compact(page)]
    if len(candidates) != 1 or _compact(candidates[0][0]).count(title) != 1:
        raise ValueError("The CPI source table is missing or duplicated.")
    return candidates[0]


def _corroborate_unadjusted(row: list[Decimal]) -> None:
    if row[0] <= 0 or row[0] > 100 or any(value <= 0 for value in row[1:4]):
        raise ValueError("The CPI table indexes or relative importance are invalid.")
    # Indexes are rounded to 0.001; rates to 0.1. Check overlap of their
    # possible intervals rather than asserting exact equality from rounded data.
    for base, printed in ((row[1], row[4]), (row[2], row[5])):
        lower = ((row[3] - Decimal("0.0005")) / (base + Decimal("0.0005")) - 1) * 100
        upper = ((row[3] + Decimal("0.0005")) / (base - Decimal("0.0005")) - 1) * 100
        if lower > printed + Decimal("0.05") or upper < printed - Decimal("0.05"):
            raise ValueError("The printed unadjusted CPI rates disagree with their rounded indexes.")


def _summary_table(pages: tuple[str, ...], measured: date) -> tuple[dict, str]:
    page, number = _table_page(pages, TABLE_ONE)
    all_items, core = _row(page, "All items", 9), _row(page, "All items less food and energy", 9)
    # Every dated column must be printed. Neither the embargo nor column
    # position can supply an unstated reference year.
    period = {offset: _date_pattern(_offset(measured, offset)) for offset in (-12, -3, -2, -1, 0)}
    header = re.escape(TABLE_ONE) + " " + period[0] + re.escape(
        " [1982-84=100, unless otherwise noted] Expenditure category Relative impor- tance ") + period[-1] + re.escape(
        " Unadjusted indexes Unadjusted percent change Seasonally adjusted percent change ")
    header += " ".join([period[-12], period[-1], period[0], period[-12] + "- " + period[0],
        period[-1] + "- " + period[0], period[-3] + "- " + period[-2], period[-2] + "- " + period[-1], period[-1] + "- " + period[0]])
    if not re.fullmatch(header, _compact(page[:all_items.start()])):
        raise ValueError("The CPI summary column dates, series or adjustment bases disagree.")
    # This known numbered footnote applies only to marked component rows.
    # Other adjustment qualifications need review, including wrapped notes.
    body = re.sub(r"(?m)^1 Not seasonally adjusted\.[ \t]*$", "", page[all_items.start():])
    if re.search(r"\b(?:seasonally adjusted|seasonally unadjusted|unadjusted)\b", _compact(body), re.I):
        raise ValueError("The CPI summary has unsupported adjustment qualifications.")
    result = {}
    for key, match in (("all_items", all_items), ("core", core)):
        row = [Decimal(value) for value in match[1].split()]
        if (not all(re.fullmatch(r"\d+\.\d{3}", value) for value in match[1].split()[:4])
                or not all(re.fullmatch(r"-?\d+\.\d", value) for value in match[1].split()[4:])
                or any(not -100 < value <= 1000 for value in row[4:])):
            raise ValueError("The CPI summary has unsupported index/rate precision or values.")
        _corroborate_unadjusted(row)
        result[key] = row
    if result["all_items"][0] != 100:
        raise ValueError("The all-items row does not represent the complete CPI-U basket.")
    return result, f"Table 1, page {number}. " + _compact(page[:all_items.start()]) + ". " + _compact(all_items[0]) + "; " + _compact(core[0])


def _annual_history(pages: tuple[str, ...], measured: date, all_items: list[Decimal], prior_year_change: Decimal) -> str:
    page, number = _table_page(pages, TABLE_FIVE)
    heading = re.escape(TABLE_FIVE) + " " + _date_pattern(measured) + re.escape(
        " [Percent changes] Month Year Unadjusted 1-month percent change Unadjusted 12-month percent change C-CPI-U1 CPI-U C-CPI-U1 CPI-U")
    if not re.match(heading + " ", _compact(page)):
        raise ValueError("The CPI history series, period or adjustment columns are unsupported.")
    if re.search(r"\bseasonally adjusted\b", _compact(page), re.I):
        raise ValueError("The unadjusted CPI history contains an incompatible adjustment qualification.")
    current = _row(page, measured.strftime("%B %Y"), 4)
    prior = _row(page, _offset(measured, -1).strftime("%B %Y"), 4)
    if any(not re.fullmatch(r"-?\d+\.\d", value) for match in (current, prior) for value in match[1].split()):
        raise ValueError("The CPI history has unsupported rate precision.")
    current_values, prior_values = ([Decimal(value) for value in match[1].split()] for match in (current, prior))
    if current_values[1] != all_items[5] or current_values[3] != all_items[4] or prior_values[3] != prior_year_change:
        raise ValueError("The CPI-U history and headline annual comparison disagree.")
    return f"Table 5, page {number}; final column is unadjusted CPI-U 12-month change: " + _compact(prior[0]) + "; " + _compact(current[0])


def _narrative(first: str, measured: date, rows: dict) -> tuple[dict, dict]:
    if re.search(r"\b(?:not seasonally adjusted|seasonally unadjusted)\b", first, re.I):
        raise ValueError("The CPI headline summary has an unsupported adjustment qualification.")
    month, prior_month = measured.strftime("%B"), _offset(measured, -1).strftime("%B")
    main = _one(re.escape("The " + CPI_NAME) + rf" ({CHANGE}) on a seasonally adjusted basis in ({MONTH}) after ({PRIOR_CHANGE}) in ({MONTH}), the U\.S\. Bureau of Labor Statistics reported today\.", first, "all-items monthly statement")
    annual = _one(rf"Over the last 12 months, the all items index ({CHANGE}) before seasonal adjustment\.", first, "unadjusted annual statement")
    core = _one(rf"The index for {CORE_NAME} ({CHANGE}) after ({PRIOR_CHANGE}) in ({MONTH})\.", first, "core monthly statement")
    annual_prior = _one(rf"The all items index ({CHANGE}) for the 12 months ending ({MONTH}) after ({PRIOR_CHANGE}) for the 12 months ending ({MONTH})\.", first, "all-items annual comparison")
    core_annual = _one(rf"The {CORE_NAME} index ({CHANGE}) over the year, following a ({NUMBER})-percent (increase|decrease) over the 12 months ending ({MONTH})\.", first, "core annual comparison")
    if (main[2] != month or main[4] != prior_month or core[3] != prior_month
            or annual_prior[2] != month or annual_prior[4] != prior_month or core_annual[4] != prior_month):
        raise ValueError("The CPI narrative reference months disagree with the dated table.")
    if ([_change(main[1]), _change(main[3]), _change(annual[1]), _change(annual_prior[1])] !=
            [rows["all_items"][8], rows["all_items"][7], rows["all_items"][4], rows["all_items"][4]]
            or [_change(core[1]), _change(core[2]), _change(core_annual[1])] != [rows["core"][8], rows["core"][7], rows["core"][4]]):
        raise ValueError("The CPI headline and summary table readings disagree.")
    prior = {"all_items": _change(annual_prior[3]), "core": Decimal(core_annual[2]) * (1 if core_annual[3] == "increase" else -1)}
    if not -100 < prior["core"] <= 1000:
        raise ValueError("The core CPI annual comparison is outside the supported range.")
    excerpts = {"all_items_mom": main[0], "all_items_yoy": annual[0] + " " + annual_prior[0],
                "core_mom": core[0], "core_yoy": core_annual[0]}
    return prior, excerpts


def _check_repeated_narrative(whole: str, measured: date, rows: dict) -> None:
    verbs = r"(?:increased|rose|fell|decreased|declined|was unchanged)\b"
    # Exclude only explicitly conditional teaching examples, never extra
    # release statements hidden after a colon or under an alternate label.
    without_examples = re.sub(rf"For example, if the (?:Food index had an effect of|effect of food was a negative) \d+\.\d+, and the All items index {CHANGE}, (?=then |the All items index actually would have been)",
                              "Hypothetical illustration: ", whole, flags=re.I)
    roots = ((re.escape(CPI_NAME) + " " + verbs, 2),
             (rf"index for {CORE_NAME} {verbs}", 3),
             (rf"{CORE_NAME} index {verbs}", 1),
             (rf"all items index {verbs}", 2),
             (rf"index for all items {verbs}", 0))
    if any(len(re.findall(pattern, without_examples, re.I)) != count for pattern, count in roots):
        raise ValueError("The CPI release has duplicate or unsupported aggregate statements.")
    core = _one(rf"The index for {CORE_NAME} ({CHANGE}) in ({MONTH}) after ({PRIOR_CHANGE}) in ({MONTH})\.", whole, "repeated core monthly statement")
    annual = _one(rf"The index for {CORE_NAME} ({CHANGE}) over the past 12 months\.", whole, "repeated core annual statement")
    unadjusted = _one(re.escape("The " + CPI_NAME) + rf" ({CHANGE}) over the last 12 months to an index level of (\d+\.\d{{3}}) \(1982-84=100\)\. For the month, the index ({CHANGE}) prior to seasonal adjustment\.", whole, "unadjusted CPI-U level and monthly statement")
    if ([core[2], core[4]] != [measured.strftime("%B"), _offset(measured, -1).strftime("%B")]
            or [_change(core[1]), _change(core[3]), _change(annual[1]), _change(unadjusted[1]), Decimal(unadjusted[2]), _change(unadjusted[3])] !=
            [rows["core"][8], rows["core"][7], rows["core"][4], rows["all_items"][4], rows["all_items"][3], rows["all_items"][5]]):
        raise ValueError("The repeated CPI narrative conflicts with the summary table.")


def parse_cpi_pdf(document: CpiDocument, *, now: datetime) -> EconomicRelease:
    if (not 1 <= len(document.pages) <= MAX_PAGES or sum(map(len, document.pages)) > MAX_TEXT_CHARS
            or not re.fullmatch(r"[0-9a-f]{64}", document.sha256) or now.utcoffset() is None
            or document.retrieved_at.utcoffset() is None or document.retrieved_at > now):
        raise ValueError("The CPI snapshot lacks bounded text, a fingerprint or valid retrieval clock.")
    # The current BLS PDF places a drop-cap T on a separate line before 'he'.
    # Repair only this exact word layout; never concatenate split numeric text.
    pages = tuple(re.sub(r"(?m)^T[ \t]*\nhe\b", "The", page) for page in document.pages)
    whole, first = _compact(" ".join(pages)), _compact(pages[0])
    if re.search(r"\b(?:CORRECTED|CORRECTION|ERRATUM|WITHDRAWN|SUPERSEDED|REISSUED|REVISED RELEASE)\b", whole, re.I):
        raise ValueError("A corrected or qualified CPI release requires separate source review.")
    if len(re.findall("is embargoed until", whole, re.I)) != 1:
        raise ValueError("The CPI PDF has duplicate or missing publication identities.")
    published = _publication(first, now, document.retrieved_at)
    heading = _one(r"CONSUMER PRICE INDEX [–—-] ([A-Z]+) (20\d{2})", whole, "reference heading")
    if heading[0] not in first or len(re.findall(r"CONSUMER PRICE INDEX [–—-]", whole, re.I)) != 1:
        raise ValueError("The CPI reference heading is duplicated or misplaced.")
    measured = date(int(heading[2]), _month(heading[1].title()), 1)
    if _offset(measured, 1) > published.date():
        raise ValueError("The CPI reference month is not completed at publication.")
    rows, table_excerpt = _summary_table(pages, measured)
    annual_prior, excerpts = _narrative(first, measured, rows)
    _check_repeated_narrative(whole, measured, rows)
    history_excerpt = _annual_history(pages, measured, rows["all_items"], annual_prior["all_items"])
    readings = []
    for series in ("all_items", "core"):
        for basis in ("mom", "yoy"):
            monthly = basis == "mom"
            period = _offset(measured, -1).strftime("%B %Y")
            prior_value = rows[series][7] if monthly else annual_prior[series]
            prior_note = ("Prior month's seasonally adjusted monthly change, printed in this release's Table 1 and narrative."
                if monthly else "Prior month's unadjusted 12-month change, explicitly quoted in this release's narrative. " +
                ("Table 5 also corroborates the all-items CPI-U value." if series == "all_items" else "The prior core annual value is supported by the narrative, not the current-period Table 1 column."))
            readings.append(EconomicReading(id=f"cpi_{series}_{basis}", label="CPI-U · all items" if series == "all_items" else "CPI-U · all items less food and energy",
                value=float(rows[series][8 if monthly else 4]), change_basis=basis,
                seasonal_adjustment="seasonally_adjusted" if monthly else "not_seasonally_adjusted",
                prior_period=EconomicComparison(value=float(prior_value), period_label=period if monthly else "12 months ending " + period,
                    note=prior_note), source_excerpt=excerpts[series + "_" + basis] + " " + table_excerpt +
                    (" " + history_excerpt if not monthly and series == "all_items" else "")))
    return EconomicRelease(id=f"bls-cpi-{published.date()}-{document.sha256[:16]}", family="cpi",
        title=f"Consumer Price Index — {measured:%B %Y}", published_at=published.astimezone(timezone.utc),
        reference_period_label=measured.strftime("%B %Y"), reference_period_basis="reference_month", estimate_stage="monthly_release",
        is_latest_release=True, readings=readings, source_url=CPI_PDF_URL, retrieved_at=document.retrieved_at,
        source_updated_at=document.source_updated_at,
        vintage_note="Snapshot of the latest available official BLS CPI PDF when retrieved, not an immutable original release vintage or a complete revised time series. Prior comparisons are printed in this same release; no older feed entry is substituted.",
        notes=["The source URL is mutable and can later serve a newer release. Retrieval time and the PDF fingerprint identify this snapshot.",
            "PDF SHA-256: " + document.sha256,
            "Publication time comes from the explicit release embargo; HTTP Last-Modified and feed timestamps are different clocks.",
            "Only national CPI-U all-items and all-items-less-food-and-energy changes are covered. Monthly changes are seasonally adjusted; 12-month changes are unadjusted. CPI-W and chained C-CPI-U are different series.",
            "The printed reference month does not establish exact observation dates for every price. Year-over-year rates cover 12 months ending in that month.",
            "Seasonally adjusted series can be revised during annual reanalysis. Same-release prior readings are not prior estimates for the current month, and no revision amount is inferred.",
            "Table A contains graphics in this PDF; the parser uses extractable Table 1, Table 5 and the narrative. Published percentages are retained rather than recomputed from rounded index levels.",
            "No consensus forecasts, complete historical release archive or additional inflation series are supplied."])
