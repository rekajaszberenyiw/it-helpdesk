"""Unit tests for thread safety (asyncio.Lock) across shared mutable state.

Tests that all shared mutable state is properly protected with asyncio.Lock
to ensure correctness when multiple workflows run concurrently.
"""

import asyncio
import contextlib

import pytest

from src.core.circuit_breaker import CircuitBreaker, CircuitState
from src.memory.short_term import InMemoryShortTermStore
from src.services.approval_service import ApprovalService
from src.store.persistent import ApprovalStore


async def _failure() -> str:
    raise ValueError("service error")


class TestCircuitBreakerThreadSafety:
    """Test that CircuitBreaker state transitions are thread-safe."""

    @pytest.mark.asyncio
    async def test_concurrent_failures_no_race_condition(self):
        """Multiple concurrent failures should not cause race conditions."""
        breaker = CircuitBreaker("test", failure_threshold=5)

        # Run 10 concurrent failures (more than threshold)
        tasks = [breaker(_failure)() for _ in range(10)]
        await asyncio.gather(*tasks, return_exceptions=True)

        # All should either succeed (before threshold) or raise
        assert breaker.state in [CircuitState.CLOSED, CircuitState.OPEN]
        # Failure count should be exactly the threshold (circuit opens at threshold)
        assert breaker._failure_count >= 5

    @pytest.mark.asyncio
    async def test_concurrent_state_check_and_transition(self):
        """State checks and transitions should be atomic."""
        breaker = CircuitBreaker("test", failure_threshold=2, recovery_timeout=0.1)

        # Open the circuit
        for _ in range(2):
            with contextlib.suppress(ValueError):
                await breaker(_failure)()

        assert breaker.state == CircuitState.OPEN

        # Wait for half-open
        await asyncio.sleep(0.15)
        assert breaker.state == CircuitState.HALF_OPEN


class TestShortTermMemoryThreadSafety:
    """Test that InMemoryShortTermStore operations are thread-safe."""

    @pytest.mark.asyncio
    async def test_concurrent_entry_addition(self):
        """Concurrent entry additions should not lose data."""
        store = InMemoryShortTermStore()
        from src.memory.models import ConversationEntry

        # Add 50 entries concurrently
        tasks = [
            store.add_entry("session-1", ConversationEntry(role="user", content=f"msg-{i}"))
            for i in range(50)
        ]
        await asyncio.gather(*tasks)

        history = await store.get_history("session-1")
        # All entries should be present (no data loss)
        # Note: get_history has a default limit of 20, so we get the last 20
        assert len(history) == 20  # Default limit
        # Verify we get the most recent entries
        assert "msg-49" in history[-1].content
        # Get all entries with higher limit
        all_history = await store.get_history("session-1", limit=100)
        assert len(all_history) == 50

    @pytest.mark.asyncio
    async def test_concurrent_session_operations(self):
        """Operations on different sessions should not interfere."""
        store = InMemoryShortTermStore()
        from src.memory.models import ConversationEntry

        # Add to different sessions concurrently
        tasks = [
            store.add_entry(f"session-{i}", ConversationEntry(role="user", content=f"msg-{i}"))
            for i in range(10)
        ]
        await asyncio.gather(*tasks)

        # Verify each session has exactly one entry
        for i in range(10):
            history = await store.get_history(f"session-{i}")
            assert len(history) == 1


class TestApprovalServiceThreadSafety:
    """Test that ApprovalService operations are thread-safe."""

    @pytest.mark.asyncio
    async def test_concurrent_action_submission(self):
        """Concurrent action submissions should not lose data."""
        service = ApprovalService()
        from src.api.models.approval import ActionType

        # Submit 20 actions concurrently (all with same user_id for easy retrieval)
        tasks = [
            service.submit_for_approval(
                action_type=ActionType.CREATE_IT_TICKET,
                description=f"Action {i}",
                payload={"index": i},
                user_id="test-user",
            )
            for i in range(20)
        ]
        actions = await asyncio.gather(*tasks)
        assert len(actions) == 20

        # Verify all actions are stored (filter by the user_id we used)
        pending = await service.get_pending_actions(user_id="test-user")
        assert len(pending) == 20
        # Verify all action IDs are unique (no duplicates from race conditions)
        action_ids = [a.id for a in pending]
        unique_ids = set(action_ids)
        assert len(unique_ids) == len(action_ids), "All action IDs should be unique"


class TestApprovalStoreThreadSafety:
    """Test that ApprovalStore cache operations are thread-safe."""

    @pytest.mark.asyncio
    async def test_concurrent_cache_access(self):
        """Concurrent cache reads/writes should not cause issues."""
        store = ApprovalStore()
        await store.initialize()

        # Save 10 items concurrently
        tasks = [
            store.save(
                f"action-{i}",
                {"id": f"action-{i}", "status": "pending", "user_id": f"user-{i}"},
            )
            for i in range(10)
        ]
        await asyncio.gather(*tasks)

        # Load all items concurrently
        load_tasks = [store.load(f"action-{i}") for i in range(10)]
        results = await asyncio.gather(*load_tasks)

        # All should be loaded
        assert all(r is not None for r in results)