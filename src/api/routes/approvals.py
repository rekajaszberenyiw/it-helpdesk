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
from src.services.approval_service import ApprovalService

logger = get_logger(__name__)

router = APIRouter(prefix="/approvals", tags=["approvals"])


@router.get("/pending", response_model=list[PendingAction])
async def get_pending_approvals(
    request: Request,
    x_user_id: str | None = Header(
        None, alias="X-User-ID",
        description="User identity for approval isolation",
    ),
    approval_service: ApprovalService = Depends(get_approval_service),
):
    """Get all actions pending human approval."""
    return await approval_service.get_pending_actions(
        user_id=x_user_id or get_request_user_id(request)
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
    """Approve, reject, or modify a pending action.

    If resume_workflow=True, this will also resume the interrupted LangGraph
    workflow from the human_approval node using the thread_id stored in the action.
    """
    # Get the action to find its thread_id
    request_user_id = x_user_id or get_request_user_id(request)
    action = await approval_service.get_action(decision.action_id, user_id=request_user_id)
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
    if decision.resume_workflow and action.thread_id:
        try:
            container = get_container()
            workflow = container.compiled_workflow
            # Resume from interrupt with structured decision using Command
            resume_value = {
                "decision": decision.status.value,
                "feedback": decision.feedback,
                "modifications": decision.modifications,
            }
            # Build full config with all dependencies (LLM, memory, clients, etc.)
            settings = get_settings()
            config = build_workflow_config(
                container,
                settings,
                action.thread_id,
                user_id=action.user_id,
            )
            # Use Command(resume=...) to continue from the interrupt()
            result = await workflow.ainvoke(
                Command(resume=resume_value),
                config=config,
            )
            logger.info(
                "workflow_resumed",
                thread_id=action.thread_id,
                decision=decision.status.value,
                final_node=result.get("current_node", ""),
            )
        except Exception as e:
            logger.error("workflow_resume_failed", error=str(e), thread_id=action.thread_id)
            # Don't fail the decision if resume fails

    return response
