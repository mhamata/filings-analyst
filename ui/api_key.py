"""Session-scoped handling of the user's OpenAI API key (bring your own key).

Threat model for an MVP that asks users for a key, and what this module does
about it:

- The key lives only in st.session_state: server memory, tied to this browser
  session, gone when the session ends. It is never written to disk, never
  logged, never placed in a URL, cookie, or analytics event, and never used as
  a key or value in any cache that outlives the session.
- The input is a masked password field, so the key stays off the screen and
  out of browser autofill.
- The key is sent to exactly one host, api.openai.com, over TLS. Validation
  uses GET /v1/models, which spends no tokens.
- The UI shows only a masked form (first three and last four characters).

What no app can protect against: the server operator can always read what a
user submits, so the honest guidance shown in the UI is to use a
project-scoped key with a monthly spending cap and to revoke it after trying
the demo. The cap, not the app, is the user's real protection.
"""
from __future__ import annotations

import requests
import streamlit as st

from ui import safety

_SESSION_FIELD = "user_openai_api_key"


def current_key() -> str | None:
    key = st.session_state.get(_SESSION_FIELD, "")
    return key or None


def masked(key: str) -> str:
    return f"{key[:3]}...{key[-4:]}" if len(key) > 10 else "key set"


def clear() -> None:
    st.session_state.pop(_SESSION_FIELD, None)


def validate(key: str) -> tuple[bool, str]:
    """Accept a key only after OpenAI definitively verifies it."""
    try:
        response = requests.get(
            "https://api.openai.com/v1/models",
            headers={"Authorization": f"Bearer {key}"}, timeout=8)
    except requests.RequestException:
        return False, "Could not reach OpenAI, so the key was not saved. Try again."
    if response.status_code == 200:
        return True, "Key verified with OpenAI."
    if response.status_code in (401, 403):
        return False, "OpenAI rejected this key. Check it and try again."
    return False, (
        f"OpenAI verification returned HTTP {response.status_code}, so the key was not saved."
    )


def sidebar_section() -> None:
    st.markdown('<div class="fa-side-label">OpenAI API key</div>', unsafe_allow_html=True)
    feedback = st.session_state.pop("api_key_feedback", None)

    key = current_key()
    if key:
        st.markdown(
            f'<div class="fa-side-hint">Key {safety.escape(masked(key))} is active for this session '
            'and sent only to OpenAI.</div>', unsafe_allow_html=True)
        if feedback:
            st.markdown(f'<div class="fa-side-hint">{safety.escape(feedback)}</div>',
                        unsafe_allow_html=True)
        with st.container(key="keyrow"):
            if st.button("Remove key", key="key_clear"):
                clear()
                st.rerun()
        return

    entered = st.text_input(
        "OpenAI API key", type="password", key="api_key_input",
        placeholder="sk-...", label_visibility="collapsed", autocomplete="off")
    with st.container(key="keyrow"):
        if st.button("Save key", key="key_save"):
            candidate = (entered or "").strip()
            if not candidate.startswith("sk-") or len(candidate) < 20:
                st.session_state["api_key_feedback"] = \
                    "That does not look like an OpenAI key."
                st.rerun()
            accepted, message = validate(candidate)
            if accepted:
                st.session_state[_SESSION_FIELD] = candidate
            st.session_state["api_key_feedback"] = message
            st.rerun()
    if feedback:
        st.markdown(f'<div class="fa-side-hint">{safety.escape(feedback)}</div>',
                    unsafe_allow_html=True)
    st.markdown(
        '<div class="fa-side-hint">Use a project-scoped key with a monthly spending '
        'cap. Kept in session memory only; never stored or logged.</div>',
        unsafe_allow_html=True)
