"""FastAPI dependency injection — application-scoped service container."""

from collections.abc import AsyncGenerator, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import Request

# Workflow is compiled in lifespan and stored in ServiceContainer.compiled_workflow
from src.api.models.agent import AgentStatus, WorkflowStatus
from src.api.models.email import Email
from src.api.models.streaming import (
    GenerationCompletedEvent,
    NodeEndEvent,
    NodeStartEvent,
    StreamingEvent,
)
from src.core.circuit_breaker import CircuitBreaker
from src.core.config import get_settings
from src.core.llms.factory import create_agent_llm, create_refine_llm, create_summarize_llm
from src.core.observability.logging import get_logger
from src.core.user_context import build_user_scoped_thread_id, resolve_user_id
from src.memory.long_term import ChromaLongTermStore, LongTermMemoryStore
from src.memory.short_term import InMemoryShortTermStore, ShortTermMemoryStore
from src.services.approval_service import ApprovalService
from src.services.email_service import EmailService
from src.store.persistent import ApprovalStore, MemoryStore, TaskStore
from src.tools.calendar_client import CalendarClient
from src.tools.email_client import EmailClient
from src.tools.memory_client import MemoryClient
from src.workers.base import TaskQueue

logger = get_logger(__name__)


def resolve_workflow_thread_id(
    email: Email | None,
    user_id: str | None = None,
    thread_id: str | None = None,
) -> str:
    """Resolve a stable, user-scoped logical thread ID for memory grouping and logging.

    This ID is used for:
    - Memory grouping (short-term, long-term)
    - Log correlation
    - User-facing thread identification
    """
    base_thread_id = (thread_id or (email.thread_id if email else "") or str(uuid4())).strip()
    return build_user_scoped_thread_id(base_thread_id, user_id=user_id)


def build_checkpoint_run_id(thread_id: str) -> str:
    """Build a unique checkpoint run ID from a logical thread ID.

    Each workflow invocation gets a unique suffix so checkpoints from previous
    runs are not restored. The base thread_id is preserved for traceability.
    """
    return f"{thread_id}:{uuid4().hex[:8]}"


