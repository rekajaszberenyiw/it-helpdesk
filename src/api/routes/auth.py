"""Authentication routes (login, role check)."""

from fastapi import APIRouter, HTTPException

from src.core.dependencies import get_container
from src.core.observability.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login")
async def login(credentials: dict):
    """Authenticate a user against the PostgreSQL user store.

    Returns user info (username, full_name, role) on success.
    """
    username = credentials.get("username", "")
    password = credentials.get("password", "")

    if not username or not password:
        raise HTTPException(status_code=400, detail="Username and password required")

    container = get_container()
    user_info = await container.user_store.authenticate(username, password)

    if not user_info:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    # Strip password hash from response
    return {
        "username": user_info["username"],
        "full_name": user_info["full_name"],
        "role": user_info["role"],
    }


@router.get("/me")
async def get_current_user(username: str):
    """Get current user info (no password check)."""
    container = get_container()
    user_info = await container.user_store.get_user(username)

    if not user_info:
        raise HTTPException(status_code=404, detail="User not found")

    return {
        "username": user_info["username"],
        "full_name": user_info["full_name"],
        "role": user_info["role"],
        "is_active": user_info["is_active"],
    }
