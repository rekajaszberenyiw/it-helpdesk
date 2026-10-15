"""Circuit breaker pattern for external service calls.

Prevents cascading failures by stopping requests to a failing service
after a threshold of consecutive errors, then gradually recovering.

Thread-safe: Uses asyncio.Lock to protect mutable state from concurrent access.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from enum import Enum
from typing import ParamSpec, TypeVar

from src.core.observability.logging import get_logger

logger = get_logger(__name__)

T = TypeVar("T")
P = ParamSpec("P")


class CircuitState(Enum):
    """Circuit breaker states."""

    CLOSED = "closed"       # Normal operation, requests pass through
    OPEN = "open"           # Service failing, requests blocked
    HALF_OPEN = "half_open" # Testing if service recovered


class CircuitBreakerError(Exception):
    """Raised when the circuit breaker is open."""

    def __init__(self, service_name: str, retry_after: float) -> None:
        self.service_name = service_name
        self.retry_after = retry_after
        super().__init__(
            f"Circuit breaker for '{service_name}' is open. "
            f"Retry after {retry_after:.0f}s."
        )


class CircuitBreaker:
    """Circuit breaker for external service calls.

    Args:
        service_name: Name of the service (for logging/metrics).
        failure_threshold: Number of consecutive failures before opening.
        recovery_timeout: Seconds to wait before testing recovery (half-open).
        success_threshold: Consecutive successes in half-open to close circuit.
    """

    def __init__(
        self,
        service_name: str,
        failure_threshold: int = 5,
        recovery_timeout: float = 30.0,
        success_threshold: int = 2,
    ) -> None:
        self.service_name = service_name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.success_threshold = success_threshold

        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._last_failure_time: float = 0.0
        # Lock to protect mutable state from concurrent access
        self._lock = asyncio.Lock()

    @property
    def state(self) -> CircuitState:
        """Get current state, checking for automatic transitions.
        
        Note: This property is called inside the lock in __call__,
        so the state transition is protected there.
        """
        if self._state == CircuitState.OPEN:
            elapsed = time.time() - self._last_failure_time
            if elapsed >= self.recovery_timeout:
                logger.info(
                    "circuit_breaker_half_open",
                    service=self.service_name,
                )
                self._state = CircuitState.HALF_OPEN
                self._success_count = 0
        return self._state

    def __call__(
        self, func: Callable[P, Awaitable[T]]
    ) -> Callable[P, Awaitable[T]]:
        """Decorator to wrap an async function with circuit breaker logic."""

        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
            async with self._lock:
                current_state = self.state

                if current_state == CircuitState.OPEN:
                    retry_after = self.recovery_timeout - (
                        time.time() - self._last_failure_time
                    )
                    raise CircuitBreakerError(self.service_name, max(retry_after, 0))

            try:
                result = await func(*args, **kwargs)

                # Success handling (protected by lock)
                async with self._lock:
                    if current_state == CircuitState.HALF_OPEN:
                        self._success_count += 1
                        if self._success_count >= self.success_threshold:
                            logger.info(
                                "circuit_breaker_closed",
                                service=self.service_name,
                            )
                            self._state = CircuitState.CLOSED
                            self._failure_count = 0
                    else:  # CLOSED
                        self._failure_count = 0

                return result

            except CircuitBreakerError:
                raise

            except Exception as exc:
                # Failure handling (protected by lock)
                async with self._lock:
                    self._failure_count += 1
                    self._last_failure_time = time.time()

                    logger.warning(
                        "circuit_breaker_failure",
                        service=self.service_name,
                        failures=self._failure_count,
                        threshold=self.failure_threshold,
                        error=str(exc),
                    )

                    if (
                        self._failure_count >= self.failure_threshold
                        and current_state != CircuitState.OPEN
                    ):
                        logger.error(
                            "circuit_breaker_open",
                            service=self.service_name,
                            recovery_timeout=self.recovery_timeout,
                        )
                        self._state = CircuitState.OPEN

                raise

        return wrapper

    async def call(
        self,
        func: Callable[P, Awaitable[T]],
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> T:
        """Call an async function through the circuit breaker.

        Use this for inline wrapping when a decorator is impractical:
            result = await breaker.call(some_async_func, arg1, arg2)
        """
        # Check state under lock
        async with self._lock:
            current_state = self.state

            if current_state == CircuitState.OPEN:
                retry_after = self.recovery_timeout - (
                    time.time() - self._last_failure_time
                )
                raise CircuitBreakerError(self.service_name, max(retry_after, 0))

        try:
            result = await func(*args, **kwargs)

            # Success handling (protected by lock)
            async with self._lock:
                if current_state == CircuitState.HALF_OPEN:
                    self._success_count += 1
                    if self._success_count >= self.success_threshold:
                        logger.info(
                            "circuit_breaker_closed",
                            service=self.service_name,
                        )
                        self._state = CircuitState.CLOSED
                        self._failure_count = 0
                else:  # CLOSED
                    self._failure_count = 0

            return result

        except CircuitBreakerError:
            raise

        except Exception as exc:
            # Failure handling (protected by lock)
            async with self._lock:
                self._failure_count += 1
                self._last_failure_time = time.time()

                logger.warning(
                    "circuit_breaker_failure",
                    service=self.service_name,
                    failures=self._failure_count,
                    threshold=self.failure_threshold,
                    error=str(exc),
                )

                if (
                    self._failure_count >= self.failure_threshold
                    and current_state != CircuitState.OPEN
                ):
                    logger.error(
                        "circuit_breaker_open",
                        service=self.service_name,
                        recovery_timeout=self.recovery_timeout,
                    )
                    self._state = CircuitState.OPEN

            raise

    def reset(self) -> None:
        """Manually reset the circuit breaker to closed state."""
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        logger.info("circuit_breaker_reset", service=self.service_name)

    async def record_failure(self) -> None:
        """Record a failure (for non-decorator usage). Protected by lock."""
        async with self._lock:
            self._failure_count += 1
            self._last_failure_time = time.time()
            if self._failure_count >= self.failure_threshold:
                logger.warning(
                    "circuit_breaker_open",
                    service=self.service_name,
                    failures=self._failure_count,
                )
                self._state = CircuitState.OPEN