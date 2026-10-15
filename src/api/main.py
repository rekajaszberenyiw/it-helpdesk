"""FastAPI application entry point."""

import asyncio
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from src.api.middleware import AuthMiddleware, RateLimitMiddleware, RequestContextMiddleware
from src.api.routes import approvals, emails, health
from src.checkpoint.postgres import close_checkpointer, init_checkpointer
from src.core.config import get_settings
from src.core.dependencies import get_container, init_container
from src.core.observability.logging import get_logger, setup_logging
from src.core.observability.tracing import setup_tracing
from src.core.tracing_langsmith import setup_langsmith
from src.tools.mcp_loader import close_mcp_client, init_mcp_client

logger = get_logger(__name__)

# Windows event loop policy (from rag-api)
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifecycle: initialize services on startup, cleanup on shutdown."""
    setup_logging()
    setup_tracing()
    setup_langsmith()
    init_container()

    # Initialize PostgreSQL checkpointer (Task 1)
    checkpointer = None
    try:
        checkpointer = await init_checkpointer()
    except Exception as e:
        logger.warning("postgres_checkpointer_init_failed", error=str(e))
        logger.info("running_without_persistent_checkpointing")

    try:
        await get_container().initialize_persistent_stores()
    except Exception as e:
        logger.warning("persistent_store_init_failed", error=str(e))

    # Initialize MCP client (connect to external email/calendar servers)
    try:
        await init_mcp_client()
    except Exception as e:
        logger.warning("mcp_client_init_failed", error=str(e))

    # Compile supervisor-based workflow (tool-using workers)
    try:
        from src.agents.supervisor.workflow import get_supervisor_workflow_graph
        container = get_container()
        supervisor_graph = get_supervisor_workflow_graph(
            llm=container.get_llm(),
            container=container,
            checkpointer=checkpointer,
        )
        container.set_compiled_workflow(supervisor_graph)
        logger.info("supervisor_workflow_compiled", has_checkpointer=checkpointer is not None)
    except Exception as e:
        logger.error("workflow_compile_failed", error=str(e))

    # Start background worker (Task 12)
    try:
        await get_container().task_queue.start()
    except Exception as e:
        logger.warning("background_worker_start_failed", error=str(e))

    logger.info("application_started", env=get_settings().env)
    yield
    # Graceful shutdown
    logger.info("starting_graceful_shutdown")
    try:
        # Stop background workers (cancels in-flight tasks, waits up to 10s)
        await get_container().task_queue.stop(timeout=10.0)
    except Exception as e:
        logger.error("task_queue_stop_failed", error=str(e))

    try:
        # Close PostgreSQL checkpointer
        await close_checkpointer()
    except Exception as e:
        logger.error("checkpointer_close_failed", error=str(e))

    try:
        # Close MCP client connections
        await close_mcp_client()
    except Exception as e:
        logger.error("mcp_client_close_failed", error=str(e))

    logger.info("application_shutdown_complete")


app = FastAPI(
    title="Email Agent",
    description="Intelligent email assistant with agent-based architecture",
    version="0.1.0",
    lifespan=lifespan,
)

# Middleware (order matters — outermost first)
settings = get_settings()
app.add_middleware(
    AuthMiddleware,
)
app.add_middleware(
    RateLimitMiddleware,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["*"],
)
app.add_middleware(RequestContextMiddleware)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error("unhandled_exception", error=str(exc), error_type=type(exc).__name__)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "type": type(exc).__name__},
    )


app.include_router(health.router)
app.include_router(emails.router, prefix="/api/v1")
app.include_router(approvals.router, prefix="/api/v1")
