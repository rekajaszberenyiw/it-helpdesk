"""PostgreSQL persistent stores for state that survives restarts.

Provides database-backed stores for:
- Approval queue (pending actions)
- Short-term memory (conversation history)
- Task queue (background tasks)

Uses the same PostgreSQL connection pool as the LangGraph checkpointer.
"""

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
    """Base class for PostgreSQL-backed persistent stores."""

    def __init__(self, pool_provider: PoolProvider | None = None) -> None:
        self._pool_provider = pool_provider

    def _get_pool(self) -> AsyncConnectionPool | None:
        return self._pool_provider() if self._pool_provider else None

    @abstractmethod
    async def initialize(self) -> None:
        """Create tables if they don't exist."""
        ...

    @abstractmethod
    async def save(self, key: str, data: dict[str, Any]) -> None:
        """Save data under a key."""
        ...

    @abstractmethod
    async def load(self, key: str) -> dict[str, Any] | None:
        """Load data by key."""
        ...

    @abstractmethod
    async def delete(self, key: str) -> bool:
        """Delete data by key."""
        ...

    @abstractmethod
    async def list_keys(self, prefix: str = "") -> list[str]:
        """List all keys, optionally filtered by prefix."""
        ...


class ApprovalStore(PersistentStore):
    """Persistent store for approval queue actions."""

    def __init__(self, pool_provider: PoolProvider | None = None) -> None:
        super().__init__(pool_provider)
        # In-memory cache backed by PostgreSQL
        self._cache: dict[str, dict] = {}
        self._cache_lock = asyncio.Lock()

    async def initialize(self) -> None:
        """Create approval_actions table."""
        pool = self._get_pool()
        if pool:
            async with pool.connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS approval_actions (
                            key TEXT PRIMARY KEY,
                            user_id TEXT NOT NULL DEFAULT 'default',
                            thread_id TEXT NOT NULL DEFAULT '',
                            action_type TEXT NOT NULL DEFAULT '',
                            description TEXT NOT NULL DEFAULT '',
                            status TEXT NOT NULL,
                            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                            expires_at TIMESTAMPTZ,
                            data JSONB NOT NULL
                        )
                        """
                    )
                    await cur.execute(
                        "ALTER TABLE approval_actions ADD COLUMN IF NOT EXISTS key TEXT"
                    )
                    await cur.execute(
                        "ALTER TABLE approval_actions ADD COLUMN IF NOT EXISTS user_id TEXT NOT NULL DEFAULT 'default'"
                    )
                    await cur.execute(
                        "ALTER TABLE approval_actions ADD COLUMN IF NOT EXISTS thread_id TEXT NOT NULL DEFAULT ''"
                    )
                    await cur.execute(
                        "ALTER TABLE approval_actions ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ"
                    )
                    await cur.execute(
                        "CREATE UNIQUE INDEX IF NOT EXISTS idx_approval_actions_key_unique ON approval_actions (key) WHERE key IS NOT NULL"
                    )
                    await cur.execute(
                        """
                        DO $$
                        BEGIN
                            IF EXISTS (
                                SELECT 1 FROM information_schema.columns
                                WHERE table_name = 'approval_actions' AND column_name = 'id'
                            ) THEN
                                EXECUTE 'UPDATE approval_actions SET key = COALESCE(key, id::text) WHERE key IS NULL';
                            END IF;
                        END $$
                        """
                    )
                    await cur.execute(
                        "UPDATE approval_actions SET user_id = COALESCE(NULLIF(data->>'user_id', ''), user_id, 'default')"
                    )
                    await cur.execute(
                        "UPDATE approval_actions SET thread_id = COALESCE(data->>'thread_id', thread_id, '')"
                    )
                    await cur.execute(
                        "CREATE INDEX IF NOT EXISTS idx_approval_actions_user_status ON approval_actions (user_id, status, updated_at DESC)"
                    )
                    await cur.execute(
                        "CREATE INDEX IF NOT EXISTS idx_approval_actions_thread_id ON approval_actions (thread_id, updated_at DESC)"
                    )
        logger.info("approval_store_initialized")

    async def save(self, key: str, data: dict[str, Any]) -> None:
        payload = {**data, "_updated_at": datetime.now(UTC).isoformat()}
        self._cache[key] = payload
        thread_id = payload.get("thread_id", "")
        user_id = payload.get("user_id") or _split_scoped_key(thread_id)[1] or "default"
        pool = self._get_pool()
        if pool:
            async with pool.connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        UPDATE approval_actions
                        SET user_id = %s,
                            thread_id = %s,
                            action_type = %s,
                            description = %s,
                            status = %s,
                            updated_at = NOW(),
                            expires_at = %s::timestamptz,
                            data = %s::jsonb
                        WHERE key = %s
                        """,
                        (
                            user_id,
                            thread_id,
                            payload.get("action_type", ""),
                            payload.get("description", ""),
                            payload.get("status", "pending"),
                            payload.get("expires_at"),
                            json.dumps(payload, default=_json_default),
                            key,
                        ),
                    )
                    if cur.rowcount == 0:
                        await cur.execute(
                            """
                            INSERT INTO approval_actions (
                                key, user_id, thread_id, action_type, description, status, created_at, updated_at, expires_at, data
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, COALESCE(%s::timestamptz, NOW()), NOW(), %s::timestamptz, %s::jsonb)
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
        logger.debug("approval_action_saved", key=key)

    async def load(self, key: str) -> dict[str, Any] | None:
        cached = self._cache.get(key)
        if cached is not None:
            return cached

        pool = self._get_pool()
        if not pool:
            return None

        async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT data FROM approval_actions WHERE key = %s",
                (key,),
            )
            row = await cur.fetchone()
        if not row:
            return None
        data = row["data"]
        self._cache[key] = data
        return data

    async def delete(self, key: str) -> bool:
        deleted_from_cache = self._cache.pop(key, None) is not None
        pool = self._get_pool()
        if not pool:
            return deleted_from_cache

        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute("DELETE FROM approval_actions WHERE key = %s", (key,))
            deleted_from_db = cur.rowcount > 0
        return deleted_from_cache or deleted_from_db

    async def list_keys(self, prefix: str = "") -> list[str]:
        pool = self._get_pool()
        if not pool:
            return [k for k in self._cache if k.startswith(prefix)]

        pattern = f"{prefix}%"
        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                "SELECT key FROM approval_actions WHERE key LIKE %s ORDER BY updated_at DESC",
                (pattern,),
            )
            rows = await cur.fetchall()
        keys = [row[0] for row in rows]
        if keys:
            return keys
        return [k for k in self._cache if k.startswith(prefix)]

    async def get_pending(self, user_id: str | None = None) -> list[dict]:
        """Get all pending approval actions."""
        pool = self._get_pool()
        if pool:
            async with pool.connection() as conn:
                async with conn.cursor(row_factory=dict_row) as cur:
                    if user_id:
                        await cur.execute(
                            """
                            SELECT data
                            FROM approval_actions
                            WHERE status = 'pending' AND user_id = %s
                            ORDER BY updated_at DESC
                            """,
                            (user_id,),
                        )
                    else:
                        await cur.execute(
                            """
                            SELECT data
                            FROM approval_actions
                            WHERE status = 'pending'
                            ORDER BY updated_at DESC
                            """
                        )
                    rows = await cur.fetchall()
            data = [row["data"] for row in rows]
            for item in data:
                self._cache[item["id"]] = item
            return data

        return [
            value
            for value in self._cache.values()
            if value.get("status") == "pending"
            and (user_id is None or value.get("user_id") == user_id)
        ]


class MemoryStore(PersistentStore):
    """Persistent store for short-term conversation memory."""

    def __init__(self, pool_provider: PoolProvider | None = None) -> None:
        super().__init__(pool_provider)
        self._cache: dict[str, list[dict]] = {}

    async def initialize(self) -> None:
        """Create conversation_memory table."""
        pool = self._get_pool()
        if pool:
            async with pool.connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS conversation_memory (
                            entry_id BIGSERIAL PRIMARY KEY,
                            session_id TEXT NOT NULL,
                            user_id TEXT NOT NULL DEFAULT 'default',
                            thread_id TEXT NOT NULL DEFAULT '',
                            role TEXT NOT NULL DEFAULT 'system',
                            content TEXT NOT NULL DEFAULT '',
                            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                            data JSONB NOT NULL
                        )
                        """
                    )
                    await cur.execute(
                        "ALTER TABLE conversation_memory ADD COLUMN IF NOT EXISTS user_id TEXT NOT NULL DEFAULT 'default'"
                    )
                    await cur.execute(
                        "ALTER TABLE conversation_memory ADD COLUMN IF NOT EXISTS thread_id TEXT NOT NULL DEFAULT ''"
                    )
                    await cur.execute(
                        "ALTER TABLE conversation_memory ADD COLUMN IF NOT EXISTS data JSONB NOT NULL DEFAULT '{}'::jsonb"
                    )
                    await cur.execute(
                        """
                        UPDATE conversation_memory
                        SET user_id = COALESCE(NULLIF(metadata->>'user_id', ''), user_id, 'default'),
                            thread_id = COALESCE(metadata->>'thread_id', thread_id, ''),
                            data = CASE
                                WHEN data = '{}'::jsonb THEN jsonb_build_object(
                                    'role', role,
                                    'content', content,
                                    'metadata', metadata,
                                    '_timestamp', created_at
                                )
                                ELSE data
                            END
                        """
                    )
                    await cur.execute(
                        "CREATE INDEX IF NOT EXISTS idx_conversation_memory_user_session ON conversation_memory (user_id, session_id, created_at DESC)"
                    )
                    await cur.execute(
                        "CREATE INDEX IF NOT EXISTS idx_conversation_memory_thread_id ON conversation_memory (thread_id, created_at DESC)"
                    )
        logger.info("memory_store_initialized")

    async def save(self, key: str, data: dict[str, Any]) -> None:
        if key not in self._cache:
            self._cache[key] = []
        payload = {**data, "_timestamp": datetime.now(UTC).isoformat()}
        self._cache[key].append(payload)
        scoped_thread_id, scoped_user_id = _split_scoped_key(key)
        user_id = (
            payload.get("user_id")
            or payload.get("metadata", {}).get("user_id")
            or scoped_user_id
            or "default"
        )
        thread_id = (
            payload.get("thread_id")
            or payload.get("metadata", {}).get("thread_id")
            or scoped_thread_id
        )
        pool = self._get_pool()
        if pool:
            async with pool.connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        INSERT INTO conversation_memory (session_id, user_id, thread_id, role, content, metadata, data)
                        VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
                        """,
                        (
                            key,
                            user_id,
                            thread_id,
                            payload.get("role", "system"),
                            payload.get("content", ""),
                            json.dumps(payload.get("metadata", {}), default=_json_default),
                            json.dumps(payload, default=_json_default),
                        ),
                    )
        logger.debug("memory_entry_saved", key=key)

    async def load(self, key: str) -> dict[str, Any] | None:
        entries = self._cache.get(key)
        if entries:
            return {"entries": entries}

        pool = self._get_pool()
        if not pool:
            return None

        async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                    SELECT data
                    FROM conversation_memory
                    WHERE session_id = %s
                    ORDER BY created_at ASC
                    """,
                (key,),
            )
            rows = await cur.fetchall()
        if not rows:
            return None
        data = [row["data"] for row in rows]
        self._cache[key] = data
        return {"entries": data}

    async def delete(self, key: str) -> bool:
        deleted_from_cache = self._cache.pop(key, None) is not None
        pool = self._get_pool()
        if not pool:
            return deleted_from_cache

        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute("DELETE FROM conversation_memory WHERE session_id = %s", (key,))
            deleted_from_db = cur.rowcount > 0
        return deleted_from_cache or deleted_from_db

    async def list_keys(self, prefix: str = "") -> list[str]:
        pool = self._get_pool()
        if not pool:
            return [k for k in self._cache if k.startswith(prefix)]

        pattern = f"{prefix}%"
        async with pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT DISTINCT session_id FROM conversation_memory WHERE session_id LIKE %s ORDER BY session_id",
                    (pattern,),
                )
                rows = await cur.fetchall()
        return [row[0] for row in rows]

    async def get_history(self, session_id: str, limit: int = 20) -> list[dict]:
        """Get conversation history for a session."""
        pool = self._get_pool()
        if pool:
            async with pool.connection() as conn:
                async with conn.cursor(row_factory=dict_row) as cur:
                    await cur.execute(
                        """
                        SELECT data
                        FROM conversation_memory
                        WHERE session_id = %s
                        ORDER BY created_at DESC
                        LIMIT %s
                        """,
                        (session_id, limit),
                    )
                    rows = await cur.fetchall()
            history = [row["data"] for row in reversed(rows)]
            if history:
                self._cache[session_id] = history
            return history

        entries = self._cache.get(session_id, [])
        return entries[-limit:]


