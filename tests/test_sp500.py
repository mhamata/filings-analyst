from types import SimpleNamespace

import pytest

from fa import sp500


def test_resolves_dot_share_class_symbols_to_sec_dash_symbols(monkeypatch):
    membership = [{"symbol": "BRK.B", "name": "Berkshire Hathaway"}]
    membership.extend(
        {"symbol": f"TICK{index}", "name": f"Company {index}"}
        for index in range(499)
    )
    monkeypatch.setattr(
        sp500,
        "current_membership",
        lambda **_: membership,
    )
    ticker_map = {"BRK-B": {"cik": 1067983, "name": "Berkshire Hathaway Inc."}}
    ticker_map.update({
        f"TICK{index}": {"cik": index + 200000, "name": f"Company {index}"}
        for index in range(499)
    })
    client = SimpleNamespace(ticker_map=lambda: ticker_map)

    members = sp500.resolve_current_members(client=client)

    assert len(members) == 500
    assert members[0].sec_ticker == "BRK-B"
    assert members[0].cik == 1067983


def test_rejects_a_membership_source_that_is_not_500_rows(monkeypatch):
    monkeypatch.setattr(
        sp500,
        "current_membership",
        lambda **_: [{"symbol": "AAPL", "name": "Apple"}],
    )
    client = SimpleNamespace(ticker_map=lambda: {
        "AAPL": {"cik": 320193, "name": "Apple Inc."},
    })

    with pytest.raises(ValueError, match="expected 500"):
        sp500.resolve_current_members(client=client)
