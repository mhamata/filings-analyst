"""The next-action buttons under a refusal or failure, as words.

Honest refusals with nowhere to go are where users leave. Each outcome
carries actions the interface can perform: switch the console to the
company that was asked about and ask again, retry a failed answer without
a second quota charge, ask the nearest question the corpus can answer, or
ingest the missing company when the deployment allows it. Ported from
ui/components.next_action_row; the client performs the actions.
"""
from __future__ import annotations

from collections.abc import Mapping

SWITCH_LABEL = "Switch to {ticker} and ask again"
RETRY_LABEL = "Retry this question"
INGEST_LABEL = "Ingest {ticker} now"
PENDING_FILING_CAPTION = ("The newest requested filing ({accession}) is {status} in the index "
                          "and becomes answerable when ingestion finishes.")
ASK_INSTEAD_NOTE = ("If you meant one of these, click it to ask; or restate the question with the "
                    "line, the period, and the filing you have in mind.")
# The row shows at most four recoveries, the same cap as the Streamlit shell.
MAX_ACTIONS = 4


def _raw_actions(result: Mapping) -> list[Mapping]:
    return [action for action in (result.get("next_actions") or []) if isinstance(action, Mapping)]


def _present_action(action: Mapping, *, can_ingest: bool) -> dict | None:
    kind = action.get("kind")
    if kind == "switch_ticker" and action.get("ticker"):
        ticker = str(action["ticker"]).upper()
        return {"kind": kind, "label": SWITCH_LABEL.format(ticker=ticker), "caption": None,
                "ticker": ticker, "charge": False}
    if kind == "retry":
        # Re-asks the preceding question; the client holds that text.
        return {"kind": kind, "label": RETRY_LABEL, "caption": None, "charge": False}
    if kind == "ask_instead" and action.get("question"):
        question = str(action["question"])
        return {"kind": kind, "label": question, "caption": None, "question": question,
                "charge": True}
    if kind == "ingest" and action.get("ticker") and can_ingest:
        ticker = str(action["ticker"]).upper()
        return {"kind": kind, "label": INGEST_LABEL.format(ticker=ticker), "caption": None,
                "ticker": ticker}
    if kind == "pending_filing" and action.get("accession"):
        accession = str(action["accession"])
        status = str(action.get("status") or "pending")
        return {"kind": kind, "label": None,
                "caption": PENDING_FILING_CAPTION.format(accession=accession, status=status),
                "accession": accession, "status": status}
    return None


def presented_actions(result: Mapping, *, can_ingest: bool = False) -> list[dict]:
    """The recovery buttons and captions for this outcome, in order. An
    ingest action is offered only where the deployment allows ingestion;
    unknown or incomplete actions render nothing, as in the shell."""
    presented = []
    for action in _raw_actions(result)[:MAX_ACTIONS]:
        shown = _present_action(action, can_ingest=can_ingest)
        if shown is not None:
            presented.append(shown)
    return presented


def actions_note(result: Mapping) -> str | None:
    """The caption above restated questions when the answer fell short."""
    has_ask_instead = any(action.get("kind") == "ask_instead" for action in _raw_actions(result))
    if has_ask_instead and (result.get("verification_failed") or result.get("evidence_unavailable")):
        return ASK_INSTEAD_NOTE
    return None
