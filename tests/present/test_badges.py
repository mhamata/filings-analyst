"""The route badge: a label and a tone the client maps to a colour."""
from fa.present import badges


def test_every_backend_failure_route_has_an_explicit_badge():
    for route in ("service_error", "setup_required", "invalid_request", "service_busy", "quota_exceeded"):
        badge = badges.route_badge(route)
        assert badge["label"] != "NARRATIVE · RETRIEVAL", route
        assert badge["tone"] == "refusal", route


def test_verification_failure_overrides_the_numeric_source_badge():
    assert badges.route_badge("numeric", error_code="verification_failed") == {
        "label": "VERIFICATION FAILED", "tone": "refusal"}


def test_evidence_gap_codes_have_distinct_badges():
    assert badges.route_badge("narrative", error_code="evidence_unavailable")["label"] == "EVIDENCE NOT AVAILABLE"
    assert badges.route_badge("narrative", error_code="outside_corpus_transcript")["label"] == (
        "CALL TRANSCRIPT NOT INCLUDED")


def test_each_grounded_route_has_its_own_label_and_tone():
    assert badges.route_badge("numeric") == {"label": "NUMERIC · XBRL FACTS", "tone": "numeric"}
    assert badges.route_badge("narrative") == {"label": "NARRATIVE · RETRIEVAL", "tone": "narrative"}
    assert badges.route_badge("comparison") == {"label": "COMPARISON · FRAMES", "tone": "comparison"}
    assert badges.route_badge("analysis") == {"label": "STATEMENT ANALYSIS", "tone": "analysis"}
    assert badges.route_badge("recent") == {"label": "LATEST FILING", "tone": "recent"}
    assert badges.route_badge("refusal") == {"label": "DECLINED · NOT ADVICE", "tone": "refusal"}
    assert badges.route_badge("out_of_scope") == {"label": "OUT OF SCOPE", "tone": "out_of_scope"}


def test_synthetic_answers_say_so_in_the_badge():
    assert badges.route_badge("numeric", is_synthetic=True)["label"] == "NUMERIC DEMO · SYNTHETIC"
    assert badges.route_badge("narrative", is_synthetic=True)["label"] == "NARRATIVE DEMO · SYNTHETIC"
    assert badges.route_badge("comparison", is_synthetic=True)["label"] == "COMPARISON DEMO · SYNTHETIC"
    assert badges.route_badge("recent", is_synthetic=True) == {
        "label": "LATEST-FILING DEMO · SYNTHETIC", "tone": "recent"}
    # Routes without a demo label keep their live words.
    assert badges.route_badge("analysis", is_synthetic=True)["label"] == "STATEMENT ANALYSIS"
    assert badges.route_badge("refusal", is_synthetic=True)["label"] == "DECLINED · NOT ADVICE"


def test_tones_come_from_the_shared_vocabulary():
    for route in ("numeric", "narrative", "comparison", "analysis", "recent", "refusal",
                  "out_of_scope", "service_error", "quota_exceeded", "unknown"):
        assert badges.route_tone(route) in badges.TONES, route
    assert badges.route_tone("numeric") == "numeric"
    assert badges.route_tone("service_error") == "refusal"
    assert badges.route_tone("out_of_scope") == "out_of_scope"
    assert badges.route_tone("numeric", "verification_failed") == "refusal"


def test_an_unknown_or_missing_route_reads_as_narrative():
    assert badges.route_badge("mystery") == {"label": "NARRATIVE · RETRIEVAL", "tone": "narrative"}
    assert badges.route_badge(None) == {"label": "NARRATIVE · RETRIEVAL", "tone": "narrative"}
