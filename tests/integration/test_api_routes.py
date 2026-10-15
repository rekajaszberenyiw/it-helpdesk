"""Integration tests for FastAPI routes."""

import pytest
from httpx import ASGITransport, AsyncClient

from src.api.main import app


@pytest.fixture
async def client():
    """Create test client with in-memory service container."""
    from src.core.dependencies import init_container

    init_container()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.mark.asyncio
async def test_health_check(client):
    response = await client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"


@pytest.mark.asyncio
async def test_readiness_check(client):
    response = await client.get("/ready")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ready"
    assert data["checks"]["email_client"] == "ok"


@pytest.mark.asyncio
async def test_inbox_endpoint(client):
    response = await client.get("/api/v1/emails/inbox", headers={"X-User-ID": "user-a"})
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    assert len(data) > 0
    assert "id" in data[0]
    assert "subject" in data[0]


@pytest.mark.asyncio
async def test_get_email(client):
    response = await client.get("/api/v1/emails/msg-001", headers={"X-User-ID": "user-a"})
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == "msg-001"


@pytest.mark.asyncio
async def test_get_email_not_found(client):
    response = await client.get("/api/v1/emails/nonexistent", headers={"X-User-ID": "user-a"})
    assert response.status_code == 200  # Returns None, not 404
    assert response.json() is None


@pytest.mark.asyncio
async def test_inbox_isolated_by_user(client):
    """User-a should not see user-b's emails."""
    # user-a inbox
    resp_a = await client.get("/api/v1/emails/inbox", headers={"X-User-ID": "user-a"})
    emails_a = resp_a.json()
    # user-b inbox
    resp_b = await client.get("/api/v1/emails/inbox", headers={"X-User-ID": "user-b"})
    emails_b = resp_b.json()

    ids_a = {e["id"] for e in emails_a}
    ids_b = {e["id"] for e in emails_b}

    # msg-004 is user-b's email, should not appear in user-a's inbox
    assert "msg-004" not in ids_a
    assert "msg-004" in ids_b
    # msg-001 is user-a's email, should not appear in user-b's inbox
    assert "msg-001" in ids_a
    assert "msg-001" not in ids_b


@pytest.mark.asyncio
async def test_get_email_denied_for_other_user(client):
    """User-b should not be able to read user-a's email."""
    response = await client.get("/api/v1/emails/msg-001", headers={"X-User-ID": "user-b"})
    assert response.status_code == 200
    assert response.json() is None


@pytest.mark.asyncio
async def test_pending_approvals_empty(client):
    response = await client.get("/api/v1/approvals/pending")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    assert len(data) == 0


@pytest.mark.asyncio
async def test_metrics_endpoint(client):
    response = await client.get("/metrics")
    assert response.status_code == 200
    assert b"agent_invocations_total" in response.content


@pytest.mark.asyncio
async def test_request_id_header(client):
    response = await client.get("/health")
    assert "X-Request-ID" in response.headers
    assert len(response.headers["X-Request-ID"]) == 36  # UUID format


@pytest.mark.asyncio
async def test_unhandled_error_returns_json(client):
    """Test that unhandled exceptions return JSON, not HTML."""
    response = await client.get("/nonexistent-path")
    assert response.status_code == 404
    # FastAPI returns JSON for 404 by default
    assert "application/json" in response.headers["content-type"]
