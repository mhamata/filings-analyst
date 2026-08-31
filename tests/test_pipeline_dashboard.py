from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from fa import operations, pipeline


class _Connection:
    def __init__(self, rows=()):
        self.rows = rows
        self.closed = False

    def execute(self, _query, _params=None):
        return self.rows

    def close(self):
        self.closed = True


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
