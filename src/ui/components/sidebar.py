"""Sidebar component — login, navigation, health indicator."""

import streamlit as st

from src.ui.client import api
from src.ui.state import logout


def render_sidebar() -> str | None:
    """Render the sidebar and return the selected view.

    Returns None when the unauthenticated welcome view should be shown.
    Returns "chat" or "admin" based on user selection.
    """
    if not st.session_state.logged_in:
        return None

    # ── Logged in: show nav ───────────────────────────────────────────────
    return render_logged_in_nav()


def render_logged_in_nav() -> str:
    """Render navigation for logged-in users. Returns view name."""
    user_name = st.session_state.user_name
    user_role = st.session_state.user_role

    st.sidebar.markdown(
        '<div class="sidebar-brand"><span class="brand-mark">IT</span>'
        "<span>IT HELPDESK</span></div>",
        unsafe_allow_html=True,
    )
    st.sidebar.caption(f"{user_name} · {user_role.title()}")

    # Role-based view selection
    if user_role == "admin":
        view = st.sidebar.radio(
            "Navigation",
            ["chat", "admin"],
            horizontal=True,
            label_visibility="collapsed",
            format_func=lambda v: "Chat" if v == "chat" else "Approvals",
        )
    else:
        st.sidebar.caption("Employee workspace")
        view = "chat"

    # Logout button
    if st.sidebar.button("Sign out"):
        logout()
        st.rerun()

    # Backend health indicator
    if api.health_check():
        st.sidebar.caption("● API online")
    else:
        st.sidebar.caption("● API offline")

    return view
