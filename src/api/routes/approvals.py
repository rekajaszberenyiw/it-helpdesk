from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from langgraph.types import Command

from src.api.models.approval import (
    ApprovalDecision,
    ApprovalResponse,
    ApprovalStatus,
    PendingAction,
)
from src.core.config import get_settings
from src.core.dependencies import (
    build_workflow_config,
    get_approval_service,
    get_container,
    get_request_user_id,
)
from src.core.observability.logging import get_logger
from src.memory.models import ConversationEntry
from src.services.approval_service import ApprovalService

logger = get_logger(__name__)

router = APIRouter(prefix="/approvals", tags=["approvals"])


@router.get("/pending", response_model=list[PendingAction])
async def get_pending_approvals(
    request: Request,
    all_users: bool = False,
    x_user_id: str | None = Header(
        None, alias="X-User-ID",
        description="User identity for approval isolation",
    ),
    approval_service: ApprovalService = Depends(get_approval_service),
):
    """Get actions pending human approval (all_users=true for the admin dashboard)."""
    return await approval_service.get_pending_actions(
        user_id=x_user_id or get_request_user_id(request),
        all_users=all_users,
    )


@router.get("/{action_id}", response_model=PendingAction | None)
async def get_action(
    action_id: str,
    request: Request,
    x_user_id: str | None = Header(
        None, alias="X-User-ID",
        description="User identity for approval isolation",
    ),
    approval_service: ApprovalService = Depends(get_approval_service),
):
    """Get details of a specific pending action."""
    action = await approval_service.get_action(
        action_id, user_id=x_user_id or get_request_user_id(request)
    )
    if not action:
        raise HTTPException(status_code=404, detail="Action not found")
    return action


@router.post("/decide", response_model=ApprovalResponse)
async def decide_action(
    decision: ApprovalDecision,
    request: Request,
    x_user_id: str | None = Header(
        None, alias="X-User-ID",
        description="User identity for approval isolation",
    ),
    approval_service: ApprovalService = Depends(get_approval_service),
):
    """Approve, reject, or modify a pending IT action.

    If resume_workflow=True, this will also resume the interrupted LangGraph
    workflow from the human_approval node using the thread_id stored in the action.
    Supports IT actions: create_it_service_ticket, send_security_alert_email.
    """
    # An admin decides on any user's action, so the lookup is by id only.
    action = await approval_service.get_action(decision.action_id)
    if not action:
        return ApprovalResponse(
            action_id=decision.action_id,
            status=ApprovalStatus.REJECTED,
            executed=False,
            message="Action not found",
        )

    # Make the decision in the approval service
    response = await approval_service.decide(decision)

    # If requested and there's a thread_id, resume the LangGraph workflow
    if not (decision.resume_workflow and action.thread_id):
        return response

    resume_value = {
        "decision": decision.status.value,
        "feedback": decision.feedback,
        "modifications": decision.modifications,
    }
    try:
        container = get_container()
        # Build full config with all dependencies (LLM, memory, clients, etc.)
        config = build_workflow_config(
            container,
            get_settings(),
            action.thread_id,
            user_id=action.user_id,
        )
        # Use Command(resume=...) to continue from the interrupt()
        result = await container.compiled_workflow.ainvoke(
            Command(resume=resume_value),
            config=config,
        )
    except Exception as e:
        logger.error("workflow_resume_failed", error=str(e), thread_id=action.thread_id)
        await _record_chat_outcome(
            action.chat_thread_id,
            "A jóváhagyás rögzítve lett, de a művelet végrehajtása nem sikerült.",
        )
        return response.model_copy(update={
            "executed": False,
            "message": f"Decision saved, but the workflow could not be resumed: {e}",
        })

    # A rejected action never reaches execute, so any execution_result in state is stale.
    execution_result = (
        {} if decision.status == ApprovalStatus.REJECTED
        else result.get("execution_result") or {}
    )
    logger.info(
        "workflow_resumed",
        thread_id=action.thread_id,
        decision=decision.status.value,
        final_node=result.get("current_node", ""),
        execution_status=execution_result.get("status", ""),
    )
    await _record_chat_outcome(
        action.chat_thread_id,
        _chat_outcome_text(decision.status, execution_result),
    )
    return response.model_copy(update={
        "executed": execution_result.get("status") == "executed",
        "message": _outcome_message(decision.status, execution_result),
        "execution_result": execution_result or None,
    })


def _outcome_message(status: ApprovalStatus, execution_result: dict[str, Any]) -> str:
    """Admin-facing summary of what the resumed workflow did."""
    if status == ApprovalStatus.REJECTED:
        return "Action rejected; nothing was executed."
    result_status = execution_result.get("status")
    if result_status == "executed":
        return f"Action executed: {execution_result.get('result', '')}"
    if result_status == "failed":
        return f"Action failed: {execution_result.get('error', 'unknown error')}"
    return "Action approved, but no executable action was found."


def _chat_outcome_text(status: ApprovalStatus, execution_result: dict[str, Any]) -> str:
    """Employee-facing chat message describing the approval outcome."""
    if status == ApprovalStatus.REJECTED:
        return "A javasolt műveletet elutasították, ezért nem történt végrehajtás."
    result_status = execution_result.get("status")
    if result_status == "executed":
        return f"A jóváhagyott művelet végrehajtva: {execution_result.get('result', '')}"
    if result_status == "failed":
        error = execution_result.get("error", "ismeretlen hiba")
        return f"A jóváhagyott művelet sikertelen: {error}"
    return "A jóváhagyott művelet nem futott le."


async def _record_chat_outcome(chat_thread_id: str, text: str) -> None:
    """Append the approval outcome to the chat history so the employee sees it."""
    if not chat_thread_id:
        return
    try:
        await get_container().short_term_memory.add_entry(
            chat_thread_id,
            ConversationEntry(role="assistant", content=text),
        )
    except Exception as e:
        logger.warning("approval_outcome_history_failed", error=str(e), thread_id=chat_thread_id)
