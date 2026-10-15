"""Session state management and persistence helpers."""

import uuid

import streamlit as st


def init_session_state() -> None:
    """Initialize default session state values if not present."""
    defaults = {
        "logged_in": False,
        "username": None,
        "user_role": None,
        "user_name": None,
        "messages": [],
        "thread_id": None,
        "user_id": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def clear_legacy_auth_query_params() -> None:
    """Remove obsolete, untrusted login fields from previously shared URLs."""
    for key in ("logged_in", "username", "role"):
        if key in st.query_params:
            del st.query_params[key]


def logout() -> None:
    """Clear all session state and query params for logout."""
    st.session_state.update(
        {
            "logged_in": False,
            "username": None,
            "user_role": None,
            "user_name": None,
            "user_id": None,
            "messages": [],
            "thread_id": None,
        }
    )
    st.query_params.clear()


def init_chat_state() -> None:
    """Initialize chat-specific session state with persistence."""
    # Restore thread_id from query params or create new one
    if st.session_state.thread_id is None:
        tp_thread = st.query_params.get("thread_id")
        if tp_thread:
            st.session_state.thread_id = tp_thread
        else:
            st.session_state.thread_id = str(uuid.uuid4())[:8]
            st.query_params["thread_id"] = st.session_state.thread_id

    # Only initialize messages if not present (don't reset existing messages)
    if "messages" not in st.session_state:
        st.session_state.messages = []

    if st.session_state.user_id is None:
        st.session_state.user_id = st.session_state.username or "employee-001"


def new_conversation() -> None:
    """Start a new conversation with a fresh thread_id."""
    st.session_state.messages = []
    new_thread = str(uuid.uuid4())[:8]
    st.session_state.thread_id = new_thread
    st.query_params["thread_id"] = new_thread
    st.rerun()
