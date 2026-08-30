"""Eval metric behavior, especially the numeric matcher's scale handling."""
from eval.metrics import mrr, ndcg_at_k, numeric_match, recall_at_k


def test_matches_billions_phrasing_against_an_absolute_value():
    assert numeric_match("Revenue was $94.2 billion for the quarter.",
                         94_200_000_000, "USD")


def test_matches_millions_phrasing_with_comma_grouping():
    assert numeric_match("reported net income of $23,900 million",
                         23_900_000_000, "USD")


def test_rejects_a_value_outside_tolerance():
    assert not numeric_match("Revenue was $95.2 billion.", 94_200_000_000, "USD")


def test_eps_matches_exactly_and_ignores_big_dollar_figures():
    text = "Diluted EPS was $1.67 on revenue of $94.2 billion."
    assert numeric_match(text, 1.67, "USD/shares")
    assert not numeric_match("Diluted EPS was $2.05.", 1.67, "USD/shares")


def test_parenthesized_numbers_read_as_negative():
    assert numeric_match("a net loss of $(1.2) billion", -1_200_000_000, "USD")


def test_recall_at_k_only_looks_at_the_top_k():
    assert recall_at_k([9, 8, 1], {1}, k=3) == 1.0
    assert recall_at_k([9, 8, 1], {1}, k=2) == 0.0


def test_mrr_rewards_rank_one():
    assert mrr([5, 2, 9], {5}) == 1.0
    assert mrr([5, 2, 9], {9}) == 1.0 / 3


def test_ndcg_is_one_for_a_perfect_ranking():
    assert ndcg_at_k([1, 2], {1, 2}, k=2) == 1.0
    assert 0.0 < ndcg_at_k([9, 1], {1}, k=2) < 1.0
