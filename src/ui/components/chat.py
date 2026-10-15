"""Chat message rendering components."""

from typing import Any

import streamlit as st

WORKFLOW_NODE_LABELS = {
    "guardrails": "Input safety check",
    "supervisor": "Choosing the next step",
    "intent": "Checking the request type",
    "chitchat": "Writing a reply",
    "triage": "Classifying the issue",
    "it_rag": "Searching IT policies",
    "action_composer": "Preparing a response or action",
    "final_responder": "Finalizing the response",
}


def format_tool_call(call: dict[str, Any]) -> str:
    """Format one tool invocation as a single markdown line."""
    icon = "✓" if call.get("status") == "success" else "✗"
    tool = call.get("tool", "unknown")
    return f"{icon} **{tool}** — {call.get('status', '')}: {call.get('summary', '')}"


def render_tool_calls(tool_calls: list[dict[str, Any]]) -> None:
    """Show each tool the agent invoked, with its arguments and outcome."""
    if not tool_calls:
        return
    with st.expander(f"🔧 Tools used · {len(tool_calls)}", expanded=True):
        for call in tool_calls:
            st.markdown(format_tool_call(call))
            args = call.get("args") or {}
            if args:
                st.caption(", ".join(f"{key}: {value}" for key, value in args.items()))


def render_message(msg: dict[str, Any]) -> None:
    """Render a single chat message (user or assistant)."""
    with st.chat_message(msg["role"]):
        if msg["role"] == "user":
            render_user_message(msg)
        else:
            render_assistant_message(msg)


def render_user_message(msg: dict[str, Any]) -> None:
    """Render a user message."""
    st.markdown(msg["content"])


def render_assistant_message(msg: dict[str, Any]) -> None:
    """Render an assistant message with all metadata (reasoning, RAG, actions)."""
    # Reasoning steps
    if msg.get("reasoning_steps"):
        with st.expander(
            f"Agent workflow · {len(msg['reasoning_steps'])} steps",
            expanded=False,
        ):
            for step in msg["reasoning_steps"]:
                node = step.get("node", "unknown")
                label = WORKFLOW_NODE_LABELS.get(node, node.replace("_", " ").title())
                duration_ms = step.get("duration_ms")
                duration = f" · {duration_ms / 1000:.1f}s" if duration_ms else ""
                st.markdown(f"- ✓ {label}{duration}")

    render_tool_calls(msg.get("tool_calls") or [])

    # Category / priority metadata
    meta_parts = []
    if msg.get("category"):
        meta_parts.append(f"Category: **{msg['category']}**")
    if msg.get("priority"):
        meta_parts.append(f"Priority: **{msg['priority']}**")
    if meta_parts:
        st.caption(" | ".join(meta_parts))

    # Main response
    st.markdown(msg["content"])

    # RAG citations
    if msg.get("rag_context"):
        with st.expander("📚 Referenced IT Policies & Sources"):
            for i, ctx in enumerate(msg["rag_context"], 1):
                _render_rag_citation(i, ctx)

    # Proposed action warning
    if msg.get("proposed_action"):
        st.warning(
            "⚠️ An IT action (e.g., ticket creation) has been proposed "
            "and is **awaiting Admin approval**!"
        )


def _render_rag_citation(index: int, ctx: dict[str, Any]) -> None:
    """Render a single RAG citation entry."""
    source = ctx.get("source", "Unknown")
    section = ctx.get("section", "")
    snippet = ctx.get("content", "")[:300]
    score = ctx.get("score", 0.0)

    st.markdown(
        f"**[{index}]** `{source}` — *{section}* (relevance: {score:.3f})\n\n> {snippet}..."
    )
    st.divider()
