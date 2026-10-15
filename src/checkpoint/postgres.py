"""PostgreSQL checkpointing for persistent IT Helpdesk workflow state.

Provides async PostgreSQL connection pool and checkpointer setup
for persistent IT Helpdesk conversation state across application restarts.

This ensures that IT support conversations (with their RAG context,
triage results, proposed actions, and approval states) survive
application restarts and can be resumed from any workflow node.

These functions are called from the application lifespan (main.py) to
initialize and teardown the PostgreSQL checkpointer.
"""

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg_pool import AsyncConnectionPool

from src.core.config import get_settings
from src.core.dependencies import get_container
from src.core.observability.logging import get_logger

logger = get_logger(__name__)


async def init_checkpointer() -> AsyncPostgresSaver:
    """Initialize PostgreSQL connection pool and checkpointer via ServiceContainer."""
    container = get_container()
    settings = get_settings()

    logger.info("connecting_to_postgres_checkpointer")
    container._connection_pool = AsyncConnectionPool(
        conninfo=settings.postgres_uri,
        max_size=settings.checkpoint_pool_max_size,
        kwargs={"autocommit": True},
        open=False,
    )
    await container._connection_pool.open()

    container._checkpointer = AsyncPostgresSaver(container._connection_pool)
    await container._checkpointer.setup()

    logger.info("postgres_checkpointer_initialized")
    return container._checkpointer


async def close_checkpointer() -> None:
    """Close PostgreSQL connection pool via ServiceContainer."""
    container = get_container()
    if container._connection_pool:
        await container._connection_pool.close()
        container._connection_pool = None
        logger.info("postgres_pool_closed")


async def get_checkpointer() -> AsyncPostgresSaver:
    """Get the initialized checkpointer."""
    container = get_container()
    if container._checkpointer is None:
        raise RuntimeError("Checkpointer not initialized. Call init_checkpointer() first.")
    return container._checkpointer
