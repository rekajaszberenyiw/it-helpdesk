"""Action Composer Worker - Composes draft responses and determines side-effect actions.

Composes a helpful response to the user's IT query and determines whether
a side-effect action is needed (support ticket or security alert email).
This is the key "Side-Effect Gate" node — if an action is proposed, the graph
pauses at `human_approval_node` via `interrupt()`.
"""

import time

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field

from src.agents.prompts.loader import render_prompt
from src.agents.state import ITHelpdeskState
from src.agents.supervisor.prompts import COMPOSE_SYSTEM_PROMPT
from src.api.models.agent import AgentEvent
from src.core.observability.logging import get_logger
from src.core.user_context import resolve_user_id_from_config

logger = get_logger(__name__)

# Names of the MCP tools that execute approved actions.
ALLOWED_ACTIONS = frozenset({"create_it_service_ticket", "send_security_alert_email"})


class ProposedAction(BaseModel):
    """A proposed side-effect action that requires human approval."""
    action_type: str = Field(
        description="Type of action: create_it_service_ticket or send_security_alert_email"
    )
    description: str = Field(
        description="Human-readable description of what the action will do"
    )
    payload: dict = Field(
        default={},
        description="Parameters for the action (e.g., ticket subject, email recipient)"
    )


class ComposerResult(BaseModel):
    """Structured result from the action composer."""
    draft_response: str = Field(
        description="The draft response to present to the user"
    )
    proposed_action: ProposedAction | None = Field(
        default=None,
        description=(
            "If an external action is required, specify action_type, description, and payload. "
            "If NO action is needed (just answering a question), set to null."
        ),
    )


COMPOSER_FALLBACK_DRAFT = (
    "I could not prepare a complete answer for this request. "
    "Please try again later or contact IT support directly."
)


class ActionComposerWorker:
    """Worker agent that composes draft responses and proposes actions."""

    def __init__(self, llm):
        self._structured_llm = llm.with_structured_output(ComposerResult)

    async def invoke(self, state: ITHelpdeskState, config: RunnableConfig) -> dict:
        """Run the action composer worker.

        Args:
            state: Current workflow state
            config: Runnable config with LLM and dependencies

        Returns:
            Dict with draft_response and proposed_action
        """
        start_time = time.time()
        query = state.get("user_query", "")
        if not query:
            return {
                "draft_response": COMPOSER_FALLBACK_DRAFT,
                "errors": ["No user query provided for action composer"],
            }

        user_id = resolve_user_id_from_config(config)
        thread_id = config["configurable"].get("thread_id", "")
        user_name = state.get("user_name") or config["configurable"].get("user_name", "User")

        # Gather context from state
        rag_answer = state.get("rag_answer") or "(none)"
        request_type = state.get("request_type") or "question"
        category = state.get("issue_category") or "unknown"
        priority = state.get("priority") or "LOW"

        # Build context text from RAG excerpts
        rag_context = state.get("rag_context", [])
        if isinstance(rag_context, list) and rag_context:
            context_text = "\n".join([str(c) for c in rag_context])
        else:
            context_text = str(rag_context)

        # Build prompt from templates
        system_prompt = COMPOSE_SYSTEM_PROMPT
        user_prompt = render_prompt(
            "supervisor_compose", "user",
            user_query=query,
            request_type=request_type,
            category=category,
            priority=priority,
            rag_answer=rag_answer,
            context_text=context_text,
            user_name=user_name,
        )

        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt),
        ]

        try:
            result = await self._structured_llm.ainvoke(messages)

            draft_response = result.draft_response
            # Convert ProposedAction model to dict for state storage
            proposed_action = (
                result.proposed_action.model_dump() if result.proposed_action else None
            )

            if proposed_action and proposed_action.get("action_type") not in ALLOWED_ACTIONS:
                logger.warning(
                    "action_composer_unsupported_action",
                    action_type=proposed_action.get("action_type"),
                )
                proposed_action = None

            # Rule-based fallback: if category demands an action but LLM didn't propose one
            if proposed_action is None:
                proposed_action = self._fallback_action(category, priority, query)

            duration = time.time() - start_time
            event = AgentEvent(
                agent_name="action_composer",
                event_type="response_composed",
                message=f"Draft composed, action proposed: {proposed_action is not None}",
                metadata={
                    "category": category,
                    "priority": priority,
                    "user_id": user_id,
                    "thread_id": thread_id,
                    "has_proposed_action": proposed_action is not None,
                    "duration_ms": int(duration * 1000),
                },
            )

            logger.info(
                "action_composer_complete",
                category=category,
                priority=priority,
                user_id=user_id,
                thread_id=thread_id,
                has_proposed_action=proposed_action is not None,
                duration_ms=int(duration * 1000),
            )

            return {
                "draft_response": draft_response,
                "proposed_action": proposed_action,
                "events": [event],
                "current_node": "action_composer",
            }

        except Exception as e:
            logger.error("action_composer_failed", error=str(e))
            # Even on LLM failure, apply rule-based fallback for actionable categories
            fallback_action = self._fallback_action(category, priority, query)
            if fallback_action:
                return {
                    "draft_response": (
                        f"I've identified this as a {category} issue with {priority} priority. "
                        "A support action has been proposed for admin review."
                    ),
                    "proposed_action": fallback_action,
                    "current_node": "action_composer",
                }
            return {
                "draft_response": COMPOSER_FALLBACK_DRAFT,
                "errors": [f"Action composer failed: {e}"],
                "current_node": "action_composer",
            }

    @staticmethod
    def _fallback_action(category: str, priority: str, query: str) -> dict | None:
        """Deterministic fallback; payload keys match the MCP tool arguments."""
        category_lower = category.lower() if category else ""
        priority_upper = priority.upper() if priority else "LOW"

        if category_lower == "security_incident":
            return {
                "action_type": "send_security_alert_email",
                "description": f"Send a security alert to SecOps: {query[:80]}",
                "payload": {
                    "subject": f"Security incident: {query[:60]}",
                    "description": query[:500],
                    "severity": priority_upper,
                },
            }

        ticket_category = {
            "account_access": "other",
            "access_request": "other",
            "hardware_request": "hardware_request",
        }.get(category_lower)
        if ticket_category or priority_upper in ("CRITICAL", "HIGH"):
            return {
                "action_type": "create_it_service_ticket",
                "description": f"Create an IT Service Desk ticket: {query[:80]}",
                "payload": {
                    "title": query[:80],
                    "category": ticket_category or category_lower or "other",
                    "priority": priority_upper,
                    "description": query[:500],
                },
            }
        return None