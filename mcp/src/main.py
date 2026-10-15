"""MCP Server entry point - starts external service MCP servers only.

Architecture:
- Email MCP:    port 9110 /email (external email API - swappable)
- Calendar MCP: port 9111 /calendar (external calendar API - swappable)
- Health:       port 9113 /health (for Docker healthcheck)

NOT behind MCP (kept inside the app):
- PostgreSQL: checkpointing, pending tasks, approval queue (stateful, needs thread_id)
- ChromaDB: contacts, preferences, facts (fast direct access, agent-specific)
"""

import asyncio
import logging
import threading

import uvicorn
from fastapi import FastAPI

from email_server import email_mcp
from calendar_server import calendar_mcp

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("mcp-servers")

# Health check FastAPI app (lightweight, for Docker healthcheck)
health_app = FastAPI(title="MCP Health Check")


@health_app.get("/health")
async def health():
    return {"status": "ok", "servers": ["email", "calendar"]}


async def run_servers():
    """Start MCP servers concurrently (external services only)."""
    email_server = email_mcp.run_async(transport="http", host="0.0.0.0", port=9110, path="/email")
    calendar_server = calendar_mcp.run_async(transport="http", host="0.0.0.0", port=9111, path="/calendar")

    logger.info("MCP servers started (external services only):")
    logger.info("  Email:    http://0.0.0.0:9110/email")
    logger.info("  Calendar: http://0.0.0.0:9111/calendar")

    await asyncio.gather(email_server, calendar_server)


def run_health_server():
    """Run health check server in a background thread."""
    uvicorn.run(health_app, host="0.0.0.0", port=9113, log_level="warning")


if __name__ == "__main__":
    # Start health server in background thread
    threading.Thread(target=run_health_server, daemon=True).start()
    # Run MCP servers in main thread
    asyncio.run(run_servers())