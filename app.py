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
components.company_strip(selected_ticker)
components.sidebar(selected_ticker)
if state.get("_console_viewed") != selected_ticker:
    data.record_console_view(selected_ticker)
    state["_console_viewed"] = selected_ticker
st.markdown("<hr>", unsafe_allow_html=True)
readiness = data.query_readiness(api_key.current_key())

# Suggestion clicks and typed questions share the same prerequisite and quota
# gate. A missing key or backend never becomes an answer or consumes quota.
pending = state.pop("pending_question", None)
if pending:
    chat_state.queue_question(state, pending, readiness, SESSION_QUESTION_LIMIT)

setup_notice = state.pop("setup_notice", None)
if not readiness.ready:
    components.setup_required(setup_notice or readiness.message)

ASSISTANT_AVATAR = ":material/monitoring:"
USER_AVATAR = ":material/person:"

if not state.messages:
    components.hero()
    components.suggestion_chips(
        data.example_questions(selected_ticker), disabled=not readiness.ready)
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
        status = st.status("Working on it", expanded=True)
        stream_area = st.empty()
        draft = {"text": ""}

        def on_event(label: str) -> None:
            try:  # the graph narrates its route as it runs
                status.update(label=label)
                status.write(label)
                if label == "Drafting with citations":
                    draft["text"] = ""  # a verify retry starts a fresh draft
                    stream_area.empty()
            except Exception:
                pass

        def on_token(delta: str) -> None:
            try:  # the answer takes shape live instead of appearing at once
                draft["text"] += delta
                stream_area.markdown(draft["text"])
            except Exception:
                pass

        try:
            result = data.answer(
                state.messages[-1]["content"],
                session_id=state.session_id,
                api_key=api_key.current_key(),
                on_event=on_event,
                on_token=on_token,
                context_ticker=selected_ticker,
                enrich=data.web_enrichment_enabled(),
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
        stream_area.empty()
    state.messages.append({"role": "assistant", **result})
    state.awaiting_answer = False
    st.rerun()

# Global keyboard focus is intentionally not advertised: browser iframe
# isolation makes a parent-page shortcut unreliable across Streamlit hosts.

if state.pop("rate_limited", False):
    st.caption(f"Session limit reached ({SESSION_QUESTION_LIMIT} questions). "
               "Start a new browser session later or contact the operator for access.")

components.chat_footer(selected_ticker, data.web_enrichment_enabled())
typed_question = st.chat_input(
    f"Ask about {selected_ticker}'s revenue, risks, or SEC filings",
    disabled=not readiness.ready or state.awaiting_answer)
if typed_question:
    chat_state.queue_question(state, typed_question, readiness, SESSION_QUESTION_LIMIT)
    st.rerun()
