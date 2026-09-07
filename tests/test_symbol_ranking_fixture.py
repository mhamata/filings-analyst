"""The symbol-ranking fixture shared with the React app (web/tests/rank.test.ts).

Both implementations must produce these exact orders and scores; the fixture
is generated from fa/symbols.py, so changing the scoring means regenerating it
and watching the TypeScript port fail until it matches.
"""
import json
from pathlib import Path

from fa.symbols import rank_symbols, top_is_confident

FIXTURE = Path(__file__).parent / "fixtures" / "symbol_ranking.json"


def test_python_ranking_matches_the_shared_fixture():
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    directory = {ticker: {"name": name} for ticker, name in fixture["directory"]}
    ingested = set(fixture["ingested"])
    for case in fixture["cases"]:
        matches = rank_symbols(case["query"], directory, ingested)
        assert [m["ticker"] for m in matches] == case["tickers"], case["query"]
        assert [m["score"] for m in matches] == case["scores"], case["query"]
        assert top_is_confident(matches) is case["confident"], case["query"]
