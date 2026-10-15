"""Supervisor Agent - LLM-based orchestrator that routes to workers.

The Supervisor pattern uses an LLM to decide which worker agent should run next,
based on the current state and the results of previous workers.

This replaces the hardcoded routing logic with intelligent, context-aware decisions.
"""

from enum import StrEnum

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field

from src.agents.state import EmailAgentState
from src.agents.supervisor.prompts import SUPERVISOR_SYSTEM_PROMPT
from src.api.models.agent import AgentEvent
from src.api.models.approval import ApprovalStatus
from src.core.observability.logging import get_logger
from src.core.user_context import resolve_user_id_from_config

logger = get_logger(__name__)


class NextWorker(StrEnum):
    """Possible next workers the supervisor can route to."""
    TRIAGE = "triage"
    COMPOSE = "compose"
    SCHEDULE = "schedule"
    SUMMARIZE = "summarize"
    HUMAN_APPROVAL = "human_approval"
    DONE = "done"


class SupervisorDecision(BaseModel):
    """Structured decision from the supervisor LLM."""
    next_worker: NextWorker
    reasoning: str = Field(description="Why this worker was chosen")


class SupervisorAgent:
    """LLM-based supervisor that routes to worker agents."""

    def __init__(self, llm):
        self._llm = llm.with_structured_output(SupervisorDecision)

    def _build_state_summary(self, state: EmailAgentState) -> str:
        """Build a concise summary of the current workflow state."""
        lines = []

        # Email info
        if state.get("email"):
            email = state["email"]
            lines.append(f"Email: '{email.subject}' from {email.from_address.email}")
            lines.append(f"Thread has {len(state.get('thread_emails', []))} messages")

        # Current results - explicitly state what EXISTS and what's MISSING
        has_triage = state.get("triage_result") is not None
        has_summary = state.get("summary") is not None
        has_draft = state.get("draft_reply") is not None
        
        # Only count PENDING actions (not approved/rejected ones)
        all_actions = state.get("pending_actions", [])
        pending_actions = [a for a in all_actions if a.status == ApprovalStatus.PENDING]
        has_actions = bool(pending_actions)

        lines.append("State checklist:")
        lines.append(f"  triage_result: {'EXISTS' if has_triage else 'MISSING'}")
        lines.append(f"  summary: {'EXISTS' if has_summary else 'MISSING'}")
        lines.append(f"  draft_reply: {'EXISTS' if has_draft else 'MISSING'}")
        lines.append(f"  pending_actions: {'EXISTS ({len(pending_actions)} pending)' if has_actions else 'MISSING'}")

        if has_triage:
            t = state["triage_result"]
            lines.append(f"Triage: {t.assigned_priority} priority, labels: {[l.value for l in t.assigned_labels]}")

        if has_summary:
            lines.append(f"Summary: {state['summary'].summary[:100]}...")

        if has_draft:
            lines.append(f"Draft: confidence={state['draft_reply'].confidence:.2f}")

        if has_actions:
            lines.append(f"Pending actions: {len(pending_actions)}")
            for a in pending_actions:
                lines.append(f"  - {a.action_type.value}: {a.description} (status: {a.status.value})")

        if state.get("approval_state"):
            approval = state["approval_state"]
            approval_val = approval.value if hasattr(approval, "value") else approval
            lines.append(f"Approval state: {approval_val}")

        if state.get("errors"):
            lines.append(f"Errors: {state['errors']}")

        return "\n".join(lines) if lines else "No state information available."

    async def decide(self, state: EmailAgentState, config: RunnableConfig) -> dict:
        """Decide which worker should run next.
        
        Args:
            state: Current workflow state
            config: Runnable config with LLM and other dependencies
        
        Returns:
            Dict with next_worker, reasoning, and event
        """
        user_id = resolve_user_id_from_config(config)
        state_summary = self._build_state_summary(state)

        # Build conversation for the supervisor LLM
        messages = [
            SystemMessage(content=SUPERVISOR_SYSTEM_PROMPT),
            HumanMessage(
                content=f"Current workflow state:\n\n{state_summary}\n\nDecide which worker should run next."
            ),
        ]

        try:
            decision = await self._llm.ainvoke(messages)

            event = AgentEvent(
                agent_name="supervisor",
                event_type="routing_decision",
                message=f"Routing to: {decision.next_worker.value}",
                metadata={
                    "next_worker": decision.next_worker.value,
                    "reasoning": decision.reasoning,
                    "user_id": user_id,
                },
            )

            logger.info(
                "supervisor_decision",
                next_worker=decision.next_worker.value,
                reasoning=decision.reasoning,
                user_id=user_id,
            )

            return {
                "next_worker": decision.next_worker.value,
                "supervisor_reasoning": decision.reasoning,
                "events": [event],
                "current_node": "supervisor",
            }

        except Exception as e:
            logger.error("supervisor_decision_failed", error=str(e))
            # Return error state - let the workflow handle it
            return {
                "next_worker": "done",
                "supervisor_reasoning": f"Supervisor LLM failed: {e}",
                "events": [],
                "current_node": "supervisor",
                "errors": [f"Supervisor decision failed: {e}"],
            }