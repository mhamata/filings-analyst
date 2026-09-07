from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from fa import operations, pipeline


class _Connection:
    def __init__(self, rows=()):
        self.rows = rows
        self.closed = False

    def execute(self, _query, _params=None):
        if "fiscal_year_end" in _query:
            return SimpleNamespace(fetchone=lambda: ("1231",))
        return self.rows

    def close(self):
        self.closed = True


def _identities(ends, quarter_offset=0):
    # Explicit issuer identities supplied by this fixture, not inferred by production code.
    return {str(end): {"fiscal_year": end.year + (end.month + quarter_offset > 12),
        "fiscal_quarter": ((end.month - 1 + quarter_offset) % 12) // 3 + 1,
        "period_kind": "annual" if ((end.month - 1 + quarter_offset) % 12) // 3 == 3 else "quarter",
        "accessions": ["fixture"], "basis": "sec_own_period_focus"} for end in ends}


@pytest.fixture(autouse=True)
def _known_fixture_identities(monkeypatch):
    ends = [date(year, month, day) for year in (2024, 2025, 2026)
            for month, day in ((3, 31), (6, 30), (9, 30), (12, 31))]
    monkeypatch.setattr(pipeline.fiscal_identity, "load_identities", lambda *_args: _identities(ends))


def _fact(concept: str, value: float, end: date, accession: str, *, filed: date):
    return {
        "concept": concept,
        "val": value,
        "start_date": date(end.year, max(1, end.month - 2), 1),
        "end_date": end,
        "form": "10-Q",
        "filed": filed,
        "accession": accession,
        "primary_doc": f"{accession}.htm",
        "derived": False,
    }


def test_is_ingested_requires_a_usable_company_corpus(monkeypatch):
    connection = _Connection()
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)
    monkeypatch.setattr(
        pipeline.facts, "lookup_company", lambda _conn, _ticker: (320193, "Apple", "AAPL"))
    monkeypatch.setattr(
        pipeline, "company_readiness", lambda _conn, _cik: SimpleNamespace(ready=False))

    assert pipeline.is_ingested("aapl") is False
    assert connection.closed is True


def test_ingested_tickers_returns_ready_aliases(monkeypatch):
    connection = _Connection([("GOOG",), ("GOOGL",)])
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)

    assert pipeline.ingested_tickers() == ["GOOG", "GOOGL"]
    assert connection.closed is True


def test_overview_binds_each_metric_to_its_exact_filing(monkeypatch):
    connection = _Connection()
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)
    monkeypatch.setattr(
        pipeline.facts, "lookup_company", lambda _conn, _ticker: (1652044, "Alphabet", "GOOGL"))

    ends = [date(2025, 6, 30), date(2025, 9, 30), date(2025, 12, 31),
            date(2026, 3, 31), date(2026, 6, 30)]
    rows = {
        "revenue": [
            _fact("Revenues", value, end, f"rev-{index}", filed=date(2026, 7, 25))
            for index, (end, value) in enumerate(zip(ends, [80, 82, 84, 86, 100]))
        ],
        "net_income": [
            _fact("NetIncomeLoss", value, end, f"net-{index}", filed=date(2026, 7, 24))
            for index, (end, value) in enumerate(zip(ends, [20, 21, 22, 23, 30]))
        ],
        "eps_diluted": [
            _fact("EarningsPerShareDiluted", value, end, f"eps-{index}",
                  filed=date(2026, 7, 23))
            for index, (end, value) in enumerate(zip(ends, [1, 1.1, 1.2, 1.3, 2]))
        ],
        "gross_profit": [
            _fact("GrossProfit", value, end, f"gross-{index}", filed=date(2026, 7, 22))
            for index, (end, value) in enumerate(zip(ends, [40, 41, 42, 43, 60]))
        ],
        "cost_of_revenue": [],
    }
    monkeypatch.setattr(
        pipeline, "_series", lambda _conn, _cik, metric, _n=8: rows[metric])

    overview = pipeline.overview("goog")

    assert overview["ticker"] == "GOOG"
    assert overview["primary_ticker"] == "GOOGL"
    assert overview["revenue_yoy"] == 0.25
    assert overview["metric_provenance"]["revenue"]["accession"] == "rev-4"
    assert overview["metric_provenance"]["net_income"]["accession"] == "net-4"
    assert overview["metric_provenance"]["eps"]["accession"] == "eps-4"
    margin_source = overview["metric_provenance"]["gross_margin"]
    assert margin_source["derived"] is True
    assert margin_source["formula"] == "gross profit ÷ revenue"
    assert margin_source["accessions"] == ["gross-4", "rev-4"]
    assert margin_source["unit"] == "ratio"
    assert margin_source["sources"][0]["url"].startswith(
        "https://www.sec.gov/Archives/edgar/data/1652044/")
    assert connection.closed is True