class ServiceContainer:
    """Application-scoped service container. Created once at startup."""

    def __init__(self) -> None:
        settings = get_settings()
        self.email_client = EmailClient()
        self.calendar_client = CalendarClient()
        # Circuit breakers for external services (created before stores that use them)
        self.postgres_breaker = CircuitBreaker(
            service_name="postgres",
            failure_threshold=5,
            recovery_timeout=30.0,
        )
        self.chroma_breaker = CircuitBreaker(
            service_name="chromadb",
            failure_threshold=5,
            recovery_timeout=30.0,
        )

        self.short_term_memory: ShortTermMemoryStore = InMemoryShortTermStore(
            ttl_seconds=settings.short_term_ttl_seconds,
        )
        self.long_term_memory: LongTermMemoryStore = ChromaLongTermStore(
            persist_dir=settings.chroma_persist_dir,
            circuit_breaker=self.chroma_breaker,
        )
        self.approval_store = ApprovalStore(lambda: self._connection_pool)
        self.memory_store = MemoryStore(lambda: self._connection_pool)
        self.task_store = TaskStore(lambda: self._connection_pool)
        self.approval_service = ApprovalService(
            long_term_memory=self.long_term_memory,
            approval_store=self.approval_store,
        )
        self.email_service = EmailService(email_client=self.email_client)
        self.memory_client = MemoryClient(
            long_term_memory=self.long_term_memory,
            short_term_memory=self.short_term_memory,
        )
        self.task_queue = TaskQueue(max_workers=5)

        # Cache LLM instances (created once, reused across all workflow invocations)
        self._llm = None
        self._llm_refine = None
        self._llm_summarize = None

        # MCP client (initialized in lifespan)
        self._mcp_client = None
        self._mcp_tools: list[Any] = []

        # PostgreSQL checkpointer (initialized in lifespan)
        self._connection_pool = None
        self._checkpointer = None

        # Compiled workflow graph (initialized in lifespan)
        self._compiled_workflow = None

    async def initialize_persistent_stores(self) -> None:
        """Initialize PostgreSQL-backed stores using the shared application pool."""
        await self.approval_store.initialize()
        await self.memory_store.initialize()
        await self.task_store.initialize()

    def get_llm(self):
        if self._llm is None:
            self._llm = create_agent_llm()
        return self._llm

    def get_llm_refine(self):
        if self._llm_refine is None:
            self._llm_refine = create_refine_llm()
        return self._llm_refine

    def get_llm_summarize(self):
        if self._llm_summarize is None:
            self._llm_summarize = create_summarize_llm()
        return self._llm_summarize

    def get_tools(self) -> list:
        """Get all tools (MCP-discovered + internal).

        MCP tools: email, calendar (external, swappable)
        Internal tools: memory (ChromaDB), tasks (PostgreSQL)
        """
        from src.tools.tool_loader import get_all_tools

        return get_all_tools(
            mcp_tools=self._mcp_tools,
            email_client=self.email_client,
            calendar_client=self.calendar_client,
            memory_client=self.memory_client,
        )

    def get_tools_for_worker(self, worker_type: str) -> list:
        """Get filtered tool list for a specific worker type.

        Combines MCP-discovered tools (email, calendar) with internal Python tools
        (memory, tasks) and filters by worker type.

        Args:
            worker_type: One of 'triage', 'compose', 'schedule', 'summarize'

        Returns:
            List of LangChain tools appropriate for this worker
        """
        from src.tools.tool_loader import get_tools_for_worker

        return get_tools_for_worker(
            worker_type=worker_type,
            mcp_tools=self._mcp_tools,
            email_client=self.email_client,
            calendar_client=self.calendar_client,
            memory_client=self.memory_client,
        )
    
    @property
    def compiled_workflow(self):
        """Get the compiled workflow graph (must be set via set_compiled_workflow)."""
        if self._compiled_workflow is None:
            raise RuntimeError(
                "Compiled workflow not initialized. "
                "Ensure the application lifespan has started."
            )
        return self._compiled_workflow

    def set_compiled_workflow(self, workflow) -> None:
        """Set the compiled workflow graph (called from lifespan)."""
        self._compiled_workflow = workflow


# Application-scoped singleton — initialized in lifespan
_container: ServiceContainer | None = None


class ContainerNotInitializedError(RuntimeError):
    """Raised when the ServiceContainer is accessed before initialization."""


def init_container() -> ServiceContainer:
    """Create and store the application-scoped ServiceContainer.

    Called once during application startup (lifespan).
    """
    global _container
    _container = ServiceContainer()
    return _container


def reset_container() -> None:
    """Reset the singleton container. Primarily useful for testing."""
    global _container
    _container = None


def get_container() -> ServiceContainer:
    """Get the application-scoped ServiceContainer.

    Raises ContainerNotInitializedError if the container has not been
    initialized yet (i.e., the application lifespan has not started).
    """
    if _container is None:
        raise ContainerNotInitializedError(
            "ServiceContainer not initialized. "
            "Ensure the application lifespan has started before accessing services."
        )
    return _container


def get_email_service() -> EmailService:
    return get_container().email_service


def get_approval_service() -> ApprovalService:
    return get_container().approval_service


def get_request_user_id(request: Request) -> str:
    settings = get_settings()
    request_user_id = getattr(request.state, "user_id", None)
    if request_user_id:
        return resolve_user_id(request_user_id)
    return resolve_user_id(request.headers.get(settings.user_id_header_name))


def build_workflow_config(
    container: ServiceContainer,
    settings: Any,
    thread_id: str,
    user_id: str | None = None,
    recursion_limit: int | None = None,
) -> dict[str, Any]:
    """Build a LangGraph config dict with all injected dependencies.

    Centralized to avoid duplication across route handlers and workflow runners.
    """
    configurable: dict = {
        "thread_id": thread_id,
        "user_id": resolve_user_id(user_id),
        "recursion_limit": recursion_limit or settings.workflow_recursion_limit,
        "llm": container.get_llm(),
        "long_term_memory": container.long_term_memory,
        "short_term_memory": container.short_term_memory,
        "calendar_client": container.calendar_client,
        "approval_service": container.approval_service,
        "email_client": container.email_client,
        "llm_refine": container.get_llm_refine(),
        "llm_summarize": container.get_llm_summarize(),
        "tools": container.get_tools(),  # LangChain tools for worker agents
    }
    # Inject MCP tools if available
    if container._mcp_tools:
        configurable["mcp_tools"] = container._mcp_tools
    return {"configurable": configurable}


