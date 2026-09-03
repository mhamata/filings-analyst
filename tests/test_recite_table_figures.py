"""A passage-cited figure the table carries is re-cited to its cell."""
from fa import graph


def _cell(evidence_id, label, value):
    return {"evidence_id": evidence_id, "label": label, "value": value, "unit": "USD", "extracted": True,
            "derived": False, "period_label": "FY2025"}


EVIDENCE = {
    "F19": _cell("F19", "Total transaction-based revenues", 2628e6),
    "F44": _cell("F44", "Total net interest revenues", 1514e6),
    "F13": _cell("F13", "Equities", 302e6),
    "F16": _cell("F16", "Other", 302e6),
    "D1": {"evidence_id": "D1", "value": 0.589, "unit": "ratio", "derived": True},
}


def test_unique_money_figures_get_their_cell_markers():
    draft = ("Headline:\nRobinhood's largest source was transaction-based revenues at $2.6 billion in FY2025, "
             "ahead of net interest revenues at $1.5 billion. [2]")
    fixed, count = graph._recite_table_figures(draft, EVIDENCE)
    assert count == 1
    assert fixed.endswith("[2] [F19] [F44]")


def test_a_figure_two_cells_share_is_left_alone():
    draft = "Equities brought in $302 million in FY2025. [2]"
    fixed, count = graph._recite_table_figures(draft, EVIDENCE)
    assert count == 0 and fixed == draft


def test_sentences_already_citing_a_fact_or_citing_nothing_are_untouched():
    cited = "Transaction-based revenues were $2.6 billion in FY2025. [F19]"
    assert graph._recite_table_figures(cited, EVIDENCE) == (cited, 0)
    bare = "Transaction-based revenues were $2.6 billion in FY2025."
    assert graph._recite_table_figures(bare, EVIDENCE) == (bare, 0)


def test_display_tolerance_is_half_the_last_digit():
    assert graph._display_tolerance("$2.6 billion") == 0.05e9
    assert graph._display_tolerance("$901 million") == 0.5e6
    assert graph._display_tolerance("$1.10 billion") == 0.005e9
