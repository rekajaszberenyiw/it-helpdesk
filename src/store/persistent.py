"""PostgreSQL stores for approval actions and UI users."""

import asyncio
import json
from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from src.core.observability.logging import get_logger

logger = get_logger(__name__)
PoolProvider = Callable[[], AsyncConnectionPool | None]


def _split_scoped_key(key: str) -> tuple[str, str | None]:
    if ":" not in key:
        return key, None
    user_id, scoped_id = key.split(":", 1)
    return scoped_id, user_id


def _json_default(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


class PersistentStore(ABC):
    """Base interface for PostgreSQL-backed stores."""

    def __init__(self, pool_provider: PoolProvider | None = None) -> None:
        self._pool_provider = pool_provider

    def _get_pool(self) -> AsyncConnectionPool | None:
        return self._pool_provider() if self._pool_provider else None

    @abstractmethod
    async def initialize(self) -> None: ...

    @abstractmethod
    async def save(self, key: str, data: dict[str, Any]) -> None: ...

    @abstractmethod
    async def load(self, key: str) -> dict[str, Any] | None: ...

    @abstractmethod
    async def delete(self, key: str) -> bool: ...

    @abstractmethod
    async def list_keys(self, prefix: str = "") -> list[str]: ...


class ApprovalStore(PersistentStore):
    """Persist pending and decided human-approval actions."""

    def __init__(self, pool_provider: PoolProvider | None = None) -> None:
        super().__init__(pool_provider)
        self._cache: dict[str, dict[str, Any]] = {}
        self._cache_lock = asyncio.Lock()

    async def initialize(self) -> None:
        pool = self._get_pool()
        if pool is None:
            return
        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                """
                CREATE TABLE IF NOT EXISTS approval_actions (
                    key TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    thread_id TEXT NOT NULL DEFAULT '',
                    action_type TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    expires_at TIMESTAMPTZ,
                    data JSONB NOT NULL DEFAULT '{}'
                )
                """
            )
            await cur.execute(
                "ALTER TABLE approval_actions ADD COLUMN IF NOT EXISTS user_id TEXT "
                "NOT NULL DEFAULT 'default'"
            )
            await cur.execute(
                "ALTER TABLE approval_actions ADD COLUMN IF NOT EXISTS thread_id TEXT "
                "NOT NULL DEFAULT ''"
            )
            await cur.execute(
                "ALTER TABLE approval_actions ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ"
            )
            await cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_approval_actions_user_status "
                "ON approval_actions (user_id, status, updated_at DESC)"
            )
            await cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_approval_actions_thread_id "
                "ON approval_actions (thread_id, updated_at DESC)"
            )
        logger.info("approval_store_initialized")

    async def save(self, key: str, data: dict[str, Any]) -> None:
        payload = {**data, "_updated_at": datetime.now(UTC).isoformat()}
        thread_id = payload.get("thread_id", "")
        user_id = payload.get("user_id") or _split_scoped_key(thread_id)[1] or "default"
        async with self._cache_lock:
            self._cache[key] = payload

        pool = self._get_pool()
        if pool is None:
            return
        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO approval_actions (
                    key, user_id, thread_id, action_type, description, status,
                    created_at, updated_at, expires_at, data
                ) VALUES (
                    %s, %s, %s, %s, %s, %s,
                    COALESCE(%s::timestamptz, NOW()), NOW(), %s::timestamptz, %s::jsonb
                )
                ON CONFLICT (key) DO UPDATE SET
                    user_id = EXCLUDED.user_id,
                    thread_id = EXCLUDED.thread_id,
                    action_type = EXCLUDED.action_type,
                    description = EXCLUDED.description,
                    status = EXCLUDED.status,
                    updated_at = NOW(),
                    expires_at = EXCLUDED.expires_at,
                    data = EXCLUDED.data
                """,
                (
                    key,
                    user_id,
                    thread_id,
                    payload.get("action_type", ""),
                    payload.get("description", ""),
                    payload.get("status", "pending"),
                    payload.get("created_at"),
                    payload.get("expires_at"),
                    json.dumps(payload, default=_json_default),
                ),
            )

    async def load(self, key: str) -> dict[str, Any] | None:
        async with self._cache_lock:
            cached = self._cache.get(key)
        if cached is not None:
            return cached

        pool = self._get_pool()
        if pool is None:
            return None
        async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("SELECT data FROM approval_actions WHERE key = %s", (key,))
            row = await cur.fetchone()
        if row is None:
            return None
        data = row["data"]
        async with self._cache_lock:
            self._cache[key] = data
        return data

    async def delete(self, key: str) -> bool:
        async with self._cache_lock:
            deleted_from_cache = self._cache.pop(key, None) is not None
        pool = self._get_pool()
        if pool is None:
            return deleted_from_cache
        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute("DELETE FROM approval_actions WHERE key = %s", (key,))
            return deleted_from_cache or cur.rowcount > 0

    async def list_keys(self, prefix: str = "") -> list[str]:
        pool = self._get_pool()
        if pool is not None:
            async with pool.connection() as conn, conn.cursor() as cur:
                await cur.execute(
                    "SELECT key FROM approval_actions WHERE key LIKE %s ORDER BY updated_at DESC",
                    (f"{prefix}%",),
                )
                rows = await cur.fetchall()
            if rows:
                return [row[0] for row in rows]
        async with self._cache_lock:
            return [key for key in self._cache if key.startswith(prefix)]

    async def get_pending(self, user_id: str | None = None) -> list[dict[str, Any]]:
        pool = self._get_pool()
        if pool is not None:
            async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
                if user_id:
                    await cur.execute(
                        "SELECT data FROM approval_actions WHERE status = 'pending' "
                        "AND user_id = %s "
                        "ORDER BY updated_at DESC",
                        (user_id,),
                    )
                else:
                    await cur.execute(
                        "SELECT data FROM approval_actions WHERE status = 'pending' "
                        "ORDER BY updated_at DESC"
                    )
                rows = await cur.fetchall()
            data = [row["data"] for row in rows]
            async with self._cache_lock:
                for item in data:
                    self._cache[item["id"]] = item
            return data

        async with self._cache_lock:
            return [
                value
                for value in self._cache.values()
                if value.get("status") == "pending"
                and (user_id is None or value.get("user_id") == user_id)
            ]


class UserStore(PersistentStore):
    """Persist and authenticate demo UI users."""

    def __init__(self, pool_provider: PoolProvider | None = None) -> None:
        super().__init__(pool_provider)
        self._cache: dict[str, dict[str, Any]] = {}

    async def initialize(self) -> None:
        pool = self._get_pool()
        if pool is None:
            return
        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                """
                CREATE TABLE IF NOT EXISTS roles (
                    role_id SERIAL PRIMARY KEY,
                    role_name VARCHAR(50) UNIQUE NOT NULL,
                    description TEXT DEFAULT ''
                )
                """
            )
            await cur.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id SERIAL PRIMARY KEY,
                    username VARCHAR(100) UNIQUE NOT NULL,
                    password_hash VARCHAR(256) NOT NULL,
                    full_name VARCHAR(200) DEFAULT '',
                    role_id INTEGER REFERENCES roles(role_id) ON DELETE SET NULL,
                    is_active BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            await cur.execute(
                "INSERT INTO roles (role_name, description) "
                "VALUES ('admin', 'UI demo'), ('user', 'UI demo') "
                "ON CONFLICT (role_name) DO NOTHING"
            )
            await cur.execute(
                """
                INSERT INTO users (username, password_hash, full_name, role_id, is_active)
                VALUES
                    ('admin', 'admin123', 'Admin User',
                     (SELECT role_id FROM roles WHERE role_name = 'admin'), TRUE),
                    ('employee', 'emp123', 'Employee',
                     (SELECT role_id FROM roles WHERE role_name = 'user'), TRUE)
                ON CONFLICT (username) DO NOTHING
                """
            )
        logger.info("user_store_initialized")

    async def authenticate(self, username: str, password: str) -> dict[str, Any] | None:
        cached = self._cache.get(username)
        if cached and cached.get("password_hash") == password:
            return cached
        pool = self._get_pool()
        if pool is None:
            return None
        async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                SELECT u.username, u.password_hash, u.full_name, u.is_active, r.role_name
                FROM users u LEFT JOIN roles r ON u.role_id = r.role_id
                WHERE u.username = %s
                """,
                (username,),
            )
            row = await cur.fetchone()
        if not row or not row["is_active"] or row["password_hash"] != password:
            return None
        user = {
            "username": row["username"],
            "password_hash": row["password_hash"],
            "full_name": row["full_name"],
            "role": row["role_name"] or "user",
            "is_active": row["is_active"],
        }
        self._cache[username] = user
        return user

    async def get_user(self, username: str) -> dict[str, Any] | None:
        cached = self._cache.get(username)
        if cached:
            return cached
        pool = self._get_pool()
        if pool is None:
            return None
        async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                SELECT u.username, u.full_name, u.is_active, r.role_name
                FROM users u LEFT JOIN roles r ON u.role_id = r.role_id
                WHERE u.username = %s
                """,
                (username,),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        return {
            "username": row["username"],
            "full_name": row["full_name"],
            "role": row["role_name"] or "user",
            "is_active": row["is_active"],
        }

    async def list_users(self) -> list[dict[str, Any]]:
        pool = self._get_pool()
        if pool is None:
            return []
        async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                SELECT u.username, u.full_name, u.is_active, r.role_name
                FROM users u LEFT JOIN roles r ON u.role_id = r.role_id
                WHERE u.is_active = TRUE ORDER BY u.username
                """
            )
            rows = await cur.fetchall()
        return [
            {
                "username": row["username"],
                "full_name": row["full_name"],
                "role": row["role_name"] or "user",
                "is_active": row["is_active"],
            }
            for row in rows
        ]

    async def save(self, key: str, data: dict[str, Any]) -> None:
        self._cache[key] = data

    async def load(self, key: str) -> dict[str, Any] | None:
        return self._cache.get(key)

    async def delete(self, key: str) -> bool:
        return self._cache.pop(key, None) is not None

    async def list_keys(self, prefix: str = "") -> list[str]:
        return [key for key in self._cache if key.startswith(prefix)]
