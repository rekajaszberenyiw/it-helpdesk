"""Admin dashboard view — approvals and RAG ingestion tabs."""

import streamlit as st

from src.ui.client import api
from src.ui.components.admin import (
    render_approval_card,
    render_ingestion_tab,
    render_last_decision,
)


def render_admin_view() -> None:
    """Render the full admin dashboard view."""
    st.header("⚙️ Admin Dashboard & HIL Approvals")

    tab_approvals, tab_ingestion = st.tabs([
        "📋 Pending Approvals (HIL)",
        "📑 Upload New IT Policy (RAG Ingestion)",
    ])

    with tab_approvals:
        _render_approvals_tab()

    with tab_ingestion:
        render_ingestion_tab()


def _render_approvals_tab() -> None:
    """Render the pending approvals tab."""
    st.subheader("Human-in-the-Loop: Pending IT Actions")
    render_last_decision()

    try:
        pending = api.get_pending_approvals()
    except Exception as e:
        st.error(f"Error fetching pending approvals: {e}")
        return

    if not pending:
        st.success("✅ No pending IT actions awaiting approval.")
        return

    st.markdown(f"**{len(pending)}** pending action(s):")

    for action in pending:
        render_approval_card(action)