"""Alert rule validation, matching, explanations and revision detection."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from fa.alerts import rules
from fa.alerts.rules import FactRow, FilingRow, Rule

T0 = datetime(2026, 10, 15, 12, 0, tzinfo=timezone.utc)


def rule(kind: str, params: dict | None = None, **overrides) -> Rule:
    values = dict(rule_id="11111111-1111-1111-1111-111111111111", owner_id="o", ticker="WABC", cik=311094,
                  kind=kind, params=rules.normalize_params(kind, params or {}),
                  effective_from=T0 - timedelta(days=1))
    values.update(overrides)
    return Rule(**values)


def filing(form: str = "8-K", items: tuple[str, ...] = ("2.02", "9.01"), **overrides) -> FilingRow:
    values = dict(accession="0001171843-26-006660", cik=311094, form=form, items=items, accepted_at=T0,
                  discovered_at=T0 + timedelta(seconds=40), ciks=(311094,), seq=1)
    values.update(overrides)
    return FilingRow(**values)


def test_filing_rules_default_to_periodic_reports():
    assert rules.normalize_params("filing", {}) == {"forms": ["10-K", "10-Q"], "include_amendments": True}


def test_unknown_kinds_are_rejected():
    with pytest.raises(rules.RuleError):
        rules.normalize_params("estimate_revision", {})


def test_unknown_parameters_are_rejected():
    with pytest.raises(rules.RuleError):
        rules.normalize_params("8k_items", {"items": ["2.02"], "keyword": "x"})


def test_item_rules_need_real_item_numbers():
    with pytest.raises(rules.RuleError):
        rules.normalize_params("8k_items", {"items": ["2.2"]})


def test_tickers_are_normalised():
    assert rules.normalize_ticker(" brk.b ") == "BRK.B"


def test_an_8k_item_rule_matches_intersecting_items():
    matched = rules.match_filing(rule("8k_items", {"items": ["5.02", "2.02"]}), filing())
    assert matched["items_matched"] == ["2.02"]


def test_an_8k_item_rule_ignores_other_items():
    assert rules.match_filing(rule("8k_items", {"items": ["5.02"]}), filing()) is None


def test_an_8k_item_rule_matches_an_amendment():
    assert rules.match_filing(rule("8k_items", {"items": ["2.02"]}), filing(form="8-K/A")) is not None


def test_a_filing_rule_matches_its_forms_only():
    watched = rule("filing", {"forms": ["10-Q"]})
    assert (rules.match_filing(watched, filing(form="10-Q", items=())) is not None,
            rules.match_filing(watched, filing(form="8-K")) is None) == (True, True)


def test_a_filing_rule_can_skip_amendments():
    watched = rule("filing", {"forms": ["10-K"], "include_amendments": False})
    assert rules.match_filing(watched, filing(form="10-K/A", items=())) is None


def test_another_companys_filing_never_matches():
    assert rules.match_filing(rule("filing", {"forms": ["8-K"]}), filing(cik=1, ciks=(1,))) is None


def test_a_co_registrant_filing_matches_each_filer():
    matched = rules.match_filing(rule("filing", {"forms": ["8-K"]}), filing(cik=1, ciks=(1, 311094)))
    assert matched is not None


def test_filings_accepted_before_the_rule_took_effect_never_match():
    late = rule("filing", {"forms": ["8-K"]}, effective_from=T0 + timedelta(hours=1))
    assert rules.match_filing(late, filing()) is None


def test_a_paused_rule_never_matches():
    assert rules.match_filing(rule("filing", {"forms": ["8-K"]}, status="paused"), filing()) is None


def test_guidance_disclosure_matches_results_and_fd_items():
    matched = rules.match_filing(rule("guidance_disclosure"), filing(items=("7.01",)))
    assert matched["not_checked"] == rules.GUIDANCE_NOT_COMPARED


def test_guidance_disclosure_ignores_other_8ks():
    assert rules.match_filing(rule("guidance_disclosure"), filing(items=("5.02",))) is None


def test_an_event_explains_rule_filing_match_and_check():
    watched = rule("8k_items", {"items": ["2.02"]})
    event = rules.filing_event(watched, filing(), rules.match_filing(watched, filing()), checked_at=T0)
    assert set(event.explanation) == {"rule", "filing", "matched", "checked", "checked_at"}


def test_an_event_carries_the_acceptance_time_and_link():
    watched = rule("8k_items", {"items": ["2.02"]})
    event = rules.filing_event(watched, filing(), rules.match_filing(watched, filing()), checked_at=T0)
    assert (event.explanation["filing"]["accepted_at"], event.source_url) == (
        "2026-10-15T12:00:00Z",
        "https://www.sec.gov/Archives/edgar/data/311094/000117184326006660/0001171843-26-006660-index.htm")


def test_an_event_title_is_plain_text_naming_the_item():
    watched = rule("8k_items", {"items": ["2.02"]})
    event = rules.filing_event(watched, filing(), rules.match_filing(watched, filing()), checked_at=T0)
    assert event.title == "WABC 8-K: Item 2.02 Results of Operations and Financial Condition"


def test_a_guidance_event_says_the_guidance_was_not_compared():
    watched = rule("guidance_disclosure")
    event = rules.filing_event(watched, filing(), rules.match_filing(watched, filing()), checked_at=T0)
    assert rules.GUIDANCE_NOT_COMPARED in event.body


def test_the_dedupe_key_is_the_accession():
    watched = rule("8k_items", {"items": ["2.02"]})
    event = rules.filing_event(watched, filing(), rules.match_filing(watched, filing()), checked_at=T0)
    assert event.dedupe_key == "filing:0001171843-26-006660"


def fact(val: str, accession: str, filed: date, form: str = "10-K", concept: str = "Revenues",
         start: date | None = date(2022, 1, 1), end: date = date(2022, 12, 31)) -> FactRow:
    return FactRow(concept=concept, unit="USD", start_date=start, end_date=end, val=Decimal(val),
                   accession=accession, form=form, filed=filed)


def test_a_later_different_value_is_a_revision():
    found = rules.find_revisions([fact("16952000000", "B", date(2024, 4, 1), form="8-K")],
                                 [fact("20175000000", "A", date(2023, 2, 1))])
    assert [(r.previous.val, r.revised.val) for r in found] == [(Decimal("20175000000"), Decimal("16952000000"))]


def test_an_unchanged_value_is_not_a_revision():
    assert rules.find_revisions([fact("5", "B", date(2024, 2, 1))], [fact("5", "A", date(2023, 2, 1))]) == []


def test_the_comparison_is_with_the_latest_earlier_filing():
    found = rules.find_revisions([fact("7", "C", date(2025, 2, 1))],
                                 [fact("5", "A", date(2023, 2, 1)), fact("6", "B", date(2024, 2, 1))])
    assert found[0].previous.accession == "B"


def test_a_later_filing_is_never_the_previous_value():
    assert rules.find_revisions([fact("7", "B", date(2024, 2, 1))], [fact("5", "C", date(2025, 2, 1))]) == []


def test_a_new_period_is_not_a_revision():
    assert rules.find_revisions([fact("7", "B", date(2024, 2, 1), end=date(2023, 12, 31))],
                                [fact("5", "A", date(2023, 2, 1))]) == []


def test_numerically_equal_values_with_different_scale_text_are_equal():
    assert rules.find_revisions([fact("5.0", "B", date(2024, 2, 1))], [fact("5", "A", date(2023, 2, 1))]) == []


def test_a_revision_event_gives_both_values_and_accessions_without_percentages():
    revision = rules.find_revisions([fact("16952000000", "B", date(2024, 4, 1), form="8-K")],
                                    [fact("20175000000", "A", date(2023, 2, 1))])
    event = rules.revision_event(rule("figure_revised"), "B", "8-K", date(2024, 4, 1), revision, checked_at=T0)
    shown = event.explanation["matched"]["revisions"][0]
    assert ((shown["previous"]["value"], shown["previous"]["accession"]),
            (shown["revised"]["value"], shown["revised"]["accession"]), "%" in event.body) == (
        ("20175000000", "A"), ("16952000000", "B"), False)


def test_figure_rules_accept_a_concept_list():
    assert rules.normalize_params("figure_revised", {"concepts": ["Revenues", "Assets"]}) == {
        "concepts": ["Assets", "Revenues"]}


def test_default_revision_concepts_cover_the_metric_concepts():
    assert {"Revenues", "NetIncomeLoss", "Assets"} <= set(rules.default_revision_concepts())


def test_a_value_tagged_at_coarser_precision_is_not_a_revision():
    assert rules.find_revisions([fact("110100000000", "B", date(2024, 2, 1))],
                                [fact("110087000000", "A", date(2023, 2, 1))]) == []


def test_a_coarse_value_that_is_not_the_rounded_fine_value_is_a_revision():
    assert len(rules.find_revisions([fact("1500000000", "B", date(2024, 2, 1))],
                                     [fact("1588000000", "A", date(2023, 2, 1))])) == 1


def test_a_round_number_change_beyond_the_tolerance_is_a_revision():
    assert rules.rounding_only(Decimal("1000000"), Decimal("1040000")) is False


def test_a_sign_change_is_never_rounding():
    assert rules.rounding_only(Decimal("100"), Decimal("-100")) is False


def test_rounding_works_in_either_direction():
    assert rules.rounding_only(Decimal("96700000000"), Decimal("96662000000")) is True


def test_thesis_rules_take_a_saved_record_lineage_id():
    assert rules.normalize_params("thesis_check_changed", {"thesis_lineage_id": "thesis-aapl"}) == {
        "thesis_lineage_id": "thesis-aapl"}


def test_thesis_rules_reject_a_lineage_id_outside_the_record_pattern():
    with pytest.raises(rules.RuleError):
        rules.normalize_params("thesis_check_changed", {"thesis_lineage_id": "../etc"})
