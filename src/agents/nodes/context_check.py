"""Context check node: monitors token usage and triggers summarization.

Part of token-aware context management (Task 3).
Records workflow entry in short-term memory for session tracking.
"""

import time

from langchain_core.runnables import RunnableConfig

from src.agents.state import EmailAgentState
from src.api.models.agent import AgentEvent
from src.context.manager import calculate_context_usage_ratio, should_summarize
from src.core.config import get_settings
from src.core.observability.logging import get_logger
from src.core.observability.metrics import AGENT_DURATION, AGENT_INVOCATIONS
from src.core.user_context import resolve_user_id_from_config
from src.memory.models import ConversationEntry

logger = get_logger(__name__)


async def context_check_node(state: EmailAgentState, config: RunnableConfig) -> dict:
    """Check context window capacity AND load long-term memory from ChromaDB.

    This node serves two purposes:
    1. Monitor token usage and flag for summarization
    2. Load relevant organizational facts and contacts from ChromaDB into memory_context

    The memory_context is then available to all workers via state["memory_context"].
    """
    start = time.time()

    messages = state.get("messages", [])
    settings = get_settings()
    context_window = settings.context_window_tokens

    # Check if we need to summarize
    summarize = should_summarize(messages, None)
    ratio = calculate_context_usage_ratio(messages, context_window)

    # Record workflow entry in short-term memory for session tracking
    short_term = config["configurable"].get("short_term_memory")
    thread_id = config["configurable"].get("thread_id", "default")
    user_id = resolve_user_id_from_config(config)

    # Load long-term memory from ChromaDB into memory_context
    memory_context_parts = []
    long_term_memory = config["configurable"].get("long_term_memory")

    if long_term_memory and state.get("email"):
        email = state["email"]

        # Search for relevant contacts based on sender
        try:
            contacts = await long_term_memory.search_contacts(
                user_id=user_id,
                query=email.from_address.name or email.from_address.email,
                limit=3,
            )
            if contacts:
                contact_lines = [f"- {c.name} ({c.email}): {c.relationship}" for c in contacts]
                memory_context_parts.append("Known contacts:\n" + "\n".join(contact_lines))
        except Exception as e:
            logger.warning("contact_search_failed", error=str(e))

        # Search for relevant organizational facts based on email subject
        try:
            facts = await long_term_memory.search_facts(
                user_id=user_id,
                query=email.subject,
                limit=3,
            )
            if facts:
                fact_lines = [f"- [{f.source}] {f.fact}" for f in facts]
                memory_context_parts.append("Relevant facts:\n" + "\n".join(fact_lines))
        except Exception as e:
            logger.warning("fact_search_failed", error=str(e))

        # Load user preferences
        try:
            prefs = await long_term_memory.get_preferences(user_id=user_id)
            if prefs:
                pref_lines = [f"- {p.key}: {p.value}" for p in prefs]
                memory_context_parts.append("User preferences:\n" + "\n".join(pref_lines))
        except Exception as e:
            logger.warning("preference_load_failed", error=str(e))

    # Load recent short-term conversation history for this thread
    if short_term:
        try:
            history = await short_term.get_history(thread_id, limit=5)
            if history:
                history_lines = [f"- [{h.role}] {h.content}" for h in history]
                memory_context_parts.append(
                    "Recent conversation:\n" + "\n".join(history_lines)
                )
        except Exception as e:
            logger.warning("short_term_history_failed", error=str(e))

    # Build final memory_context string
    memory_context = "\n\n".join(memory_context_parts) if memory_context_parts else "No relevant memory found."

    # Add short-term memory entry for session tracking
    if short_term and state.get("email"):
        email = state["email"]
        await short_term.add_entry(
            session_id=thread_id,
            entry=ConversationEntry(
                role="system",
                content=f"Processing email: {email.subject} from {email.from_address.email}",
                metadata={
                    "user_id": user_id,
                    "thread_id": thread_id,
                    "workflow_id": state.get("workflow_id", ""),
                    "node": "context_check",
                },
            ),
        )

    duration = time.time() - start
    AGENT_INVOCATIONS.labels(agent_name="context_check", status="success").inc()
    AGENT_DURATION.labels(agent_name="context_check").observe(duration)

    event = AgentEvent(
        agent_name="context_check",
        event_type="context_check_complete",
        message=f"Context usage: {ratio:.1%}, memory loaded: {len(memory_context_parts)} sources",
        metadata={
            "context_ratio": round(ratio, 3),
            "memory_sources": len(memory_context_parts),
            "duration_ms": int(duration * 1000),
        },
    )

    logger.info(
        "context_check_complete",
        context_ratio=round(ratio, 3),
        should_summarize=summarize,
        memory_sources=len(memory_context_parts),
        thread_id=thread_id,
        user_id=user_id,
    )

    return {
        "should_summarize_context": summarize,
        "memory_context": memory_context,
        "step_count": 0,  # Reset step counter at workflow entry point
        "events": [event],
        "current_node": "context_check",
    }