def test_metric_series_resolves_ticker_aliases(monkeypatch):
    connection = _Connection()
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)
    monkeypatch.setattr(
        pipeline.facts, "lookup_company", lambda _conn, _ticker: (1652044, "Alphabet", "GOOGL"))
    monkeypatch.setattr(
        pipeline,
        "_series",
        lambda _conn, _cik, _metric, _n=8: [
            _fact("Revenues", 100_000_000_000, date(2026, 6, 30), "rev", filed=date(2026, 7, 25))
        ],
    )

    assert pipeline.metric_series("goog", "revenue") == [("Q2 2026", 100.0)]
    assert connection.closed is True


def _dashboard(monkeypatch, rows, year_end_month=12):
    monkeypatch.setattr(pipeline.db, "connect", _Connection)
    monkeypatch.setattr(pipeline.facts, "lookup_company", lambda _conn, _ticker: (320193, "Apple", "AAPL"))
    ends = {row["end_date"] for values in rows.values() for row in values}
    identities = _identities(ends, 12 - year_end_month) if year_end_month else {}
    monkeypatch.setattr(pipeline.fiscal_identity, "load_identities", lambda *_args: identities)
    monkeypatch.setattr(pipeline, "_series", lambda _conn, _cik, metric, _n=8: rows.get(metric, []))
    return pipeline.overview("AAPL")


def test_missing_headline_values_are_unavailable_instead_of_zero(monkeypatch):
    overview = _dashboard(monkeypatch, {})

    assert [overview[key] for key in ("revenue_b", "revenue_yoy", "net_income_b", "net_income_yoy", "eps", "eps_yoy", "gross_margin", "gross_margin_pp")] == [None] * 8


def test_overview_does_not_relabel_a_previous_quarter_eps_as_the_revenue_quarter(monkeypatch):
    overview = _dashboard(monkeypatch, {
        "revenue": [_fact("Revenues", 100, date(2026, 6, 30), "revenue", filed=date(2026, 7, 31))],
        "eps_diluted": [_fact("EarningsPerShareDiluted", 1.2, date(2026, 3, 31), "eps", filed=date(2026, 4, 30))],
    })

    assert (overview["eps"], overview["eps_yoy"], overview["metric_provenance"]["eps"]) == (None, None, None)


def test_growth_matches_the_prior_fiscal_quarter_even_when_intermediate_quarters_are_missing(monkeypatch):
    overview = _dashboard(monkeypatch, {"revenue": [
        _fact("Revenues", 80, date(2025, 6, 28), "prior", filed=date(2025, 7, 31)),
        _fact("Revenues", 100, date(2026, 6, 27), "latest", filed=date(2026, 7, 31)),
    ]}, year_end_month=9)

    assert (overview["period"], overview["revenue_yoy"], overview["metric_provenance"]["revenue_yoy"]["period"],
            [source["period_end"] for source in overview["metric_provenance"]["revenue_yoy"]["sources"]]) == (
        "Q3 2026", 0.25, "Q3 2026", ["2026-06-27", "2025-06-28"])


def test_five_observations_do_not_imply_a_valid_year_over_year_comparison(monkeypatch):
    ends = [date(2024, 6, 30), date(2024, 9, 30), date(2024, 12, 31), date(2026, 3, 31), date(2026, 6, 30)]
    overview = _dashboard(monkeypatch, {"revenue": [
        _fact("Revenues", index + 100, end, f"filing-{index}", filed=date(2026, 7, 31))
        for index, end in enumerate(ends)]})

    assert overview["revenue_yoy"] is None


def test_growth_uses_the_shared_engine_convention_for_an_improving_loss(monkeypatch):
    overview = _dashboard(monkeypatch, {"net_income": [
        _fact("NetIncomeLoss", -100, date(2025, 6, 30), "prior", filed=date(2025, 7, 31)),
        _fact("NetIncomeLoss", -50, date(2026, 6, 30), "latest", filed=date(2026, 7, 31)),
    ]})

    assert overview["net_income_yoy"] == 0.5


def test_growth_is_unavailable_when_the_prior_value_is_zero(monkeypatch):
    overview = _dashboard(monkeypatch, {"revenue": [
        _fact("Revenues", 0, date(2025, 6, 30), "prior", filed=date(2025, 7, 31)),
        _fact("Revenues", 100, date(2026, 6, 30), "latest", filed=date(2026, 7, 31)),
    ]})

    assert overview["revenue_yoy"] is None


