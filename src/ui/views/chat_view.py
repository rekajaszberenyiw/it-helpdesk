"""User chat view — submit messages and display responses with streaming."""

import json

import requests
import streamlit as st

from src.ui.client import api
from src.ui.components.chat import (
    WORKFLOW_NODE_LABELS,
    format_tool_call,
    render_message,
    render_tool_calls,
)
from src.ui.config import BACKEND_URL
from src.ui.state import init_chat_state, new_conversation


def render_chat_view() -> None:
    """Render the full user chat view."""
    st.header("💬 IT Helpdesk Chat")
    st.caption("Ask IT questions — the agent will triage, search policies, and draft responses.")

    # Initialize chat state
    init_chat_state()

    # Restore chat history from backend on page refresh
    if not st.session_state.messages and st.session_state.thread_id:
        history = api.get_chat_history(
            st.session_state.thread_id, st.session_state.user_id or "employee-001"
        )
        if history:
            st.session_state.messages = history

    # Process pending query (set by chat_input on previous run)
    pending_query = st.session_state.pop("pending_query", None)

    # Display conversation history (always first)
    for msg in st.session_state.messages:
        render_message(msg)

    # If we have a pending query, stream the response
    if pending_query:
        _stream_response(pending_query)

    # Chat input (always show, even after streaming)
    if prompt := st.chat_input("Ask your IT question..."):
        # Add user message to history
        st.session_state.messages.append({"role": "user", "content": prompt})
        # Store pending query and rerun to process it
        st.session_state.pending_query = prompt
        st.rerun()

    # Thread info
    if st.sidebar.button("New conversation"):
        new_conversation()


def _stream_response(prompt: str) -> None:
    """Stream node lifecycle events and render a persistent status summary."""
    reasoning_steps: list[dict] = []
    tool_calls: list[dict] = []
    streamed_text = ""
    category = ""
    priority = ""
    rag_context: list[dict] = []
    proposed_action = None
    stream_error = ""
    workflow_completed = False

    with st.chat_message("assistant"):
        with st.status("Analyzing your request", expanded=True) as workflow_status:
            steps_container = st.empty()
            tools_container = st.empty()

            try:
                with requests.post(
                    f"{BACKEND_URL}/api/v1/chat/stream",
                    json={
                        "user_query": prompt,
                        "thread_id": st.session_state.thread_id,
                        "user_id": st.session_state.user_id,
                        "user_name": st.session_state.user_name or "User",
                    },
                    headers={"X-User-ID": st.session_state.user_id or "employee"},
                    timeout=(10, 600),
                    stream=True,
                ) as response:
                    response.raise_for_status()

                    for line in response.iter_lines(decode_unicode=True):
                        if not line:
                            continue
                        if isinstance(line, bytes):
                            line = line.decode("utf-8")
                        if not line.startswith("data:"):
                            continue

                        try:
                            event = json.loads(line[5:].strip())
                        except json.JSONDecodeError:
                            continue

                        event_type = event.get("event_type", event.get("type", ""))
                        data = event.get("data", {})

                        if event_type == "node_start":
                            reasoning_steps.append(
                                {
                                    "node": data.get("node_name", "unknown"),
                                    "status": "running",
                                }
                            )
                            steps_container.markdown(_format_workflow_steps(reasoning_steps))
                        elif event_type == "node_end":
                            node_name = data.get("node_name", "unknown")
                            for step in reversed(reasoning_steps):
                                if step["node"] == node_name and step["status"] == "running":
                                    step["status"] = "done"
                                    step["duration_ms"] = data.get("duration_ms", 0)
                                    break
                            steps_container.markdown(_format_workflow_steps(reasoning_steps))
                        elif event_type == "tool_result":
                            tool_calls.append(
                                {
                                    "tool": data.get("tool_name", "unknown"),
                                    "status": data.get("status", ""),
                                    "summary": data.get("result", ""),
                                    "args": data.get("args") or {},
                                }
                            )
                            tools_container.markdown(
                                "\n\n".join(format_tool_call(call) for call in tool_calls)
                            )
                        elif event_type == "content_delta":
                            streamed_text = data.get("content", streamed_text)
                        elif event_type == "generation_completed":
                            final_content = data.get("final_content") or streamed_text
                            if final_content:
                                workflow_completed = True
                                streamed_text = final_content
                            else:
                                stream_error = (
                                    "The workflow completed without returning a response."
                                )
                            category = data.get("issue_category", "") or ""
                            priority = data.get("priority", "") or ""
                            rag_context = data.get("rag_context", []) or []
                            proposed_action = data.get("proposed_action")
                            tool_calls = data.get("tool_calls") or tool_calls
                        elif event_type == "error":
                            stream_error = data.get("error", "The workflow failed.")
                            if reasoning_steps and reasoning_steps[-1]["status"] == "running":
                                reasoning_steps[-1]["status"] = "error"
                                steps_container.markdown(_format_workflow_steps(reasoning_steps))
                            break
            except requests.RequestException as error:
                stream_error = str(error)

            if stream_error:
                workflow_status.update(
                    label="Request failed",
                    state="error",
                    expanded=True,
                )
            elif workflow_completed:
                workflow_status.update(
                    label=f"Analysis complete · {len(reasoning_steps)} steps",
                    state="complete",
                    expanded=False,
                )
            else:
                stream_error = "The server closed the stream before completing the workflow."
                workflow_status.update(
                    label="Workflow did not complete",
                    state="error",
                    expanded=True,
                )

        if stream_error:
            st.error(stream_error)
            return

        if not streamed_text:
            streamed_text = "The workflow completed without returning an answer."
        st.markdown(streamed_text)

        meta_parts = []
        if category:
            meta_parts.append(f"Category: **{category}**")
        if priority:
            meta_parts.append(f"Priority: **{priority}**")
        if meta_parts:
            st.caption(" | ".join(meta_parts))

        render_tool_calls(tool_calls)

        if rag_context:
            with st.expander("Referenced IT policies and sources"):
                for index, context in enumerate(rag_context, 1):
                    source = context.get("source", "Unknown")
                    section = context.get("section", "")
                    snippet = context.get("content", "")[:300]
                    score = context.get("score", 0.0)
                    st.markdown(
                        f"**[{index}]** `{source}` — *{section}* "
                        f"(relevance: {score:.3f})\n\n> {snippet}..."
                    )

        if proposed_action:
            st.warning(
                "An IT action has been proposed and requires Admin approval. "
                "Switch to Approvals to review it."
            )

        st.session_state.messages.append(
            {
                "role": "assistant",
                "content": streamed_text,
                "category": category,
                "priority": priority,
                "rag_context": rag_context,
                "proposed_action": proposed_action,
                "reasoning_steps": reasoning_steps,
                "tool_calls": tool_calls,
            }
        )


def _format_workflow_steps(steps: list[dict]) -> str:
    """Format running LangGraph node steps for the status panel."""
    lines = []
    for step in steps:
        node = step["node"]
        label = WORKFLOW_NODE_LABELS.get(node, node.replace("_", " ").title())
        if step["status"] == "running":
            lines.append(f"◌ **{label}** — in progress")
        elif step["status"] == "error":
            lines.append(f"! **{label}** — failed")
        else:
            duration_ms = step.get("duration_ms", 0)
            duration = f" · {duration_ms / 1000:.1f}s" if duration_ms else ""
            lines.append(f"✓ {label}{duration}")
    return "\n\n".join(lines)