def get_workflow_runner() -> Callable:
    """Returns a callable that runs the email workflow with injected dependencies."""
    container = get_container()
    settings = get_settings()

    async def run_workflow(
        email: Email,
        thread_emails: list[Email] | None = None,
        user_instructions: str = "",
        thread_id: str | None = None,
        user_id: str | None = None,
    ) -> WorkflowStatus:
        workflow_id = str(uuid4())
        started_at = datetime.now(UTC)

        # Logical thread ID (for memory, logging, user context)
        thread_id = resolve_workflow_thread_id(email, user_id=user_id, thread_id=thread_id)
        # Unique checkpoint run ID (prevents restoring stale state from previous runs)
        run_id = build_checkpoint_run_id(thread_id)

        config = build_workflow_config(container, settings, run_id, user_id=user_id)

        initial_state = {
            "email": email,
            "thread_emails": thread_emails or [],
            "user_instructions": user_instructions,
            "workflow_id": workflow_id,
            "thread_id": thread_id,  # Logical thread ID in state
            "started_at": started_at,
            "messages": [],
        }

        workflow = container.compiled_workflow
        result = await workflow.ainvoke(initial_state, config=config)

        # Check approval state and errors for status determination
        approval_state = result.get("approval_state", "")
        has_errors = result.get("errors", [])

        if has_errors:
            status = AgentStatus.ERROR
        elif approval_state == "pending":
            status = AgentStatus.AWAITING_APPROVAL
        else:
            status = AgentStatus.IDLE

        return WorkflowStatus(
            workflow_id=workflow_id,
            status=status,
            current_node=result.get("current_node", ""),
            events=result.get("events", []),
            started_at=started_at,
            completed_at=datetime.now(UTC),
        )

    return run_workflow


async def get_workflow_streamer() -> Callable:
    """Returns a callable that streams the email workflow via SSE (Task 2)."""
    container = get_container()

    async def stream_workflow(
        email: Email,
        thread_emails: list[Email] | None = None,
        user_instructions: str = "",
        thread_id: str | None = None,
        user_id: str | None = None,
    ) -> AsyncGenerator[StreamingEvent, None]:
        workflow_id = str(uuid4())
        # Logical thread ID (for memory, logging, user context)
        thread_id = resolve_workflow_thread_id(email, user_id=user_id, thread_id=thread_id)
        # Unique checkpoint run ID
        run_id = build_checkpoint_run_id(thread_id)

        config = build_workflow_config(
            container,
            get_settings(),
            run_id,
            user_id=user_id,
            recursion_limit=50,
        )

        initial_state = {
            "email": email,
            "thread_emails": thread_emails or [],
            "user_instructions": user_instructions,
            "workflow_id": workflow_id,
            "thread_id": thread_id,  # Logical thread ID in state
            "messages": [],
        }

        seq_num = 0
        try:
            workflow = container.compiled_workflow
            async for node_name, _updates in workflow.astream(
                initial_state, config, stream_mode="updates",
            ):
                # With stream_mode="updates", each yield is (node_name, updates_dict)
                # node_name is the string name of the node that just finished

                # Emit node start/end events
                yield NodeStartEvent(
                    thread_id=thread_id,
                    seq_num=seq_num,
                    node_name=node_name,
                )

                if node_name and node_name != "__interrupt__":
                    seq_num += 1

                yield NodeEndEvent(
                    thread_id=thread_id,
                    seq_num=seq_num,
                    node_name=node_name,
                )

            # Emit completion event
            yield GenerationCompletedEvent(
                thread_id=thread_id,
                seq_num=seq_num,
                final_content="Workflow completed",
            )

        except Exception as e:
            from src.api.models.streaming import ErrorEvent
            yield ErrorEvent(
                thread_id=thread_id,
                seq_num=seq_num,
                error=str(e),
                error_type=type(e).__name__,
            )
            raise

    return stream_workflow
