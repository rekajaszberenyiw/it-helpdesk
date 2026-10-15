"""Execute node: performs approved actions (send email, schedule follow-ups).

This node runs after human approval to actually execute the pending actions
that were approved by the user.
"""

import time

from langchain_core.runnables import RunnableConfig

from src.agents.state import EmailAgentState
from src.api.models.agent import AgentEvent
from src.api.models.approval import ActionType, ApprovalStatus
from src.core.observability.logging import get_logger
from src.core.observability.metrics import AGENT_DURATION, AGENT_INVOCATIONS
from src.memory.models import ContactInfo

logger = get_logger(__name__)


async def execute_node(state: EmailAgentState, config: RunnableConfig) -> dict:
    """Execute all approved pending actions."""
    start = time.time()
    pending = state.get("pending_actions", [])
    email = state.get("email")
    thread_id = config["configurable"].get("thread_id", "")

    logger.info(
        "execute_node_entering",
        thread_id=thread_id,
        pending_action_count=len(pending),
        action_types=[a.action_type.value for a in pending],
    )

    if not pending:
        logger.warning("execute_node_no_actions", thread_id=thread_id)
        return {"current_node": "execute"}

    # Get services from config
    email_client = config["configurable"].get("email_client")
    calendar_client = config["configurable"].get("calendar_client")

    executed_actions = []
    failed_actions = []

    # Get user_id from first action (all actions in a workflow share the same user)
    user_id = pending[0].user_id if pending else ""

    for action in pending:
        # Skip rejected actions
        if action.status == ApprovalStatus.REJECTED:
            logger.info(
                "skipping_rejected_action",
                action_id=action.id,
                thread_id=thread_id,
            )
            continue

        logger.info(
            "executing_action",
            action_id=action.id,
            action_type=action.action_type.value,
            thread_id=thread_id,
        )

        try:
            if action.action_type == ActionType.SEND_REPLY:
                if email_client and email:
                    payload = action.payload
                    body = payload.get("body", "")
                    email_id = payload.get("email_id", email.id)
                    logger.info(
                        "send_reply_email_content",
                        email_id=email_id,
                        to=email.from_address.email if email else "",
                        subject=email.subject if email else "",
                        body_preview=body[:200] + ("..." if len(body) > 200 else ""),
                    )
                    sent_id = await email_client.reply_to_email(email_id, body, user_id=user_id)
                    if sent_id:
                        # Apply triage labels if available
                        triage = state.get("triage_result")
                        if triage:
                            await email_client.apply_labels(email_id, triage.assigned_labels, user_id=user_id)
                            await email_client.set_priority(email_id, triage.assigned_priority, user_id=user_id)
                        await email_client.mark_read(email_id, user_id=user_id)
                        executed_actions.append(action.id)
                        logger.info("reply_sent", email_id=email_id, sent_id=sent_id)
                    else:
                        failed_actions.append((action.id, "Failed to send reply"))

            elif action.action_type == ActionType.SCHEDULE_FOLLOWUP:
                if calendar_client:
                    from datetime import UTC, datetime, timedelta

                    payload = action.payload

                    # Handle both explicit time and hours-based scheduling
                    if "follow_up_time" in payload and payload["follow_up_time"]:
                        follow_up_time = datetime.fromisoformat(payload["follow_up_time"])
                    else:
                        hours = payload.get("follow_up_hours", 72)
                        follow_up_time = datetime.now(UTC) + timedelta(hours=hours)

                    task_id = await calendar_client.schedule_followup(
                        email_id=payload.get("email_id", ""),
                        description=payload.get("description", ""),
                        follow_up_time=follow_up_time,
                        user_id=user_id,
                    )
                    executed_actions.append(action.id)
                    logger.info(
                        "followup_scheduled",
                        task_id=task_id,
                        follow_up_time=follow_up_time.isoformat(),
                    )
                else:
                    failed_actions.append((action.id, "Calendar client not available"))

            elif action.action_type == ActionType.APPLY_LABEL:
                if email_client:
                    payload = action.payload
                    email_id = payload.get("email_id", "")
                    labels = payload.get("labels", [])
                    await email_client.apply_labels(email_id, labels, user_id=user_id)
                    executed_actions.append(action.id)
                else:
                    failed_actions.append((action.id, "Email client not available"))

            else:
                logger.warning("unknown_action_type", action_type=action.action_type)
                failed_actions.append((action.id, f"Unknown action type: {action.action_type}"))

        except Exception as e:
            logger.error("action_execution_failed", action_id=action.id, error=str(e))
            failed_actions.append((action.id, str(e)))

    # Learn contact from successfully processed email
    if executed_actions and email:
        long_term_memory = config["configurable"].get("long_term_memory")
        if long_term_memory:
            try:
                await long_term_memory.store_contact(
                    user_id=user_id,
                    contact=ContactInfo(
                        email=email.from_address.email,
                        name=email.from_address.name or email.from_address.email,
                        relationship="correspondent",
                    ),
                )
            except Exception as e:
                logger.warning("contact_store_failed", error=str(e))

    duration = time.time() - start
    AGENT_INVOCATIONS.labels(agent_name="execute", status="success").inc()
    AGENT_DURATION.labels(agent_name="execute").observe(duration)

    event = AgentEvent(
        agent_name="execute",
        event_type="actions_executed",
        message=f"Executed {len(executed_actions)} actions, {len(failed_actions)} failed",
        metadata={
            "executed_count": len(executed_actions),
            "failed_count": len(failed_actions),
            "executed_actions": executed_actions,
            "failed_actions": failed_actions,
            "duration_ms": int(duration * 1000),
        },
    )

    logger.info(
        "execute_node_completed",
        thread_id=thread_id,
        executed=len(executed_actions),
        failed=len(failed_actions),
        duration_ms=int(duration * 1000),
    )

    result = {
        "pending_actions": [],  # Clear all actions — they've been processed
        "events": [event],
        "current_node": "execute",
    }

    if failed_actions:
        result["error"] = f"{len(failed_actions)} actions failed: {failed_actions}"

    return result
