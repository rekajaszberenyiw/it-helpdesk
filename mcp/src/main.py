"""MCP Server entry point - starts external service MCP servers only.

Architecture:
- Email MCP:    port 9110 /email (security alert emails)
- Ticket MCP:   port 9112 /ticket (IT Service Desk ticketing - Jira/ServiceNow mock)
- Health/metrics: port 9113 (/health for Docker healthcheck, /metrics for Prometheus)

NOT behind MCP (kept inside the app):
- PostgreSQL: checkpointing, pending tasks, approval queue (stateful, needs thread_id)
- ChromaDB: contacts, preferences, facts, knowledge base (fast direct access)
"""

import asyncio
import logging
import threading

import uvicorn
from email_server import email_mcp
from fastapi import FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from ticket_server import ticket_mcp

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("mcp-servers")

# Health and metrics app (lightweight; runs in a thread next to the MCP servers)
health_app = FastAPI(title="MCP Health Check")


@health_app.get("/health")
async def health():
    return {"status": "ok", "servers": ["email", "ticket"]}


@health_app.get("/metrics")
async def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


async def run_servers():
    """Start MCP servers concurrently (external services only)."""
    email_server = email_mcp.run_async(transport="http", host="0.0.0.0", port=9110, path="/email")
    ticket_server = ticket_mcp.run_async(
        transport="http", host="0.0.0.0", port=9112, path="/ticket"
    )

    logger.info("MCP servers started (external services only):")
    logger.info("  Email:    http://0.0.0.0:9110/email")
    logger.info("  Ticket:   http://0.0.0.0:9112/ticket")

    await asyncio.gather(email_server, ticket_server)


def run_health_server():
    """Run health check server in a background thread."""
    uvicorn.run(health_app, host="0.0.0.0", port=9113, log_level="warning")


if __name__ == "__main__":
    # Start health server in background thread
    threading.Thread(target=run_health_server, daemon=True).start()
    # Run MCP servers in main thread
    asyncio.run(run_servers())