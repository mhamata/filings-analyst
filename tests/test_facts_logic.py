"""The fy/fp gotchas, tested without a database (fa.facts pure functions)."""
from datetime import date

import pytest

from fa import facts

from fa.facts import METRICS, derive_q4, pick_canonical


@pytest.mark.parametrize("metric", ["eps_basic", "eps_diluted", "shares_diluted"])
def test_metric_lookup_never_derives_non_additive_q4_values(monkeypatch, metric):
    concept = METRICS[metric][0]
    quarters = [row(date(2025, 3, 31), 10, date(2025, 1, 1), concept=concept),
                row(date(2025, 6, 30), 11, date(2025, 4, 1), concept=concept),
                row(date(2025, 9, 30), 12, date(2025, 7, 1), concept=concept)]
    annuals = [row(date(2025, 12, 31), 11, date(2025, 1, 1), concept=concept)]
    # 2026-10-15 (S4.9): get_metric passes a per-lookup ``memo`` keyword to
    # _fetch (one 8-K admission read per lookup); the fake accepts it.
    monkeypatch.setattr(facts, "_fetch", lambda _conn, _cik, _concepts, _unit, period, _before, **_kwargs:
                        quarters if period == "quarter" else annuals)

    assert [result["end_date"] for result in facts.get_metric(None, 1, metric, n=8)] == [
        date(2025, 9, 30), date(2025, 6, 30), date(2025, 3, 31)]


def row(end, val=100.0, start=None, frame=None, filed=None, concept="Revenues"):
    return {"concept": concept, "val": val, "start_date": start,
            "end_date": end, "frame": frame, "filed": filed, "form": "10-Q",
            "accession": "acc"}


def test_bank_net_revenues_count_as_revenue_without_outranking_standard_tags():
    """Banks (GS) tag total revenue as RevenuesNetOfInterestExpense; it must
    resolve as revenue but lose to a standard concept for the same period."""
    concepts = METRICS["revenue"]
    assert concepts[-1] == "RevenuesNetOfInterestExpense"
    standard = row(date(2026, 6, 30), val=90.0, frame="CY2026Q2")
    bank = row(date(2026, 6, 30), val=94.0, frame="CY2026Q2",
               concept="RevenuesNetOfInterestExpense")
    assert pick_canonical([bank, standard], concepts)[0]["concept"] == "Revenues"


def test_framed_occurrence_beats_a_later_filed_comparative():
    original = row(date(2026, 6, 27), val=94.0, frame="CY2026Q2", filed=date(2026, 7, 31))
    comparative = row(date(2026, 6, 27), val=94.0, frame=None, filed=date(2026, 10, 30))
    picked = pick_canonical([comparative, original])
    assert len(picked) == 1
    assert picked[0]["frame"] == "CY2026Q2"


def test_without_a_frame_the_most_recently_filed_wins():
    early = row(date(2026, 6, 27), val=93.9, filed=date(2026, 7, 31))
    restated = row(date(2026, 6, 27), val=94.1, filed=date(2026, 10, 30))
    picked = pick_canonical([early, restated])
    assert picked[0]["val"] == 94.1


def test_distinct_period_ends_all_survive_newest_first():
    picked = pick_canonical([row(date(2026, 3, 28)), row(date(2026, 6, 27)),
                             row(date(2025, 12, 27))])
    assert [r["end_date"] for r in picked] == [
        date(2026, 6, 27), date(2026, 3, 28), date(2025, 12, 27)]


def test_q4_is_full_year_minus_the_three_quarters_inside_it():
    annual = row(date(2025, 9, 27), val=400.0, start=date(2024, 9, 29))
    quarters = [
        row(date(2024, 12, 28), val=120.0, start=date(2024, 9, 29)),
        row(date(2025, 3, 29), val=95.0, start=date(2024, 12, 29)),
        row(date(2025, 6, 28), val=90.0, start=date(2025, 3, 30)),
    ]
    q4 = derive_q4(annual, quarters)
    assert q4 is not None
    assert q4["val"] == 95.0
    assert q4["end_date"] == date(2025, 9, 27)
    assert q4["start_date"] == date(2025, 6, 29)
    assert q4["derived"] is True


def test_q4_is_not_derived_when_a_quarter_is_missing():
    annual = row(date(2025, 9, 27), val=400.0, start=date(2024, 9, 29))
    only_two = [
        row(date(2024, 12, 28), val=120.0, start=date(2024, 9, 29)),
        row(date(2025, 3, 29), val=95.0, start=date(2024, 12, 29)),
    ]
    assert derive_q4(annual, only_two) is None


def test_quarters_from_another_fiscal_year_do_not_leak_into_q4():
    annual = row(date(2025, 9, 27), val=400.0, start=date(2024, 9, 29))
    quarters = [
        row(date(2024, 6, 29), val=80.0, start=date(2024, 3, 31)),   # prior FY
        row(date(2024, 12, 28), val=120.0, start=date(2024, 9, 29)),
        row(date(2025, 3, 29), val=95.0, start=date(2024, 12, 29)),
        row(date(2025, 6, 28), val=90.0, start=date(2025, 3, 30)),
    ]
    q4 = derive_q4(annual, quarters)
    assert q4 is not None
    assert q4["val"] == 95.0  # the prior-FY quarter was excluded
