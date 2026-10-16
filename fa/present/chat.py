"""Words and rules for the question flow that both shells share: which
outcomes give the question back, and how the status line narrates the
pipeline.

No Streamlit and no ``fa.pipeline`` import here: the pipeline pulls in
LangChain, which the API's presentation layer must not pay for. The event
labels are therefore a copy, pinned to ``fa.pipeline._EVENT_LABELS`` by a
test that imports the pipeline only inside the test.
"""
from __future__ import annotations

from collections.abc import Mapping

# Outcomes that gave the user no answer and cost no answer work worth
# metering: the session counter gives the question back.
REFUNDABLE_ROUTES = frozenset({
    "out_of_scope", "service_busy", "service_error", "setup_required",
    "invalid_request",
    # The demo fixture's advice refusal; live advice refusals are out_of_scope.
    "refusal",
})


def should_refund(result: Mapping) -> bool:
    return str(result.get("route") or "") in REFUNDABLE_ROUTES


# ----------------------------------------------------------- answer progress --

DRAFT_EVENT = "Drafting with citations"
REDRAFT_LABEL = "Verifier flagged an issue · redrafting"
# Shown once the verified answer is on screen and only the optional web
# background is still running.
ANSWER_READY_LABEL = "Answer ready · searching the web for background"
# The first status frame, before the pipeline reports its first node.
READING_LABEL = "Reading the filings"
DONE_LABEL = "Done"
SERVICE_UNAVAILABLE_LABEL = "Service unavailable"
# The answer text of a service_error result when the pipeline raised.
UNEXPECTED_ERROR_MESSAGE = "The answer service encountered an unexpected problem. Please retry."

# One label per graph node, the same words fa.pipeline emits, plus the
# numeric_fallback node the pipeline leaves unlabelled.
EVENT_LABELS = {
    "rewrite": "Restating the question",
    "analyze": "Analyzing the question",
    "facts": "Checking XBRL facts",
    "statement_analysis": "Building the statements",
    "retrieve": "Searching the filings",
    "generate": "Drafting with citations",
    "verify": "Verifying the numbers",
    "enrich": "Searching the web for background",
    "refuse": "Declining",
    "finish": "Assembling citations",
    "numeric_fallback": "Searching the filings for the figure",
}


def node_label(node: str) -> str:
    """The status-line words for a graph node; unknown nodes pass through
    verbatim, as the pipeline does."""
    return EVENT_LABELS.get(node, node)


def stage_label(event_label: str, drafts_seen: int) -> str:
    """The status line narrates the pipeline honestly: a second draft only
    ever happens because verification sent feedback, so say that instead of
    silently restarting. The draft text itself is never shown until every
    check passes - words that could be retracted create anxiety, not trust."""
    if event_label == DRAFT_EVENT and drafts_seen > 1:
        return REDRAFT_LABEL
    return event_label


def writing_pulse(word_count: int) -> str:
    """A liveness signal for the longest stage, without exposing the draft."""
    return f"{DRAFT_EVENT} · about {word_count} words"


# ------------------------------------------------------------------- quota --

SESSION_LIMIT_MESSAGE = (
    "Session limit reached ({limit} questions). Start a new browser session "
    "later or contact the operator for access.")


def session_limit_message(limit: int) -> str:
    return SESSION_LIMIT_MESSAGE.format(limit=limit)


# ------------------------------------------------------- provider key --

# The model provider rejected the key, so every question fails the same way
# until the key changes. The words say who has to act and never quote the
# key. The server's key needs the operator (service_error, no retry); a
# visitor's key is theirs to fix in the key box (setup_required, retry).
PROVIDER_AUTH_CODE = "provider_auth"
PROVIDER_AUTH_SERVER_MESSAGE = (
    "The answer service's model key was rejected; the operator needs to update it.")
PROVIDER_AUTH_USER_MESSAGE = "Your API key was rejected; check it and try again."


def provider_auth_failure(*, user_key: bool) -> dict[str, str]:
    """``{route, error_code, message}`` for a rejected key: the shape of an
    ``error`` frame, and the fields of the pipeline's error result."""
    if user_key:
        return {"route": "setup_required", "error_code": PROVIDER_AUTH_CODE,
                "message": PROVIDER_AUTH_USER_MESSAGE}
    return {"route": "service_error", "error_code": PROVIDER_AUTH_CODE,
            "message": PROVIDER_AUTH_SERVER_MESSAGE}
