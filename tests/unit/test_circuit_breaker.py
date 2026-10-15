"""Unit tests for the circuit breaker module."""

import time

import pytest

from src.core.circuit_breaker import (
    CircuitBreaker,
    CircuitBreakerError,
    CircuitState,
)


async def _success() -> str:
    return "ok"


async def _failure() -> str:
    raise ValueError("service error")


class TestCircuitBreakerClosed:
    @pytest.mark.asyncio
    async def test_allows_requests_when_closed(self):
        breaker = CircuitBreaker("test", failure_threshold=3)
        wrapped = breaker(_success)
        result = await wrapped()
        assert result == "ok"
        assert breaker.state == CircuitState.CLOSED

    @pytest.mark.asyncio
    async def test_opens_after_failure_threshold(self):
        breaker = CircuitBreaker("test", failure_threshold=3)
        wrapped = breaker(_failure)

        for _ in range(3):
            with pytest.raises(ValueError):
                await wrapped()

        assert breaker.state == CircuitState.OPEN

    @pytest.mark.asyncio
    async def test_blocks_requests_when_open(self):
        breaker = CircuitBreaker("test", failure_threshold=2, recovery_timeout=60.0)
        wrapped = breaker(_failure)

        for _ in range(2):
            with pytest.raises(ValueError):
                await wrapped()

        with pytest.raises(CircuitBreakerError) as exc_info:
            await wrapped()

        assert exc_info.value.service_name == "test"
        assert exc_info.value.retry_after > 0


class TestCircuitBreakerRecovery:
    @pytest.mark.asyncio
    async def test_transitions_to_half_open_after_timeout(self):
        breaker = CircuitBreaker(
            "test",
            failure_threshold=2,
            recovery_timeout=0.1,  # 100ms for fast test
        )
        wrapped = breaker(_failure)

        for _ in range(2):
            with pytest.raises(ValueError):
                await wrapped()

        assert breaker.state == CircuitState.OPEN

        # Wait for recovery timeout
        time.sleep(0.15)

        assert breaker.state == CircuitState.HALF_OPEN

    @pytest.mark.asyncio
    async def test_closes_after_success_in_half_open(self):
        breaker = CircuitBreaker(
            "test",
            failure_threshold=2,
            recovery_timeout=0.1,
            success_threshold=2,
        )

        # Open the circuit
        fail_wrapped = breaker(_failure)
        for _ in range(2):
            with pytest.raises(ValueError):
                await fail_wrapped()

        assert breaker.state == CircuitState.OPEN

        # Wait for half-open
        time.sleep(0.15)

        # Succeed in half-open
        success_wrapped = breaker(_success)
        await success_wrapped()
        await success_wrapped()

        assert breaker.state == CircuitState.CLOSED
        assert breaker._failure_count == 0


class TestCircuitBreakerReset:
    def test_reset_clears_state(self):
        breaker = CircuitBreaker("test", failure_threshold=2)
        breaker._state = CircuitState.OPEN
        breaker._failure_count = 5

        breaker.reset()

        assert breaker.state == CircuitState.CLOSED
        assert breaker._failure_count == 0
        assert breaker._success_count == 0