"""Human approval node using native LangGraph interrupt() for HiTL.

This replaces the custom approval service with LangGraph's built-in
interrupt() mechanism for cleaner, more idiomatic human-in-the-loop.
"""

from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt

from src.agents.state import ApprovalState, EmailAgentState
from src.api.models.agent import AgentEvent
from src.api.models.approval import ActionType, ApprovalStatus, PendingAction
from src.core.observability.logging import get_logger
from src.core.user_context import resolve_user_id_from_config

logger = get_logger(__name__)


def _build_interrupt_info(pending_actions: list[PendingAction]) -> dict[str, Any]:
    """Build structured interrupt payload for human approval."""
    actions_info = []
    for i, action in enumerate(pending_actions, 1):
        actions_info.append({
            "index": i,
            "action_type": action.action_type,
            "description": action.description,
            "agent_reasoning": action.agent_reasoning,
            "payload": action.payload,
        })
    return {
        "actions": actions_info,
        "question": (
            "Please review the following actions. "
            "Respond with: approve, reject, or modify (with changes)."
        ),
    }


async def human_approval_node(state: EmailAgentState, config: RunnableConfig) -> dict:
    """Pause execution and wait for human approval using native interrupt().

    This node collects all pending actions, registers them with the ApprovalService
    for persistence, then uses LangGraph's interrupt() to pause the workflow
    until a human decision is received.

    The interrupt expects a structured dict with:
    - "decision": "approve" | "reject" | "modify"
    - "feedback": optional feedback string
    - "modifications": optional dict of modifications
    """
    pending = state.get("pending_actions", [])
    thread_id = config["configurable"].get("thread_id", "")
    user_id = resolve_user_id_from_config(config)

    logger.info(
        "human_approval_node_entering",
        thread_id=thread_id,
        user_id=user_id,
        pending_action_count=len(pending),
        action_types=[a.action_type.value for a in pending],
    )

    if not pending:
        logger.warning(
            "no_actions_to_approve",
            thread_id=thread_id,
        )
        return {"approved": True, "current_node": "human_approval"}

    # Register pending actions with ApprovalService for persistence
    # This ensures the approval decision API can find them even after restarts
    approval_service = config["configurable"].get("approval_service")
    if approval_service:
        for action in pending:
            # Only register if not already in the approval service
            existing = await approval_service.get_action(action.id, user_id=user_id)
            if not existing:
                await approval_service.submit_for_approval(
                    action_id=action.id,
                    action_type=action.action_type,
                    description=action.description,
                    payload=action.payload,
                    reasoning=action.agent_reasoning,
                    thread_id=action.thread_id or thread_id,
                    user_id=action.user_id or user_id,
                )
                logger.info(
                    "action_registered_with_approval_service",
                    action_id=action.id,
                    thread_id=thread_id,
                )
            else:
                logger.debug(
                    "action_already_registered",
                    action_id=action.id,
                )
    else:
        logger.warning(
            "approval_service_not_available",
            thread_id=thread_id,
        )

    # Build structured interrupt payload
    interrupt_info = _build_interrupt_info(pending)

    logger.info(
        "workflow_paused_waiting_for_human",
        thread_id=thread_id,
        user_id=user_id,
        pending_action_count=len(pending),
    )

    # Use native interrupt() — this pauses the workflow
    # The resume value comes from the API when the human decides
    answer = interrupt(interrupt_info)

    logger.info(
        "human_response_received",
        thread_id=thread_id,
        answer_type=type(answer).__name__,
    )

    # Handle structured response (dict) or fallback to string parsing
    if isinstance(answer, dict):
        decision = answer.get("decision", "approve").strip().lower()
        feedback = answer.get("feedback", "")
        modifications = answer.get("modifications", {})
    else:
        # Fallback: parse raw string
        decision_text = str(answer).strip().lower()
        modifications: dict[str, Any] = {}
        if "reject" in decision_text:
            decision = "reject"
            feedback = decision_text
        elif "modify" in decision_text:
            decision = "modify"
            feedback = decision_text
        else:
            decision = "approve"
            feedback = "Approved"

    # Map decision to status
    if decision == "reject":
        status = ApprovalStatus.REJECTED
        approved = False
    elif decision == "modify":
        status = ApprovalStatus.MODIFIED
        approved = True
    else:
        status = ApprovalStatus.APPROVED
        approved = True

    # Apply modifications to pending actions (regardless of decision status)
    # User can approve with modifications, or modify without explicit "modify" status
    if modifications:
        for action in pending:
            if action.action_type == ActionType.SEND_REPLY:
                if "body" in modifications:
                    action.payload["body"] = modifications["body"]
                elif "draft_reply" in modifications:
                    action.payload["body"] = modifications["draft_reply"]
            for key, value in modifications.items():
                if key not in ("body", "draft_reply"):
                    action.payload[key] = value
        logger.info(
            "actions_modified_by_human",
            action_count=len(pending),
            modifications=modifications,
        )

    event = AgentEvent(
        agent_name="human_approval",
        event_type="human_decision_received",
        message=f"Human decision: {status}",
        metadata={"decision": status, "feedback": feedback, "action_count": len(pending)},
    )

    logger.info(
        "human_approval_completed",
        decision=status,
        feedback=feedback,
        action_count=len(pending),
        thread_id=thread_id,
        user_id=user_id,
        approval_state=ApprovalState.APPROVED if approved else ApprovalState.REJECTED,
    )

    return {
        "approval_state": ApprovalState.APPROVED if approved else ApprovalState.REJECTED,
        "approved": approved,  # backward compat
        "events": [event],
        "current_node": "human_approval",
    }
