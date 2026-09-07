"""Symbol search ranks the way a terminal does."""
from fa.symbols import rank_symbols, top_is_confident

DIRECTORY = {
    "NVDA": {"name": "NVIDIA CORP"},
    "AAPL": {"name": "Apple Inc."},
    "APP": {"name": "AppLovin Corp"},
    "APPS": {"name": "Digital Turbine, Inc."},
    "APLE": {"name": "Apple Hospitality REIT, Inc."},
    "BMI": {"name": "Badger Meter Inc"},
    "T": {"name": "AT&T Inc."},
    "MSFT": {"name": "Microsoft Corp"},
}
INGESTED = {"NVDA", "AAPL", "MSFT"}


def test_exact_ticker_outranks_everything():
    matches = rank_symbols("APP", DIRECTORY, INGESTED)
    assert matches[0]["ticker"] == "APP"
    assert top_is_confident(matches)


def test_ticker_prefix_beats_name_matches():
    matches = rank_symbols("AP", DIRECTORY, INGESTED)
    tickers = [m["ticker"] for m in matches]
    assert tickers.index("APP") < tickers.index("APLE")
    assert all(t != "BMI" for t in tickers)  # no fuzzy scatter


def test_company_name_finds_the_ticker():
    matches = rank_symbols("apple", DIRECTORY, INGESTED)
    assert matches[0]["ticker"] == "AAPL"  # ingested boost beats the REIT


def test_enter_jumps_on_exact_but_not_on_ambiguity():
    assert top_is_confident(rank_symbols("NVDA", DIRECTORY, INGESTED))
    assert not top_is_confident(rank_symbols("AP", DIRECTORY, INGESTED))


def test_single_match_is_confident():
    assert top_is_confident(rank_symbols("badger", DIRECTORY, INGESTED))


def test_ingested_companies_rank_above_equal_matches():
    matches = rank_symbols("micro", DIRECTORY, INGESTED)
    assert matches[0]["ticker"] == "MSFT"
    assert matches[0]["ingested"] is True


def test_empty_and_garbage_queries_return_nothing():
    assert rank_symbols("", DIRECTORY, INGESTED) == []
    assert rank_symbols("ZZZZZZ", DIRECTORY, INGESTED) == []
    assert not top_is_confident([])
