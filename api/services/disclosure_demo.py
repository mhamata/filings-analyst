"""Reader-visible fixtures for disclosure comparisons; never a live fallback."""


def disclosure_text(period: str) -> str:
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
