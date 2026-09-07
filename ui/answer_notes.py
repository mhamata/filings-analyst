"""Compatibility shim: the answer-card copy moved to ``fa.present.answer_notes``
so the HTTP API builds the same words without importing Streamlit. The
Streamlit shell and its tests keep importing from here."""
from fa.present.answer_notes import *  # noqa: F401,F403
from fa.present.answer_notes import (  # noqa: F401
    _REASON_COPY,
    _ROUTE_COPY,
    _company_label,
    plain_reason,
    source_meta,
    trust_line,
    withheld_items,
    withheld_summary,
)
