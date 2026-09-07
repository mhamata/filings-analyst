"""Reader-visible fixtures for disclosure comparisons; never a live fallback."""


def disclosure_text(period: str, ticker: str | None = None) -> str:
    if ticker is not None:
        return _company_disclosure_text(period, ticker)
    annual = period in {"2024", "2025"}
    year = int(period[:4])
    month_day = "December 31" if annual else "March 31" if period.endswith("Q1") else "June 30"
    duration = "Year Ended" if annual else "Three Months Ended"
    return f"""SYNTHETIC DISCLOSURE HISTORY

These invented lines demonstrate the interface and are not the issuer's actual segments or operating metrics.

Example net sales by segment
(USD in millions)
Metric | {duration} {month_day}, {year} | {duration} {month_day}, {year - 1}
Example platform | 120 | 100
Example services | 80 | 60
Total net sales | 200 | 160

This separate operating-metric table uses its own units and point-in-time basis.

Example key performance indicators
Metric | As of {month_day}, {year} | As of {month_day}, {year - 1}
Funded customers (millions) | 2.4 | 2.0
Example subscribers (millions) | 0 | 0.1
Retention (percentage) | — | 95%

Funded customers | We define this synthetic metric as example accounts with a positive balance at the stated period end.
Retention | This synthetic table leaves the current cell blank. A blank does not establish that disclosure was discontinued.
"""


# Runtime examples share the existing Reader identities. Only their source text
# varies by company; the no-ticker fixture above remains a parser regression case.
_SEGMENTS = {
    "AAPL": ("Revenue by product group", (("Products", 750), ("Services", 250))),
    "MSFT": ("Revenue by segment", (("Productivity and Business Processes", 430), ("Intelligent Cloud", 377), ("More Personal Computing", 193))),
    "NVDA": ("Revenue by market platform", (("Data Center", 870), ("Gaming", 74), ("Professional Visualization", 12), ("Automotive", 13), ("OEM and Other", 31))),
    "GOOGL": ("Revenue by business group", (("Google Services", 863), ("Google Cloud", 135), ("Other Bets", 2))),
    "AMZN": ("Revenue by segment", (("North America", 606), ("International", 227), ("AWS", 167))),
    "META": ("Revenue by segment", (("Family of Apps", 992), ("Reality Labs", 8))),
    "TSLA": ("Revenue by business category", (("Automotive sales", 750), ("Automotive regulatory credits", 24), ("Energy generation and storage", 118), ("Services and other", 108))),
    "F": ("Revenue by segment", (("Ford Blue", 556), ("Ford Model e", 27), ("Ford Pro", 350), ("Ford Credit", 67))),
    "MU": ("Revenue by business unit", (("Compute and Networking", 524), ("Mobile", 191), ("Embedded", 126), ("Storage", 159))),
    "HOOD": ("Net revenues by business category", (("Transaction-based revenues", 588), ("Net interest revenues", 312), ("Other revenues", 100))),
    "NFLX": ("Revenue by geographic region", (("UCAN", 437), ("EMEA", 316), ("LATAM", 117), ("APAC", 130))),
}

