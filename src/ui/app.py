"""Streamlit Frontend for IT Helpdesk & Security Agent.

Entry point — handles page config and view routing.

Run with:
    streamlit run src/ui/app.py
"""

import streamlit as st

from src.ui.components.sidebar import render_sidebar
from src.ui.state import clear_legacy_auth_query_params, init_session_state
from src.ui.styles import apply_app_styles
from src.ui.views.admin_view import render_admin_view
from src.ui.views.chat_view import render_chat_view
from src.ui.views.welcome import render_welcome


def main() -> None:
    """Main entry point for the Streamlit app."""
    st.set_page_config(
        page_title="IT Helpdesk & Security Agent",
        page_icon="🛡️",
        layout="wide",
    )

    clear_legacy_auth_query_params()
    init_session_state()
    apply_app_styles(show_sidebar=st.session_state.logged_in)

    # Sidebar returns view name or None (not logged in)
    view = render_sidebar()

    if view is None:
        render_welcome()
    elif view == "chat":
        render_chat_view()
    elif view == "admin":
        render_admin_view()


if __name__ == "__main__":
    main()
