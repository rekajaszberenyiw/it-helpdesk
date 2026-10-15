"""Mock calendar/task integration client."""

import asyncio
from datetime import datetime
from uuid import uuid4

from pydantic import BaseModel, Field

from src.core.observability.logging import get_logger

logger = get_logger(__name__)


class CalendarEvent(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    user_id: str = ""
    title: str
    description: str = ""
    start_time: datetime
    end_time: datetime
    attendees: list[str] = Field(default_factory=list)


class Task(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    user_id: str = ""
    title: str
    description: str = ""
    due_date: datetime | None = None
    related_email_id: str = ""
    completed: bool = False


class CalendarClient:
    """Mock calendar and task management client."""

    def __init__(self) -> None:
        self._events: list[CalendarEvent] = []
        self._tasks: list[Task] = []
        self._lock = asyncio.Lock()

    async def create_event(self, event: CalendarEvent) -> str:
        self._events.append(event)
        logger.info("calendar_event_created", event_id=event.id, user_id=event.user_id, title=event.title)
        return event.id

    async def get_events(self, start: datetime, end: datetime, user_id: str | None = None) -> list[CalendarEvent]:
        events = [e for e in self._events if start <= e.start_time <= end]
        if user_id:
            events = [e for e in events if e.user_id == user_id]
        return events

    async def create_task(self, task: Task) -> str:
        self._tasks.append(task)
        logger.info("task_created", task_id=task.id, user_id=task.user_id, title=task.title)
        return task.id

    async def get_pending_tasks(self, user_id: str | None = None) -> list[Task]:
        tasks = [t for t in self._tasks if not t.completed]
        if user_id:
            tasks = [t for t in tasks if t.user_id == user_id]
        return tasks

    async def complete_task(self, task_id: str, user_id: str | None = None) -> bool:
        for task in self._tasks:
            if task.id == task_id:
                if user_id and task.user_id != user_id:
                    return False
                task.completed = True
                logger.info("task_completed", task_id=task_id, user_id=task.user_id)
                return True
        return False

    async def schedule_followup(
        self, email_id: str, description: str, follow_up_time: datetime, user_id: str = ""
    ) -> str:
        task = Task(
            user_id=user_id,
            title=f"Follow up: {description}",
            description=f"Follow-up related to email {email_id}",
            due_date=follow_up_time,
            related_email_id=email_id,
        )
        return await self.create_task(task)
