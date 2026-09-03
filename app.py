"""Filings Analyst — Streamlit UI.

APP_MODE controls the trust boundary: demo is synthetic-only, live never
substitutes demo figures, and auto selects one clearly labelled mode after a
backend health check.

Run:  streamlit run app.py
"""
from __future__ import annotations

import os
import uuid

import streamlit as st

from ui import api_key, chat_state, components, data, theme

# Per-session question cap: a shared URL should not be a free-for-all even
# when users bring their own keys (the database and EDGAR etiquette are ours).
SESSION_QUESTION_LIMIT = int(os.environ.get("SESSION_QUESTION_LIMIT", "40"))

st.set_page_config(
    page_title="Filings Analyst",
    page_icon=":material/monitoring:",
    layout="wide",
    initial_sidebar_state="expanded",
)
theme.inject()

state = st.session_state
state.setdefault("messages", [])
state.setdefault("awaiting_answer", False)
state.setdefault("session_id", uuid.uuid4().hex)
state.setdefault("questions_asked", 0)

components.page_header()
selected_ticker = components.symbol_search()
components.sidebar(selected_ticker)
if state.get("_console_viewed") != selected_ticker:
    data.record_console_view(selected_ticker)
    state["_console_viewed"] = selected_ticker
readiness = data.query_readiness(api_key.current_key())


state.setdefault("snapshot_open", True)


def company_snapshot() -> None:
    """Market and filing context for the active company. The conversation is
    the product; the snapshot is context, so it is open on an empty page and
    closes when the first answer arrives. A collapsed Streamlit expander still
    runs everything inside it (quotes, facts, charts) on every interaction, so
    the section is rendered only while it is open."""
    label = "Hide company snapshot" if state.snapshot_open else f"Show company snapshot · {selected_ticker}"
    with st.container(key="snapshot-toggle"):
        if st.button(label, key="snapshot_toggle"):
            state.snapshot_open = not state.snapshot_open
            st.rerun()
    if state.snapshot_open:
        components.company_strip(selected_ticker)

# Suggestion clicks and typed questions share the same prerequisite and quota
# gate. A missing key or backend never becomes an answer or consumes quota.
pending = state.pop("pending_question", None)
pending_free = bool(state.pop("pending_free", False))
if pending:
    # A retry or a console switch re-asks a question the user already paid
    # for; it is not charged a second time.
    chat_state.queue_question(state, pending, readiness, SESSION_QUESTION_LIMIT,
                              charge=not pending_free)

setup_notice = state.pop("setup_notice", None)

ASSISTANT_AVATAR = ":material/monitoring:"
USER_AVATAR = ":material/person:"

if not state.messages:
    components.hero()
    example_note = data.example_note(selected_ticker)
    if example_note:
        st.caption(example_note)
    components.suggestion_chips(
        data.example_questions(selected_ticker), disabled=not readiness.ready)
    company_snapshot()
else:
    with st.container(key="newchat"):
        if st.button("New conversation", key="clear_chat"):
            chat_state.reset_conversation(state)
            st.rerun()

for index, message in enumerate(state.messages):
    if message["role"] == "user":
        with st.chat_message("user", avatar=USER_AVATAR):
            components.user_message(message["content"])
    else:
        with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
            components.answer_card(message, index)
            if index == len(state.messages) - 1 and message.get("suggestions"):
                components.followup_chips(message["suggestions"], index)

if state.awaiting_answer and state.messages:
    with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
        status = st.status("Reading the filings", expanded=False)
        # The verified answer renders here the moment the graph finishes
        # assembling it. The web background, when enabled, keeps working in
        # the status widget above instead of holding the answer back.
        answer_slot = st.container()
        progress = {"drafts": 0, "words": 0}

        def on_event(label: str) -> None:
            try:  # the graph narrates its route as it runs
                if label == chat_state.DRAFT_EVENT:
                    progress["drafts"] += 1
                    progress["words"] = 0
                shown = chat_state.stage_label(label, progress["drafts"])
                status.update(label=shown)
            except Exception:
                pass

        def on_token(delta: str) -> None:
            # The draft stays private until every verification check passes;
            # only a progress pulse is shown, never text that could be
            # retracted in front of the user.
            try:
                before = progress["words"]
                progress["words"] += len(delta.split())
                if progress["words"] // 25 > before // 25:
                    status.update(
                        label=chat_state.writing_pulse(progress["words"]))
            except Exception:
                pass

        web_slot: dict = {}

        def on_answer(partial: dict) -> None:
            # Grounded answer first; the background card streams into the
            # slot below it as bullets complete, and the rerun replaces both
            # with the final message once the pipeline returns.
            try:
                with answer_slot:
                    components.answer_card(partial, len(state.messages))
                    web_slot["placeholder"] = st.empty()
                if data.web_enrichment_enabled():
                    status.update(label=chat_state.ANSWER_READY_LABEL,
                                  expanded=False)
            except Exception:
                pass

        def on_background(card: dict) -> None:
            try:
                placeholder = web_slot.get("placeholder")
                if placeholder is None:
                    return
                with placeholder.container():
                    components.web_background_card(card, len(state.messages))
            except Exception:
                pass

        try:
            result = data.answer(
                state.messages[-1]["content"],
                session_id=state.session_id,
                api_key=api_key.current_key(),
                on_event=on_event,
                on_token=on_token,
                on_answer=on_answer,
                context_ticker=selected_ticker,
                enrich=data.web_enrichment_enabled(),
                web_tiers=data.web_source_setting(),
                on_background=on_background,
            )
        except data.DataUnavailable as error:
            status.update(label="Service unavailable", state="error", expanded=False)
            result = {
                "answer": error.user_message,
                "route": "service_error",
                "tier": None,
                "citations": [],
                "suggestions": [],
                "can_rate": False,
            }
        except Exception:
            status.update(label="Service unavailable", state="error", expanded=False)
            result = {
                "answer": "The answer service encountered an unexpected problem. Please retry.",
                "route": "service_error",
                "tier": None,
                "citations": [],
                "suggestions": [],
                "can_rate": False,
            }
        else:
            status.update(label="Done", state="complete", expanded=False)
    state.messages.append({"role": "assistant", **result})
    state.awaiting_answer = False
    if len(state.messages) == 2:
        state.snapshot_open = False   # the first answer is on screen; make room for it
    if chat_state.should_refund(result):
        chat_state.refund_question(state)
    st.rerun()

if state.messages:
    company_snapshot()

# Global keyboard focus is intentionally not advertised: browser iframe
# isolation makes a parent-page shortcut unreliable across Streamlit hosts.

if state.pop("rate_limited", False):
    st.caption(f"Session limit reached ({SESSION_QUESTION_LIMIT} questions). "
               "Start a new browser session later or contact the operator for access.")

components.chat_footer(selected_ticker, data.web_enrichment_enabled())
# The setup banner sits next to the input it gates, and a question typed
# before setup finished is kept ready to send.
if not readiness.ready:
    components.setup_required(setup_notice or readiness.message,
                              held_question=state.get("held_question"))
elif state.get("held_question") and not state.awaiting_answer:
    components.held_question_chip(state["held_question"])
typed_question = st.chat_input(
    data.placeholder_text(selected_ticker),
    disabled=not readiness.ready or state.awaiting_answer)
if typed_question:
    chat_state.queue_question(state, typed_question, readiness, SESSION_QUESTION_LIMIT)
    st.rerun()
