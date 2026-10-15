"""Tests for authentication route response safety."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from src.api.routes.auth import get_current_user


@pytest.mark.asyncio
async def test_get_current_user_does_not_return_password_hash():
    user_info = {
        "username": "employee",
        "password_hash": "stored-hash",
        "full_name": "Test Employee",
        "role": "user",
        "is_active": True,
    }
    container = SimpleNamespace(
        user_store=SimpleNamespace(get_user=AsyncMock(return_value=user_info))
    )

    with patch("src.api.routes.auth.get_container", return_value=container):
        response = await get_current_user("employee")

    assert response == {
        "username": "employee",
        "full_name": "Test Employee",
        "role": "user",
        "is_active": True,
    }
    assert "password_hash" not in response
