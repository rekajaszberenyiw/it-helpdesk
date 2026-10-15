"""Email service: business logic layer for email operations."""

from src.api.models.email import (
    Email,
    EmailThread,
    EmailTriageResult,
)
from src.core.observability.logging import get_logger
from src.tools.email_client import EmailClient

logger = get_logger(__name__)


class EmailService:
    """Coordinates email operations between agents and the email client."""

    def __init__(self, email_client: EmailClient) -> None:
        self._client = email_client

    async def fetch_inbox(self, limit: int = 50, user_id: str | None = None) -> list[Email]:
        return await self._client.fetch_inbox(limit=limit, user_id=user_id)

    async def get_email(self, email_id: str, user_id: str | None = None) -> Email | None:
        return await self._client.get_email(email_id, user_id=user_id)

    async def get_thread(self, thread_id: str, user_id: str | None = None) -> EmailThread | None:
        return await self._client.get_thread(thread_id, user_id=user_id)

    async def apply_triage_result(self, result: EmailTriageResult, user_id: str | None = None) -> bool:
        success = await self._client.apply_labels(result.email_id, result.assigned_labels, user_id=user_id)
        if success:
            await self._client.set_priority(result.email_id, result.assigned_priority, user_id=user_id)
        return success

    async def send_reply(self, email_id: str, body: str, user_id: str | None = None) -> str | None:
        return await self._client.reply_to_email(email_id, body, user_id=user_id)
