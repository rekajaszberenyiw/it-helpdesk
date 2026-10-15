"""Email routes with streaming support."""

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import StreamingResponse

from src.api.models.agent import WorkflowStatus
from src.api.models.email import (
    Email,
    IncomingEmailRequest,
)
from src.core.dependencies import (
    get_email_service,
    get_request_user_id,
    get_workflow_runner,
    get_workflow_streamer,
)
from src.core.observability.logging import get_logger
from src.services.email_service import EmailService

logger = get_logger(__name__)

router = APIRouter(prefix="/emails", tags=["emails"])


@router.get("/inbox", response_model=list[Email])
async def get_inbox(
    http_request: Request,
    x_user_id: str | None = Header(
        None, alias="X-User-ID",
        description="User identity for email isolation",
    ),
    limit: int = 50,
    email_service: EmailService = Depends(get_email_service),
):
    """Fetch emails from inbox (filtered by user)."""
    return await email_service.fetch_inbox(
        limit=limit,
        user_id=x_user_id or get_request_user_id(http_request),
    )


@router.get("/{email_id}", response_model=Email | None)
async def get_email(
    email_id: str,
    http_request: Request,
    x_user_id: str | None = Header(
        None, alias="X-User-ID",
        description="User identity for email isolation",
    ),
    email_service: EmailService = Depends(get_email_service),
):
    """Get a specific email by ID (filtered by user)."""
    return await email_service.get_email(
        email_id,
        user_id=x_user_id or get_request_user_id(http_request),
    )


@router.post("/process", response_model=WorkflowStatus)
async def process_email(
    request: IncomingEmailRequest,
    http_request: Request,
    x_user_id: str | None = Header(
        None, alias="X-User-ID",
        description="User identity for workflow isolation",
    ),
    run_workflow=Depends(get_workflow_runner),
):
    """Process an incoming email through the full agent workflow."""
    return await run_workflow(
        email=request.email,
        user_id=x_user_id or get_request_user_id(http_request),
    )


@router.post("/process/stream")
async def process_email_stream(
    request: IncomingEmailRequest,
    http_request: Request,
    x_user_id: str | None = Header(
        None, alias="X-User-ID",
        description="User identity for workflow isolation",
    ),
    stream_workflow=Depends(get_workflow_streamer),
):
    """Process an email with real-time SSE streaming (Task 2)."""
    stream_fn = stream_workflow
    user_id = x_user_id or get_request_user_id(http_request)

    async def event_stream():
        async for event in stream_fn(email=request.email, user_id=user_id):
            yield f"data: {event.model_dump_json()}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache"},
    )