# Each row has explicit printed units and a period basis. Revenue subsets use
# the shared sample books; operating counts are independent fictional inputs.
_KPIS = {
    "AAPL": (("Services gross margin (percentage)", "duration", "percent", "73.5"),
             ("Products gross margin (percentage)", "duration", "products_margin", "0"),
             ("Active installed base (billions of units)", "annual", "count", "2.35")),
    "MSFT": (("Microsoft Cloud revenue (USD millions)", "duration", "revenue", "0.55"),
             ("Azure and other cloud growth (percentage)", "duration", "percent", "31"),
             ("Commercial remaining performance obligation (USD millions)", "instant", "count", "260000")),
    "NVDA": (("Data Center revenue (USD millions)", "duration", "revenue", "0.87"),
             ("Gross margin (percentage)", "duration", "gross_margin", "0")),
    "GOOGL": (("Google Cloud revenue (USD millions)", "duration", "revenue", "0.135"),
              ("YouTube ads revenue (USD millions)", "duration", "revenue", "0.10"),
              ("Google Cloud operating margin (percentage)", "duration", "percent", "12")),
    "AMZN": (("Amazon Web Services operating margin (percentage)", "duration", "percent", "36"),
             ("Third-party seller services revenue (USD millions)", "duration", "revenue", "0.23"),
             ("Advertising services revenue (USD millions)", "duration", "revenue", "0.08")),
    "META": (("Family daily active users (billions)", "instant", "count", "3.29"),
             ("Ad impressions growth (percentage)", "duration", "percent", "8"),
             ("Average price per ad growth (percentage)", "duration", "percent", "10")),
    "TSLA": (("Vehicle deliveries (thousands)", "duration", "count", "462"),
             ("Vehicle production (thousands of units)", "duration", "count", "470"),
             ("Energy storage deployed (GWh)", "duration", "count", "9.4"),
             ("Supercharger stalls (thousands)", "instant", "count", "62")),
    "F": (("Wholesale units (thousands)", "duration", "count", "1080"),
          ("Ford Credit earnings before taxes (USD millions)", "duration", "count", "380"),
          ("Ford Pro revenue (USD millions)", "duration", "revenue", "0.35")),
    "MU": (("HBM revenue (USD millions)", "duration", "revenue", "0.125"),
           ("DRAM share of revenue (percentage)", "duration", "percent", "71")),
    "HOOD": (("Funded customers (millions)", "instant", "count", "25.6"),
             ("Assets under custody (USD millions)", "instant", "count", "190000"),
             ("Gold subscribers (millions)", "instant", "count", "3.2"),
             ("Net deposits (USD millions)", "duration", "count", "12500")),
    "NFLX": (("Operating margin (percentage)", "duration", "operating_margin", "0"),
             ("Average paid memberships (millions)", "duration", "discontinued", "278"),
             ("Average revenue per membership (in dollars)", "duration", "discontinued", "11.6")),
}


