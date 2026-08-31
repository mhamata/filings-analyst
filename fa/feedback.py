"""Dependency-free feedback contract shared by the UI and backend."""

NEGATIVE_FEEDBACK_REASONS = {
    "Incorrect answer": "incorrect",
    "Missing or wrong source": "missing_or_wrong_source",
    "Incomplete answer": "incomplete",
    "Hard to understand": "unclear",
    "Outdated information": "outdated",
    "Something else": "other",
}
RATING_REASONS = frozenset(NEGATIVE_FEEDBACK_REASONS.values())
RATING_COMMENT_MAX_CHARS = 1_000
