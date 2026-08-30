"""Filings Analyst — Streamlit UI.

Runs standalone on demo data today; when the RAG backend lands, `ui/data.py`
switches to `fa.pipeline` automatically and this file does not change.

Run:  streamlit run app.py
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import streamlit as st

from ui import api_key, components, data, theme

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

# A clicked suggestion chip lands here (set just before st.rerun in components).
pending = state.pop("pending_question", None)
if pending:
    if state.questions_asked < SESSION_QUESTION_LIMIT:
        state.messages.append({"role": "user", "content": pending})
        state.awaiting_answer = True
        state.questions_asked += 1
    else:
        state.rate_limited = True

components.sidebar()
components.page_header()
selected_ticker = components.symbol_search()
components.company_strip(selected_ticker)
st.markdown("<hr>", unsafe_allow_html=True)

ASSISTANT_AVATAR = ":material/monitoring:"
USER_AVATAR = ":material/person:"

if not state.messages:
    components.hero()
    components.suggestion_chips(data.example_questions())
else:
    with st.container(key="newchat"):
        if st.button("New conversation", key="clear_chat"):
            state.messages = []
            state.awaiting_answer = False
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

        result = data.answer(state.messages[-1]["content"],
                             session_id=state.session_id,
                             api_key=api_key.current_key(),
                             on_event=on_event, on_token=on_token)
        status.update(label="Done", state="complete", expanded=False)
        stream_area.empty()
    state.messages.append({"role": "assistant", **result})
    state.awaiting_answer = False
    st.rerun()

# Terminal-style keyboard shortcut: "/" (or Cmd/Ctrl+K) focuses the symbol
# search from anywhere on the page. The script rides in a zero-height iframe
# served from our own origin so it can reach the parent document; the file
# itself guards against duplicate listeners across reruns.
st.iframe(Path(__file__).parent / "ui" / "static" / "keyboard.html", height=1)

if state.pop("rate_limited", False):
    st.caption(f"Session limit reached ({SESSION_QUESTION_LIMIT} questions). "
               "Refresh the page to start a new session.")

typed_question = st.chat_input(
    "Ask about revenue, risks, or anything in a 10-K, 10-Q, or 8-K")
if typed_question:
    if state.questions_asked >= SESSION_QUESTION_LIMIT:
        state.rate_limited = True
        st.rerun()
    state.messages.append({"role": "user", "content": typed_question})
    state.awaiting_answer = True
    state.questions_asked += 1
    st.rerun()
