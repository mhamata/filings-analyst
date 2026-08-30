"""Agreement math for judge calibration."""
from eval.calibrate import agreement_stats


def pair(jf, hf, jc=1.0, hc=1.0, jx=2, hx=2, ja=False, ha=False):
    return ({"faithfulness": jf, "citation_precision": jc, "correctness": jx,
             "abstained": ja},
            {"faithfulness": hf, "citation_precision": hc, "correctness": hx,
             "abstained": ha})


def test_scores_within_tolerance_count_as_agreement():
    stats = agreement_stats([pair(0.9, 1.0), pair(0.5, 0.75)])
    assert stats["faithfulness_agreement"] == 0.5  # 0.1 within, 0.25 outside


def test_perfect_pairs_reach_full_headline_agreement():
    stats = agreement_stats([pair(1.0, 1.0), pair(0.75, 0.75)])
    assert stats["headline_agreement"] == 1.0
    assert stats["judge_trusted"] is True


def test_a_lenient_judge_shows_positive_bias():
    stats = agreement_stats([pair(1.0, 0.5), pair(1.0, 0.75)])
    assert stats["faithfulness_bias"] > 0
    assert stats["judge_trusted"] is False


def test_correctness_tracks_exact_and_within_one_separately():
    stats = agreement_stats([pair(1.0, 1.0, jx=2, hx=1), pair(1.0, 1.0, jx=0, hx=2)])
    assert stats["correctness_exact_agreement"] == 0.0
    assert stats["correctness_within_one"] == 0.5


def test_abstention_agreement_is_boolean_match():
    stats = agreement_stats([pair(1.0, 1.0, ja=True, ha=True),
                             pair(1.0, 1.0, ja=True, ha=False)])
    assert stats["abstention_agreement"] == 0.5
