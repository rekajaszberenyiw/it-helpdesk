"""Triage Worker - Classifies IT helpdesk queries using LLM.

Determines issue category and priority for IT helpdesk tickets.
This is a pure read-only operation (no side effects).
"""

import time

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field

from src.agents.prompts.loader import render_prompt
from src.agents.state import ITHelpdeskState
from src.agents.supervisor.prompts import TRIAGE_SYSTEM_PROMPT
from src.api.models.agent import AgentEvent
from src.core.observability.logging import get_logger
from src.core.user_context import resolve_user_id_from_config

logger = get_logger(__name__)


class TriageResult(BaseModel):
    """Structured triage result for IT helpdesk queries."""
    category: str = Field(
        description="Category of the IT issue (e.g., password_reset, vpn_connectivity)"
    )
    priority: str = Field(
        description="Priority level: LOW, MEDIUM, HIGH, or CRITICAL"
    )
    reasoning: str = Field(
        description="Brief explanation of the classification"
    )


class TriageWorker:
    """Worker agent that triages IT helpdesk queries using LLM."""

    CATEGORIES = [
        "password_reset", "vpn_connectivity", "hardware_request",
        "software_installation", "email_issue", "network_issue",
        "account_access", "printer_issue", "security_incident",
        "other"
    ]

    def __init__(self, llm):
        self._structured_llm = llm.with_structured_output(TriageResult)

    async def invoke(self, state: ITHelpdeskState, config: RunnableConfig) -> dict:
        """Run the triage worker.

        Args:
            state: Current workflow state
            config: Runnable config with LLM and dependencies

        Returns:
            Dict with issue_category, priority, and event
        """
        start_time = time.time()
        query = state.get("user_query", "")
        if not query:
            return {
                "errors": ["No user query provided for triage"],
                "issue_category": "other",
                "priority": "LOW",
            }

        user_id = resolve_user_id_from_config(config)
        thread_id = config["configurable"].get("thread_id", "")

        # Build prompt from templates
        system_prompt = TRIAGE_SYSTEM_PROMPT
        user_prompt = render_prompt(
            "supervisor_triage", "user",
            user_query=query,
        )

        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt),
        ]

        try:
            triage_result = await self._structured_llm.ainvoke(messages)

            duration = time.time() - start_time
            event = AgentEvent(
                agent_name="triage",
                event_type="classification_complete",
                message=f"Query classified as {triage_result.category} ({triage_result.priority})",
                metadata={
                    "category": triage_result.category,
                    "priority": triage_result.priority,
                    "reasoning": triage_result.reasoning,
                    "user_id": user_id,
                    "thread_id": thread_id,
                    "duration_ms": int(duration * 1000),
                },
            )

            logger.info(
                "triage_complete",
                category=triage_result.category,
                priority=triage_result.priority,
                user_id=user_id,
                thread_id=thread_id,
                duration_ms=int(duration * 1000),
            )

            return {
                "issue_category": triage_result.category,
                "priority": triage_result.priority,
                "events": [event],
                "current_node": "triage",
            }

        except Exception as e:
            logger.error("triage_failed", error=str(e))
            return {
                "errors": [f"Triage failed: {e}"],
                "issue_category": "other",
                "priority": "LOW",
            }