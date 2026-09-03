"""The auditor and management are the filing's own voices, not transcript speakers."""
from fa import graph


def test_the_auditor_is_not_a_transcript_speaker():
    assert graph._question_person_attribution("What did Alphabet's auditor flag as critical audit matters?") is None
    assert graph._question_person_attribution("What did Ernst & Young identify as the critical audit matter for Alphabet?") is None
    assert graph._question_person_attribution("What did management conclude about internal control over financial reporting?") is None


def test_a_named_person_still_is_one():
    match = graph._question_person_attribution("What did Tim Cook say about tariffs on the call?")
    assert match is not None