def test_gross_margin_compares_against_a_real_zero_margin(monkeypatch):
    ends = [date(2025, 6, 30), date(2026, 6, 30)]
    overview = _dashboard(monkeypatch, {
        "revenue": [_fact("Revenues", 100, end, f"revenue-{index}", filed=date(2026, 7, 31)) for index, end in enumerate(ends)],
        "gross_profit": [_fact("GrossProfit", value, end, f"gross-{index}", filed=date(2026, 7, 31)) for index, (end, value) in enumerate(zip(ends, [0, 20]))],
    })

    assert (overview["gross_margin"], overview["gross_margin_pp"], overview["metric_provenance"]["gross_margin_pp"]["unit"]) == (0.2, 20.0, "pp")


def test_gross_margin_uses_costs_for_a_period_missing_a_gross_profit_fact(monkeypatch):
    ends = [date(2025, 6, 30), date(2026, 6, 30)]
    overview = _dashboard(monkeypatch, {
        "revenue": [_fact("Revenues", 100, end, f"revenue-{index}", filed=date(2026, 7, 31)) for index, end in enumerate(ends)],
        "gross_profit": [_fact("GrossProfit", 10, ends[0], "gross-prior", filed=date(2025, 7, 31))],
        "cost_of_revenue": [_fact("CostOfRevenue", 80, ends[1], "cost-now", filed=date(2026, 7, 31))],
    })

    assert overview["gross_margin"] == 0.2


def test_unknown_fiscal_calendars_use_exact_dates_without_guessing_growth(monkeypatch):
    overview = _dashboard(monkeypatch, {"revenue": [
        _fact("Revenues", 100, date(2026, 6, 30), "latest", filed=date(2026, 7, 31)),
    ]}, year_end_month=None)

    assert (overview["period"], overview["revenue_yoy"]) == ("Quarter ended 2026-06-30", None)


def test_console_series_uses_the_statement_engines_safe_non_additive_period_selection(monkeypatch):
    quarter = {**_fact("EarningsPerShareDiluted", 2, date(2026, 3, 31), "quarter", filed=date(2026, 4, 30)), "unit": "USD/shares"}
    half = {**_fact("EarningsPerShareDiluted", 5, date(2026, 6, 30), "half", filed=date(2026, 7, 31)), "unit": "USD/shares", "start_date": date(2026, 1, 1)}
    monkeypatch.setattr(pipeline.statements, "fetch_rows", lambda _conn, _cik, _concepts: [quarter, half])

    assert [row["val"] for row in pipeline._series(None, 320193, "eps_diluted")] == [2]


def test_filing_freshness_uses_form_specific_targets():
    accepted = datetime(2026, 8, 20, 12, tzinfo=timezone.utc)

    assert operations.filing_freshness(
        "8-K", accepted, accepted + timedelta(minutes=45)
    ) == (
        "within_target",
        "Indexed 45m after SEC acceptance · met 1h target",
    )
    assert operations.filing_freshness(
        "10-Q", accepted, accepted + timedelta(hours=25)
    ) == (
        "breached",
        "Indexed 1.0d after SEC acceptance · missed 24h target",
    )


def test_filing_freshness_never_guesses_missing_or_negative_timestamps():
    accepted = datetime(2026, 8, 20, 12, tzinfo=timezone.utc)
    unmeasured = ("unmeasured", "SEC acceptance-to-index time unmeasured")

    assert operations.filing_freshness("8-K", None, accepted) == unmeasured
    assert operations.filing_freshness(
        "8-K", accepted, accepted - timedelta(minutes=1)
    ) == unmeasured


@pytest.mark.parametrize("fiscal_year", [2026, 2027])
def test_console_uses_the_exact_issuer_year_without_a_year_end_month_guess(monkeypatch, fiscal_year):
    end = date(2026, 8, 2)
    row = _fact("Revenues", 100, end, "filing", filed=date(2026, 9, 3))
    monkeypatch.setattr(pipeline.db, "connect", _Connection)
    monkeypatch.setattr(pipeline.facts, "lookup_company", lambda *_: (1397187, "Issuer", "LULU"))
    monkeypatch.setattr(pipeline, "_series", lambda _conn, _cik, metric, _n=8: [row] if metric == "revenue" else [])
    identities = {str(end): {"fiscal_year": fiscal_year, "fiscal_quarter": 2, "period_kind": "quarter"}}
    monkeypatch.setattr(pipeline.fiscal_identity, "load_identities", lambda *_: identities)

    overview = pipeline.overview("LULU")

    assert (overview["period"], overview["metric_provenance"]["revenue"]["period"], pipeline.metric_series("LULU", "revenue")[0][0]) == (f"Q2 {fiscal_year}",) * 3


def test_a_missing_prior_identity_withholds_yoy_even_when_both_values_exist(monkeypatch):
    current = _fact("Revenues", 100, date(2026, 6, 30), "current", filed=date(2026, 7, 31))
    prior = _fact("Revenues", 80, date(2025, 6, 30), "prior", filed=date(2025, 7, 31))
    assert pipeline._year_ago_row([prior, current], current, _identities([current["end_date"]])) is None
