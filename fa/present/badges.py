"""The route badge: a short upper-case label and a tone the client maps to a
colour token. Ported from ui/components._route_badge, which returned a
palette hex; the API sends the tone name instead so both themes resolve it.
"""
from __future__ import annotations

TONES = frozenset({
    "numeric", "narrative", "comparison", "recent", "analysis", "refusal",
    "out_of_scope", "muted",
})

# A verification or evidence gap outranks the route: the reader needs to
# know the answer fell short before knowing which path produced it.
_ERROR_BADGES = {
    "evidence_unavailable": "EVIDENCE NOT AVAILABLE",
    "outside_corpus_transcript": "CALL TRANSCRIPT NOT INCLUDED",
    "verification_failed": "VERIFICATION FAILED",
}

_ROUTE_BADGES = {
    "numeric": ("NUMERIC · XBRL FACTS", "numeric"),
    "narrative": ("NARRATIVE · RETRIEVAL", "narrative"),
    "comparison": ("COMPARISON · FRAMES", "comparison"),
    "analysis": ("STATEMENT ANALYSIS", "analysis"),
    "recent": ("LATEST FILING", "recent"),
    "refusal": ("DECLINED · NOT ADVICE", "refusal"),
    "out_of_scope": ("OUT OF SCOPE", "out_of_scope"),
    "service_error": ("SERVICE UNAVAILABLE", "refusal"),
    "setup_required": ("SETUP REQUIRED", "refusal"),
    "invalid_request": ("REQUEST NOT ACCEPTED", "refusal"),
    "service_busy": ("SERVICE BUSY", "refusal"),
    "quota_exceeded": ("QUESTION LIMIT REACHED", "refusal"),
}
_DEFAULT_BADGE = _ROUTE_BADGES["narrative"]

# Demo answers say so in the badge itself; routes without an override keep
# their live label (the trust line already says the data is synthetic).
_SYNTHETIC_BADGES = {
    "numeric": "NUMERIC DEMO · SYNTHETIC",
    "narrative": "NARRATIVE DEMO · SYNTHETIC",
    "comparison": "COMPARISON DEMO · SYNTHETIC",
    "recent": "LATEST-FILING DEMO · SYNTHETIC",
}


def route_badge(route: str | None, error_code: str | None = None,
                is_synthetic: bool = False) -> dict[str, str]:
    """``{"label", "tone"}`` for the answer card's badge and coloured edge."""
    route_key = str(route or "")
    if error_code in _ERROR_BADGES:
        label, tone = _ERROR_BADGES[error_code], "refusal"
    else:
        label, tone = _ROUTE_BADGES.get(route_key, _DEFAULT_BADGE)
    if is_synthetic:
        label = _SYNTHETIC_BADGES.get(route_key, label)
    return {"label": label, "tone": tone}


def route_tone(route: str | None, error_code: str | None = None) -> str:
    """The tone for the card's left edge; the same vocabulary as the badge."""
    return route_badge(route, error_code)["tone"]
