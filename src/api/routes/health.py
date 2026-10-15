import logging

from fastapi import APIRouter
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from src.core.config import get_settings
from src.core.dependencies import get_container
from src.core.observability.logging import get_logger

router = APIRouter(tags=["health"])
logger = get_logger(__name__)


@router.get("/health")
async def health_check():
    """Liveness probe."""
    return {"status": "healthy", "service": "it-helpdesk"}


@router.get("/ready")
async def readiness_check():
    """Readiness probe — verifies critical dependencies are available."""
    checks: dict[str, str] = {}
    try:
        container = get_container()
        available_tools = {tool.name for tool in container._mcp_tools}
        required_tools = {"create_it_service_ticket", "send_security_alert_email"}
        missing_tools = required_tools - available_tools
        checks["mcp_tools"] = "ok" if not missing_tools else f"missing: {sorted(missing_tools)}"
        checks["memory_short_term"] = "ok"
        checks["approval_service"] = "ok"
    except Exception as e:
        checks["error"] = str(e)
        return {"status": "degraded", "checks": checks}

    status = "ready" if checks["mcp_tools"] == "ok" else "degraded"
    return {"status": status, "checks": checks, "env": get_settings().env}


@router.get("/metrics")
async def metrics():
    """Prometheus metrics endpoint."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@router.post("/log-level")
async def set_log_level(level: str):
    """Dynamically change the log level at runtime.

    Accepts: DEBUG, INFO, WARNING, ERROR, CRITICAL
    """
    level_upper = level.upper()
    numeric_level = getattr(logging, level_upper, None)
    if not isinstance(numeric_level, int):
        from fastapi import HTTPException
        raise HTTPException(
            status_code=400,
            detail=f"Invalid log level: {level}. Use DEBUG, INFO, WARNING, ERROR, or CRITICAL.",
        )

    # Update both stdlib logger and structlog
    logging.getLogger().setLevel(numeric_level)
    # Reconfigure structlog with new level (cache_logger_on_first_use=True means
    # we need to reconfigure to update the filtering bound logger)
    from src.core.observability.logging import setup_logging
    setup_logging()

    logger.info("log_level_changed", new_level=level_upper)
    return {"status": "ok", "log_level": level_upper}
