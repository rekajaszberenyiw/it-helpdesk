"""Schedule Worker - Creates follow-up tasks using LLM with rule-based fallback.

Hybrid approach:
1. LLM analyzes email content for explicit time references ("next Tuesday at 10am")
2. If explicit time found → use LLM decision
3. If no explicit time → fallback to priority-based rule (critical=4h, high=24h, etc.)

Uses YAML prompt templates from src/agents/prompts/templates/.
"""

import time

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field

from src.agents.state import ApprovalState, EmailAgentState
from src.agents.supervisor.prompts import SCHEDULE_SYSTEM_PROMPT, SCHEDULE_USER_PROMPT
from src.agents.utils import sanitize_user_input
from src.api.models.agent import AgentEvent
from src.api.models.approval import ActionType, PendingAction
from src.api.models.email import EmailPriority
from src.core.observability.logging import get_logger
from src.core.user_context import resolve_user_id_from_config

logger = get_logger(__name__)


class ScheduleDecision(BaseModel):
    """Structured decision from the schedule LLM."""
    has_explicit_time: bool = Field(
        description="Whether the email contains an explicit time reference"
    )
    follow_up_hours: int = Field(
        description="Hours from now until follow-up (0 if no follow-up needed)"
    )
    reasoning: str = Field(
        description="Why this timing was chosen"
    )
    needs_followup: bool = Field(
        description="Whether a follow-up is needed at all"
    )


class ScheduleWorker:
    """Worker agent that schedules follow-ups using LLM with rule-based fallback.

    Hybrid approach:
    1. LLM analyzes email for explicit time references
    2. If found → use LLM decision
    3. If not → fallback to priority-based rule
    """

    # Default follow-up timing by priority (fallback)
    FOLLOW_UP_HOURS = {
        "critical": 4,
        "high": 24,
        "medium": 72,
        "low": 168,
    }

    def __init__(self, llm, tools: list):
        self._llm = llm.bind_tools(tools)
        self._structured_llm = llm.with_structured_output(ScheduleDecision)
        self._tools = tools
        self._tools_by_name = {t.name: t for t in tools}

    async def invoke(self, state: EmailAgentState, config: RunnableConfig) -> dict:
        """Run the schedule worker.

        Uses LLM to detect explicit time references in the email.
        Falls back to priority-based rules if no explicit time is found.

        Args:
            state: Current workflow state
            config: Runnable config with LLM, tools, and dependencies

        Returns:
            Dict with pending_actions and event
        """
        start = time.time()
        email = state.get("email")
        triage = state.get("triage_result")

        if not email or not triage:
            return {"errors": ["Missing email or triage result for scheduling"]}

        user_id = resolve_user_id_from_config(config)
        thread_id = config["configurable"].get("thread_id", "")

        # Step 1: Ask LLM to analyze email for explicit time references
        hours, timing_source = await self._determine_followup_time(email, triage)

        # Step 2: If LLM says no follow-up needed, return early
        if hours == 0:
            logger.info(
                "schedule_no_followup_needed",
                email_id=email.id,
                thread_id=thread_id,
                user_id=user_id,
            )
            return {
                "pending_actions": [],
                "events": [],
                "current_node": "schedule",
            }

        # Step 3: Create pending action
        action = PendingAction(
            user_id=user_id,
            action_type=ActionType.SCHEDULE_FOLLOWUP,
            description=f"Follow up on: {email.subject}",
            payload={
                "email_id": email.id,
                "follow_up_hours": hours,
                "description": triage.suggested_action,
            },
            agent_reasoning=(
                f"Priority: {triage.assigned_priority}. "
                f"Timing source: {timing_source}. "
                f"Follow-up in {hours}h."
            ),
            thread_id=thread_id,
        )

        # Step 4: Determine if human approval is needed
        requires_approval = triage.assigned_priority in (
            EmailPriority.CRITICAL,
            EmailPriority.HIGH,
        )
        approval_state = (
            ApprovalState.PENDING if requires_approval else ApprovalState.NOT_REQUIRED
        )

        duration = time.time() - start

        event = AgentEvent(
            agent_name="schedule",
            event_type="followup_scheduled",
            message=f"Follow-up scheduled ({hours}h, source: {timing_source})",
            metadata={
                "email_id": email.id,
                "hours": hours,
                "timing_source": timing_source,
                "requires_approval": requires_approval,
                "duration_ms": int(duration * 1000),
            },
        )

        logger.info(
            "schedule_complete",
            email_id=email.id,
            thread_id=thread_id,
            user_id=user_id,
            hours=hours,
            timing_source=timing_source,
            requires_approval=requires_approval,
        )

        return {
            "pending_actions": [action],
            "approval_state": approval_state,
            "events": [event],
            "current_node": "schedule",
        }

    async def _determine_followup_time(
        self, email, triage
    ) -> tuple[int, str]:
        """Determine follow-up timing using LLM with rule-based fallback.

        Returns:
            Tuple of (hours, source) where source is 'llm' or 'rule_fallback'.
            Hours=0 means no follow-up needed.
        """
        user_prompt = SCHEDULE_USER_PROMPT.format(
            subject=sanitize_user_input(email.subject),
            body=sanitize_user_input(email.body),
            priority=triage.assigned_priority,
            suggested_action=sanitize_user_input(triage.suggested_action),
        )

        messages = [
            SystemMessage(content=SCHEDULE_SYSTEM_PROMPT),
            HumanMessage(content=user_prompt),
        ]

        try:
            decision = await self._structured_llm.ainvoke(messages)

            if not decision.needs_followup:
                return (0, "llm")

            if decision.has_explicit_time:
                logger.info(
                    "schedule_llm_explicit_time",
                    subject=email.subject,
                    hours=decision.follow_up_hours,
                    reasoning=decision.reasoning,
                )
                return (decision.follow_up_hours, "llm")

            # Fallback: use priority-based rule
            hours = self.FOLLOW_UP_HOURS.get(triage.assigned_priority, 72)
            logger.info(
                "schedule_rule_fallback",
                subject=email.subject,
                priority=triage.assigned_priority,
                hours=hours,
            )
            return (hours, "rule_fallback")

        except Exception as e:
            logger.warning(
                "schedule_llm_failed_using_fallback",
                error=str(e),
            )
            # On LLM failure, always fall back to rules
            hours = self.FOLLOW_UP_HOURS.get(triage.assigned_priority, 72)
            return (hours, "rule_fallback")