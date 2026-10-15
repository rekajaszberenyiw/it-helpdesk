from collections.abc import Mapping
from typing import Any

from src.core.config import get_settings


def resolve_user_id(raw_user_id: str | None = None) -> str:
    """Resolve a stable user identifier with config-based fallback."""
    if raw_user_id and raw_user_id.strip():
        return raw_user_id.strip()
    return get_settings().default_user_id


def resolve_user_id_from_config(config: Mapping[str, Any] | None) -> str:
    """Resolve user ID from a LangGraph/FastAPI config mapping."""
    if not config:
        return resolve_user_id()

    configurable = config.get("configurable", config)
    raw_user_id = configurable.get("user_id") if isinstance(configurable, Mapping) else None
    return resolve_user_id(raw_user_id)


def build_user_scoped_thread_id(thread_id: str | None, user_id: str | None = None) -> str:
    """Build a stable workflow/checkpoint thread identifier scoped to a user."""
    resolved_user_id = resolve_user_id(user_id)
    resolved_thread_id = (thread_id or "").strip() or "default"
    return f"{resolved_user_id}:{resolved_thread_id}"