def _period_books(books: list[dict], year: int, quarter: int | None) -> list[dict]:
    selected = [book for book in books if book["end"].year == year and (quarter is None or (book["end"].month + 2) // 3 == quarter)]
    if len(selected) != (4 if quarter is None else 1):
        raise ValueError("The synthetic book does not supply this complete reporting period.")
    return selected


def _number(value) -> str:
    return format(value, ".6f").rstrip("0").rstrip(".")


def _table(title: str, headers: list[str], rows: list[tuple[str, list[str]]], context: str = "") -> str:
    # Put the table's short heading next to its columns so the source reader
    # selects it as the title while retaining the full unit context above it.
    return "\n".join([context, title, "Metric | " + " | ".join(headers)] + [label + " | " + " | ".join(values) for label, values in rows])


def _company_disclosure_text(period: str, ticker: str) -> str:
    from decimal import Decimal
    import re
    from fa import demo_data, demo_financials
    if ticker not in _SEGMENTS or ticker not in demo_data.COMPANIES:
        raise LookupError(f"No synthetic disclosure example is available for {ticker}.")
    match = re.fullmatch(r"(20\d{2})(?:-Q([1-4]))?", period)
    if not match:
        raise ValueError("The synthetic disclosure period is not recognized.")
    year, quarter = int(match[1]), int(match[2]) if match[2] else None
    books = demo_financials.quarterly_books(ticker)
    years = [year, year - 1]
    # A third printed comparative column preserves the last supplied fictional
    # membership reading without guessing a value after the stated stop date.
    metric_years = years + [2024] if ticker == "NFLX" and quarter and year == 2026 else years
    def dated(target_year, instant=False):
        selected = _period_books(books, target_year, quarter)
        end = selected[-1]["end"].strftime("%B %d, %Y").replace(" 0", " ")
        return ("As of " if instant else "Year Ended " if quarter is None else "Three Months Ended ") + end
    def total(target_year, key):
        return sum(book["values"][key] for book in _period_books(books, target_year, quarter))
    revenues = [total(target_year, "revenue") for target_year in years]
    title, categories = _SEGMENTS[ticker]
    allocated = [[] for _ in categories]
    for revenue in revenues:
        used = Decimal(0)
        for index, (_label, weight) in enumerate(categories):
            value = (revenue * weight / 1000).quantize(Decimal(1)) if index < len(categories) - 1 else revenue - used
            used += value
            allocated[index].append(_number(value / 1_000_000))
    segment_rows = [(label, values) for (label, _weight), values in zip(categories, allocated)]
    segment_rows.append(("Total revenues", [_number(value / 1_000_000) for value in revenues]))
    sections = ["SYNTHETIC DISCLOSURE HISTORY", f"Fictional disclosure examples for {demo_data.COMPANIES[ticker].name}.",
        "All amounts, reporting dates, definitions and classifications here are invented; they are not actual company results or a representation of the issuer's fiscal calendar.",
        "These illustrative revenue categories allocate the same synthetic calendar-period revenue used in Financials. The weights are fictional and do not represent a company's disclosed revenue mix.",
        _table("Example segment / revenue-category table · " + title, [dated(target_year) for target_year in years], segment_rows,
            "USD in millions. These illustrative business categories are not a claim about actual reportable segments.")]
    for basis in ("duration", "instant", "annual"):
        selected_rows = [row for row in _KPIS[ticker] if row[1] == basis]
        if not selected_rows:
            continue
        if basis == "annual" and quarter is not None:
            sections.append("The active installed-base example is supplied only in annual synthetic tables; no quarterly value is provided or interpolated.")
            continue
        rows = []
        definitions = []
        for label, _basis, kind, base in selected_rows:
            readings = []
            for target_year in metric_years:
                amount = Decimal(base)
                if kind == "discontinued" and target_year >= 2025:
                    readings.append("—")
                    continue
                if kind == "revenue":
                    amount = (total(target_year, "revenue") * amount).quantize(Decimal(1)) / 1_000_000
                elif kind in {"gross_margin", "operating_margin", "products_margin"}:
                    key = "gross_profit" if kind == "gross_margin" else "operating_income"
                    if kind == "products_margin":
                        key = "gross_profit"
                    amount = total(target_year, key) / total(target_year, "revenue") * 100
                    if kind == "products_margin":
                        amount = (amount - Decimal(".25") * Decimal("73.5")) / Decimal(".75")
                elif kind not in {"percent"}:
                    amount *= Decimal({2021: ".72", 2022: ".78", 2023: ".84", 2024: ".90", 2025: ".96", 2026: "1"}[target_year])
                    if basis == "duration" and quarter is None and kind == "count":
                        amount *= 4
                readings.append(_number(amount) + ("%" if kind in {"percent", "gross_margin", "operating_margin", "products_margin"} else ""))
            rows.append((label, readings))
            definition = ("In this fictional example, reporting of this membership metric stopped from January 1, 2025; a dash thereafter means explicitly discontinued in this sample, not zero." if kind == "discontinued" else
                "This is an invented operating-metric input with the unit and period basis printed in this table. It is not an actual issuer definition or reported figure.")
            definitions.append(label + " | " + definition)
        context = "Every unit is printed on its own row. These fictional operating metrics have a separate basis from the revenue table."
        basis_title = {"duration": "period measures", "instant": "period-end balances", "annual": "annual-only disclosure"}[basis]
        sections.append(_table("Example key performance indicators · " + basis_title,
            [dated(target_year, basis in {"instant", "annual"}) for target_year in metric_years], rows, context))
        sections.extend(definitions)
    return "\n\n".join(sections) + "\n"