class TaskStore(PersistentStore):
    """Persistent store for background task queue."""

    def __init__(self, pool_provider: PoolProvider | None = None) -> None:
        super().__init__(pool_provider)
        self._cache: dict[str, dict] = {}

    async def initialize(self) -> None:
        """Create task_queue table."""
        pool = self._get_pool()
        if pool:
            async with pool.connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS task_queue (
                            key TEXT PRIMARY KEY,
                            user_id TEXT NOT NULL DEFAULT 'default',
                            thread_id TEXT NOT NULL DEFAULT '',
                            name TEXT NOT NULL DEFAULT '',
                            status TEXT NOT NULL,
                            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                            completed_at TIMESTAMPTZ,
                            data JSONB NOT NULL
                        )
                        """
                    )
                    await cur.execute("ALTER TABLE task_queue ADD COLUMN IF NOT EXISTS key TEXT")
                    await cur.execute(
                        "ALTER TABLE task_queue ADD COLUMN IF NOT EXISTS user_id TEXT NOT NULL DEFAULT 'default'"
                    )
                    await cur.execute(
                        "ALTER TABLE task_queue ADD COLUMN IF NOT EXISTS thread_id TEXT NOT NULL DEFAULT ''"
                    )
                    await cur.execute(
                        "ALTER TABLE task_queue ADD COLUMN IF NOT EXISTS data JSONB NOT NULL DEFAULT '{}'::jsonb"
                    )
                    await cur.execute(
                        "CREATE UNIQUE INDEX IF NOT EXISTS idx_task_queue_key_unique ON task_queue (key) WHERE key IS NOT NULL"
                    )
                    await cur.execute(
                        """
                        DO $$
                        BEGIN
                            IF EXISTS (
                                SELECT 1 FROM information_schema.columns
                                WHERE table_name = 'task_queue' AND column_name = 'id'
                            ) THEN
                                EXECUTE 'UPDATE task_queue SET key = COALESCE(key, id::text) WHERE key IS NULL';
                            END IF;
                        END $$
                        """
                    )
                    await cur.execute(
                        """
                        UPDATE task_queue
                        SET user_id = COALESCE(NULLIF(data->>'user_id', ''), user_id, 'default'),
                            thread_id = COALESCE(data->>'thread_id', thread_id, ''),
                            data = CASE
                                WHEN data = '{}'::jsonb THEN jsonb_build_object(
                                    'name', name,
                                    'status', status,
                                    'completed_at', completed_at
                                )
                                ELSE data
                            END
                        """
                    )
                    await cur.execute(
                        "CREATE INDEX IF NOT EXISTS idx_task_queue_user_status ON task_queue (user_id, status, updated_at DESC)"
                    )
        logger.info("task_store_initialized")

    async def save(self, key: str, data: dict[str, Any]) -> None:
        payload = {**data, "_updated_at": datetime.now(UTC).isoformat()}
        self._cache[key] = payload
        thread_id = payload.get("thread_id", "")
        user_id = payload.get("user_id") or _split_scoped_key(thread_id)[1] or "default"
        pool = self._get_pool()
        if pool:
            async with pool.connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        UPDATE task_queue
                        SET user_id = %s,
                            thread_id = %s,
                            name = %s,
                            status = %s,
                            updated_at = NOW(),
                            completed_at = %s::timestamptz,
                            data = %s::jsonb
                        WHERE key = %s
                        """,
                        (
                            user_id,
                            thread_id,
                            payload.get("name", ""),
                            payload.get("status", "pending"),
                            payload.get("completed_at"),
                            json.dumps(payload, default=_json_default),
                            key,
                        ),
                    )
                    if cur.rowcount == 0:
                        await cur.execute(
                            """
                            INSERT INTO task_queue (key, user_id, thread_id, name, status, created_at, updated_at, completed_at, data)
                            VALUES (%s, %s, %s, %s, %s, COALESCE(%s::timestamptz, NOW()), NOW(), %s::timestamptz, %s::jsonb)
                            """,
                            (
                                key,
                                user_id,
                                thread_id,
                                payload.get("name", ""),
                                payload.get("status", "pending"),
                                payload.get("created_at"),
                                payload.get("completed_at"),
                                json.dumps(payload, default=_json_default),
                            ),
                        )
        logger.debug("task_saved", key=key)

    async def load(self, key: str) -> dict[str, Any] | None:
        cached = self._cache.get(key)
        if cached is not None:
            return cached

        pool = self._get_pool()
        if not pool:
            return None

        async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("SELECT data FROM task_queue WHERE key = %s", (key,))
            row = await cur.fetchone()
        if not row:
            return None
        data = row["data"]
        self._cache[key] = data
        return data

    async def delete(self, key: str) -> bool:
        deleted_from_cache = self._cache.pop(key, None) is not None
        pool = self._get_pool()
        if not pool:
            return deleted_from_cache

        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute("DELETE FROM task_queue WHERE key = %s", (key,))
            deleted_from_db = cur.rowcount > 0
        return deleted_from_cache or deleted_from_db

    async def list_keys(self, prefix: str = "") -> list[str]:
        pool = self._get_pool()
        if not pool:
            return [k for k in self._cache if k.startswith(prefix)]

        pattern = f"{prefix}%"
        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                "SELECT key FROM task_queue WHERE key LIKE %s ORDER BY updated_at DESC",
                (pattern,),
            )
            rows = await cur.fetchall()
        return [row[0] for row in rows]

    async def get_by_status(self, status: str) -> list[dict]:
        """Get tasks filtered by status."""
        pool = self._get_pool()
        if pool:
            async with pool.connection() as conn:
                async with conn.cursor(row_factory=dict_row) as cur:
                    await cur.execute(
                        "SELECT data FROM task_queue WHERE status = %s ORDER BY updated_at DESC",
                        (status,),
                    )
                    rows = await cur.fetchall()
            data = [row["data"] for row in rows]
            for item in data:
                self._cache[item.get("id", item.get("key", ""))] = item
            return data

        return [v for v in self._cache.values() if v.get("status") == status]
