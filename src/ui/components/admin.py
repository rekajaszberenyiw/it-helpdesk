"""Admin dashboard components — approval cards and ingestion form."""

from typing import Any

import streamlit as st

from src.ui.client import api

LAST_DECISION_KEY = "last_approval_decision"

# Icon mapping for action types
ACTION_ICONS = {
    "create_it_service_ticket": "🎫",
    "send_security_alert_email": "🚨",
}


def render_approval_card(action: dict[str, Any]) -> None:
    """Render a single pending approval card with approve/edit/reject buttons."""
    action_id = action.get("id", "unknown")
    action_type = action.get("action_type", "unknown")
    user_id = action.get("user_id", "unknown")
    thread_id = action.get("thread_id", "")
    description = action.get("description", "")
    payload = action.get("payload", {})
    reasoning = action.get("agent_reasoning", "")

    with st.container():
        st.markdown("---")
        col_icon, col_details = st.columns([1, 3])

        with col_icon:
            st.markdown(f"{ACTION_ICONS.get(action_type, '📋')} **{action_type}**")

        with col_details:
            st.markdown(f"**User:** `{user_id}` | **Thread:** `{thread_id}`")
            st.markdown(f"**Description:** {description}")

            if reasoning:
                with st.expander("🧠 Agent Reasoning"):
                    st.markdown(reasoning)

            if payload:
                with st.expander("📦 Action Details (Payload)"):
                    st.json(payload)

        # Edit area
        editable_desc = st.text_area(
            "Edit description:",
            value=description,
            key=f"edit_{action_id}",
            label_visibility="collapsed",
        )

        feedback = st.text_input(
            "Feedback:",
            key=f"feedback_{action_id}",
            placeholder="e.g., 'Make this a high-priority ticket'",
        )

        col_approve, col_edit, col_reject = st.columns(3)

        with col_approve:
            if st.button("🟢 Approve", key=f"approve_{action_id}"):
                result = api.decide_approval(
                    action_id=action_id,
                    status="approved",
                    feedback=feedback,
                    resume_workflow=True,
                )
                _remember_decision(result)
                st.rerun()

        with col_edit:
            if st.button("🟠 Edit & Approve", key=f"edit_approve_{action_id}"):
                modifications = {
                    "description": editable_desc,
                    **(
                        {"payload": {"description": editable_desc}}
                        if "description" in payload
                        else {}
                    ),
                }
                result = api.decide_approval(
                    action_id=action_id,
                    status="modified",
                    modifications=modifications,
                    feedback=feedback,
                    resume_workflow=True,
                )
                _remember_decision(result)
                st.rerun()

        with col_reject:
            if st.button("🔴 Reject", key=f"reject_{action_id}"):
                result = api.decide_approval(
                    action_id=action_id,
                    status="rejected",
                    feedback=feedback,
                    resume_workflow=True,
                )
                _remember_decision(result)
                st.rerun()


def _remember_decision(result: dict[str, Any]) -> None:
    """Keep the decision outcome across st.rerun(), which clears what this run rendered."""
    st.session_state[LAST_DECISION_KEY] = result


def render_last_decision() -> None:
    """Show the outcome of the most recent approve/edit/reject click, once."""
    result = st.session_state.pop(LAST_DECISION_KEY, None)
    if not result:
        return
    message = result.get("message") or "Decision recorded."
    if result.get("executed"):
        st.success(f"✅ {message}")
    elif result.get("status") == "rejected":
        st.info(f"ℹ️ {message}")
    else:
        st.error(f"❌ {message}")


def render_ingestion_tab() -> None:
    """Render the RAG document ingestion tab."""
    st.subheader("📑 Upload New IT Policy (RAG Ingestion)")
    st.caption(
        "Upload PDF, Markdown, or text files. "
        "The ingestion engine will chunk and load them into ChromaDB."
    )

    uploaded_file = st.file_uploader(
        "Select a file:",
        type=["pdf", "md", "txt", "markdown"],
        key="rag_uploader",
    )

    if uploaded_file and st.button("Ingest policy", type="primary"):
        with st.spinner("Backend is processing the document..."):
            try:
                result = api.ingest_document(
                    uploaded_file.name,
                    uploaded_file.getvalue(),
                )
                chunk_count = result.get("chunks", 0)
                if chunk_count > 0:
                    st.success(f"Successfully ingested {chunk_count} chunks.")
                else:
                    st.warning(
                        result.get(
                            "message",
                            "No chunks were generated. Check the file content.",
                        )
                    )
            except Exception as error:
                st.error(f"Ingestion failed: {error}")

    # Knowledge base stats
    st.divider()
    st.subheader("📊 Knowledge Base Statistics")
    _render_kb_stats()


def _render_kb_stats() -> None:
    """Render knowledge-base statistics from the backend API."""
    try:
        chunk_count = api.get_knowledge_base_stats().get("chunks", 0)
        if chunk_count == 0:
            st.info("The knowledge_base collection is empty.")
        else:
            st.metric("Total chunks in knowledge base", chunk_count)
    except Exception as e:
        st.warning(f"Cannot retrieve ChromaDB stats: {e}")
