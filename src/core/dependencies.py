"""FastAPI dependency injection — application-scoped service container."""

from typing import Any
from uuid import uuid4

from fastapi import Request

# Workflow is compiled in lifespan and stored in ServiceContainer.compiled_workflow
from src.agents.subgraphs.knowledge_base import KnowledgeBaseRetriever
from src.core.circuit_breaker import CircuitBreaker
from src.core.config import get_settings
from src.core.llms.factory import create_agent_llm
from src.core.observability.logging import get_logger
from src.core.user_context import build_user_scoped_thread_id, resolve_user_id
from src.memory.short_term import InMemoryShortTermStore, ShortTermMemoryStore
from src.services.approval_service import ApprovalService
from src.store.persistent import ApprovalStore, UserStore

logger = get_logger(__name__)


def resolve_workflow_thread_id(
    user_id: str | None = None,
    thread_id: str | None = None,
) -> str:
    """Resolve a user-scoped thread ID for chat history and logging.

    This ID is used for:
    - Chat-history grouping
    - Log correlation
    - User-facing thread identification
    """
    # Use the supplied UI thread id, or create one for a new conversation.
    base_thread_id = thread_id.strip() if thread_id and thread_id.strip() else str(uuid4()).strip()
    return build_user_scoped_thread_id(base_thread_id, user_id=user_id)


def build_checkpoint_run_id(thread_id: str, thread_continuation: bool = False) -> str:
    """Build a checkpoint run ID from a logical thread ID.

    When thread_continuation=True, uses a stable run_id so the workflow
    continues from the previous checkpoint (multi-turn conversation).
    When thread_continuation=False (default), generates a unique run_id
    so checkpoints from previous runs are not restored.
    """
    if thread_continuation:
        return thread_id  # Stable ID for continuation
    return f"{thread_id}:{uuid4().hex[:8]}"


class ServiceContainer:
    """Application-scoped service container. Created once at startup."""

    def __init__(self) -> None:
        settings = get_settings()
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
        self.kb_retriever = KnowledgeBaseRetriever(
            persist_dir=settings.chroma_persist_dir,
            circuit_breaker=self.chroma_breaker,
        )
        self.approval_store = ApprovalStore(lambda: self._connection_pool)
        self.user_store = UserStore(lambda: self._connection_pool)
        self.approval_service = ApprovalService(
            approval_store=self.approval_store,
        )

        # Cache LLM instances (created once, reused across all workflow invocations)
        self._llm = None
        self._rag_tool = None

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
        await self.user_store.initialize()

    def get_llm(self):
        if self._llm is None:
            self._llm = create_agent_llm()
        return self._llm

    def get_tools_for_worker(self, worker_type: str) -> list:
        """Return the tools allowed for one worker in the tool map.

        Args:
            worker_type: One of 'triage', 'it_rag', 'action_composer', or 'execute'.

        Returns:
            LangChain tools configured for this worker.
        """
        from src.tools.tool_loader import create_rag_tool, get_tools_for_worker

        if self._rag_tool is None:
            self._rag_tool = create_rag_tool(self.get_llm(), self.kb_retriever)

        return get_tools_for_worker(
            worker_type=worker_type,
            mcp_tools=self._mcp_tools,
            rag_tool=self._rag_tool,
        )

    @property
    def compiled_workflow(self):
        """Get the compiled workflow graph (must be set via set_compiled_workflow)."""
        if self._compiled_workflow is None:
            raise RuntimeError(
                "Compiled workflow not initialized. Ensure the application lifespan has started."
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
    user_name: str | None = None,
    recursion_limit: int | None = None,
) -> dict[str, Any]:
    """Build a LangGraph config dict with all injected dependencies.

    Centralized to avoid duplication across route handlers and workflow runners.
    """
    configurable: dict = {
        "thread_id": thread_id,
        "user_id": resolve_user_id(user_id),
        "user_name": user_name or "User",
        "recursion_limit": recursion_limit or settings.workflow_recursion_limit,
        "llm": container.get_llm(),
        "short_term_memory": container.short_term_memory,
        "approval_service": container.approval_service,
        "tools_by_worker": {
            worker: container.get_tools_for_worker(worker)
            for worker in ("triage", "it_rag", "action_composer", "execute")
        },
        "kb_retriever": container.kb_retriever,  # Knowledge-base retriever for RAG subgraph
    }
    # Inject MCP tools if available
    if container._mcp_tools:
        configurable["mcp_tools"] = container._mcp_tools
    return {"configurable": configurable}
