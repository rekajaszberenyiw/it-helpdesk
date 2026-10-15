"""Background worker infrastructure for async task processing.

Provides a simple in-memory task queue for non-blocking heavy operations.
In production, this can be replaced with RQ/Redis or Celery.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from src.core.observability.logging import get_logger

logger = get_logger(__name__)


class TaskStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class BackgroundTask:
    """A task that runs in the background."""

    id: str = field(default_factory=lambda: str(uuid4()))
    name: str = ""
    func: Callable[..., Awaitable[Any]] = None  # type: ignore
    args: tuple = ()
    kwargs: dict = field(default_factory=dict)
    status: TaskStatus = TaskStatus.PENDING
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None
    result: Any = None
    error: str = ""


class TaskQueue:
    """Simple in-memory task queue for background processing.

    In production, replace this with RQ/Redis or Celery.
    """

    def __init__(self, max_workers: int = 5) -> None:
        self._tasks: dict[str, BackgroundTask] = {}
        self._max_workers = max_workers
        self._semaphore = asyncio.Semaphore(max_workers)
        self._running = False
        self._running_tasks: set[asyncio.Task] = set()

    async def start(self) -> None:
        """Start the background worker pool."""
        self._running = True
        logger.info("background_worker_started", max_workers=self._max_workers)

    async def stop(self, timeout: float = 10.0) -> None:
        """Stop the background worker pool and wait for running tasks to finish.

        Cancels any in-flight tasks and waits up to *timeout* seconds for them
        to complete before force-killing them.
        """
        self._running = False
        logger.info(
            "background_worker_stopping",
            pending=len(self.get_pending_tasks()),
            running=len(self.get_running_tasks()),
        )

        # Cancel all running background tasks
        for task in self._running_tasks:
            task.cancel()

        # Wait for tasks to finish (with timeout)
        if self._running_tasks:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*self._running_tasks, return_exceptions=True),
                    timeout=timeout,
                )
            except TimeoutError:
                logger.warning("background_worker_stop_timeout", timeout=timeout)

        self._running_tasks.clear()
        logger.info("background_worker_stopped")

    async def submit(self, task: BackgroundTask) -> str:
        """Submit a task for background processing."""
        self._tasks[task.id] = task
        logger.info("task_submitted", task_id=task.id, task_name=task.name)

        # Start processing in background
        asyncio_task = asyncio.create_task(self._process(task))
        self._running_tasks.add(asyncio_task)
        asyncio_task.add_done_callback(self._running_tasks.discard)
        return task.id

    async def _process(self, task: BackgroundTask) -> None:
        """Process a single task with semaphore limiting."""
        async with self._semaphore:
            task.status = TaskStatus.RUNNING
            try:
                task.result = await task.func(*task.args, **task.kwargs)
                task.status = TaskStatus.COMPLETED
                task.completed_at = datetime.now(UTC)
                logger.info("task_completed", task_id=task.id, task_name=task.name)
            except Exception as e:
                task.status = TaskStatus.FAILED
                task.error = str(e)
                task.completed_at = datetime.now(UTC)
                logger.error(
                    "task_failed", task_id=task.id, task_name=task.name, error=str(e)
                )

    def get_task(self, task_id: str) -> BackgroundTask | None:
        """Get task status by ID."""
        return self._tasks.get(task_id)

    def get_pending_tasks(self) -> list[BackgroundTask]:
        """Get all pending tasks."""
        return [t for t in self._tasks.values() if t.status == TaskStatus.PENDING]

    def get_running_tasks(self) -> list[BackgroundTask]:
        """Get all running tasks."""
        return [t for t in self._tasks.values() if t.status == TaskStatus.RUNNING]

    def get_completed_tasks(self) -> list[BackgroundTask]:
        """Get all completed tasks."""
        return [t for t in self._tasks.values() if t.status == TaskStatus.COMPLETED]
