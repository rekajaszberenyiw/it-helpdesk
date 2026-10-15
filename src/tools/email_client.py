"""Mock email client adapter simulating a mail API (e.g., Gmail, Outlook)."""

import asyncio
import copy
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from src.api.models.email import (
    Email,
    EmailAddress,
    EmailLabel,
    EmailPriority,
    EmailThread,
)
from src.core.observability.logging import get_logger

logger = get_logger(__name__)

_FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _load_seed_emails() -> list[Email]:
    """Load seed emails from JSON fixture file."""
    seed_path = _FIXTURES_DIR / "seed_emails.json"
    with seed_path.open() as f:
        raw = json.load(f)

    now = datetime.now(UTC)
    emails = []
    for item in raw:
        emails.append(Email(
            id=item["id"],
            thread_id=item["thread_id"],
            user_id=item.get("user_id", ""),
            from_address=EmailAddress(**item["from_address"]),
            to_addresses=[EmailAddress(**a) for a in item["to_addresses"]],
            cc_addresses=[EmailAddress(**a) for a in item.get("cc_addresses", [])],
            subject=item["subject"],
            body=item["body"],
            timestamp=now + timedelta(minutes=item["timestamp_offset_minutes"]),
            labels=[EmailLabel(label) for label in item["labels"]],
        ))
    return emails


class EmailClient:
    """Mock email client implementing common mail operations."""

    def __init__(self) -> None:
        seed = _load_seed_emails()
        # Deep copy to prevent mutation of original fixture data
        self._emails: dict[str, Email] = {e.id: copy.deepcopy(e) for e in seed}
        self._sent: list[Email] = []
        self._lock = asyncio.Lock()

    async def fetch_inbox(self, limit: int = 50, user_id: str | None = None) -> list[Email]:
        logger.info("email_client_fetch_inbox", limit=limit, user_id=user_id)
        emails = list(self._emails.values())
        if user_id:
            emails = [e for e in emails if e.user_id == user_id]
        emails = sorted(emails, key=lambda e: e.timestamp, reverse=True)
        return emails[:limit]

    async def get_email(self, email_id: str, user_id: str | None = None) -> Email | None:
        email = self._emails.get(email_id)
        if email and user_id and email.user_id != user_id:
            return None
        return email

    async def get_thread(self, thread_id: str, user_id: str | None = None) -> EmailThread | None:
        messages = [e for e in self._emails.values() if e.thread_id == thread_id]
        if user_id:
            messages = [e for e in messages if e.user_id == user_id]
        if not messages:
            return None
        messages.sort(key=lambda e: e.timestamp)
        participants = set()
        for msg in messages:
            participants.add(msg.from_address.email)
            for addr in msg.to_addresses:
                participants.add(addr.email)
        return EmailThread(
            thread_id=thread_id,
            subject=messages[0].subject,
            messages=messages,
            participant_count=len(participants),
        )

    async def apply_labels(self, email_id: str, labels: list[EmailLabel], user_id: str | None = None) -> bool:
        email = self._emails.get(email_id)
        if not email:
            return False
        if user_id and email.user_id != user_id:
            return False
        email.labels = list(set(email.labels + labels))
        logger.info("email_labels_applied", email_id=email_id, labels=labels)
        return True

    async def set_priority(self, email_id: str, priority: EmailPriority, user_id: str | None = None) -> bool:
        email = self._emails.get(email_id)
        if not email:
            return False
        if user_id and email.user_id != user_id:
            return False
        email.priority = priority
        logger.info("email_priority_set", email_id=email_id, priority=priority)
        return True

    async def send_email(self, to: list[EmailAddress], subject: str, body: str, user_id: str = "") -> str:
        new_id = f"msg-{uuid4().hex[:8]}"
        email = Email(
            id=new_id,
            thread_id=f"thread-{uuid4().hex[:8]}",
            user_id=user_id,
            from_address=EmailAddress(name="User", email="user@company.com"),
            to_addresses=to,
            subject=subject,
            body=body,
            timestamp=datetime.now(UTC),
            labels=[],
        )
        self._sent.append(email)
        logger.info("email_sent", email_id=new_id, to=[a.email for a in to])
        return new_id

    async def reply_to_email(self, email_id: str, body: str, user_id: str | None = None) -> str | None:
        original = self._emails.get(email_id)
        if not original:
            return None
        if user_id and original.user_id != user_id:
            return None
        reply_to = [original.from_address]
        subject = (
            f"Re: {original.subject}"
            if not original.subject.startswith("Re:")
            else original.subject
        )
        return await self.send_email(to=reply_to, subject=subject, body=body, user_id=original.user_id or (user_id or ""))

    async def mark_read(self, email_id: str, user_id: str | None = None) -> bool:
        email = self._emails.get(email_id)
        if not email:
            return False
        if user_id and email.user_id != user_id:
            return False
        email.is_read = True
        return True
