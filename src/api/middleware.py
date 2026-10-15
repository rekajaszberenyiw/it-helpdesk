"""FastAPI middleware for request tracing, error handling, correlation IDs, and rate limiting."""

import hmac
import time
import uuid
from dataclasses import dataclass, field

import structlog
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from src.core.config import get_settings
from src.core.observability.logging import get_logger

logger = get_logger(__name__)


@dataclass
class _TokenBucket:
    """Token bucket for rate limiting."""

    capacity: float
    tokens: float = field(default=0.0)
    refill_rate: float = 1.0  # tokens per second
    last_refill: float = field(default=0.0)

    def consume(self, now: float | None = None) -> bool:
        if now is None:
            now = time.time()
        if self.last_refill == 0:
            self.last_refill = now
            self.tokens = self.capacity
            return True

        elapsed = now - self.last_refill
        self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_rate)
        self.last_refill = now

        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return True
        return False


class _RateLimiter:
    """Per-IP rate limiter with token buckets."""

    def __init__(self) -> None:
        self._buckets: dict[str, _TokenBucket] = {}
        self._bucket_ttl = 3600
        self._max_buckets = 10_000

    def configure(self, bucket_ttl: int, max_buckets: int) -> None:
        self._bucket_ttl = bucket_ttl
        self._max_buckets = max_buckets

    def _get_bucket(self, key: str, capacity: float, rate: float) -> _TokenBucket:
        if key not in self._buckets:
            # Evict stale buckets if we're approaching the limit
            if len(self._buckets) >= self._max_buckets:
                self._evict_stale()
            self._buckets[key] = _TokenBucket(capacity=capacity, refill_rate=rate)
        return self._buckets[key]

    def is_allowed(self, key: str, capacity: float, rate: float) -> bool:
        bucket = self._get_bucket(key, capacity, rate)
        return bucket.consume()

    def _evict_stale(self) -> None:
        """Remove buckets that have not been used recently."""
        now = time.time()
        stale_keys = [
            k for k, v in self._buckets.items()
            if now - v.last_refill > self._bucket_ttl
        ]
        for k in stale_keys:
            del self._buckets[k]
        # If still over limit, remove the oldest buckets
        if len(self._buckets) >= self._max_buckets:
            oldest = sorted(
                self._buckets.items(), key=lambda item: item[1].last_refill
            )[:len(self._buckets) // 2]
            for k, _ in oldest:
                del self._buckets[k]


# Module-level singleton
_rate_limiter = _RateLimiter()


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Rate limiting middleware for FastAPI."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        settings = get_settings()

        if not settings.rate_limit_enabled:
            return await call_next(request)

        exempt_paths = [p.strip() for p in settings.rate_limit_exempt_paths.split(",") if p.strip()]

        # Skip rate limiting for health checks
        if request.url.path in exempt_paths:
            return await call_next(request)

        _rate_limiter.configure(
            bucket_ttl=settings.rate_limit_bucket_ttl_seconds,
            max_buckets=settings.rate_limit_max_buckets,
        )

        # Get client IP
        client_ip = request.client.host if request.client else "unknown"

        # Check rate limit
        if not _rate_limiter.is_allowed(
            client_ip,
            capacity=settings.rate_limit_capacity,
            rate=settings.rate_limit_refill_rate,
        ):
            logger.warning("rate_limit_exceeded", client_ip=client_ip)
            return JSONResponse(
                status_code=429,
                content={
                    "detail": "Rate limit exceeded. Please try again later.",
                    "retry_after": 1,
                },
            )

        response: Response = await call_next(request)
        return response


class AuthMiddleware(BaseHTTPMiddleware):
    """Simple API key authentication middleware.

    Expects the API key in the `X-API-Key` header.
    Skips authentication for health checks, metrics, and configured exempt paths.
    """

    def __init__(self, app) -> None:
        super().__init__(app)
        self._cache: dict[str, str] = {}  # hashed_key -> raw_key for O(1) lookup

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        settings = get_settings()

        # Skip auth for exempt paths
        exempt_paths = [p.strip() for p in settings.auth_exempt_paths.split(",")]
        if request.url.path in exempt_paths:
            return await call_next(request)

        # Skip auth if no API key is configured (development mode)
        if not settings.api_key:
            return await call_next(request)

        # Validate API key from header
        api_key = request.headers.get("X-API-Key")
        if not api_key:
            logger.warning(
                "auth_missing_api_key",
                client_ip=request.client.host if request.client else "unknown",
            )
            return JSONResponse(
                status_code=401,
                content={"detail": "Missing X-API-Key header."},
            )

        # Constant-time comparison to prevent timing attacks
        if not self._constant_time_compare(api_key, settings.api_key):
            logger.warning(
                "auth_invalid_api_key",
                client_ip=request.client.host if request.client else "unknown",
            )
            return JSONResponse(
                status_code=403,
                content={"detail": "Invalid API key."},
            )

        response: Response = await call_next(request)
        return response

    @staticmethod
    def _constant_time_compare(a: str, b: str) -> bool:
        """Constant-time string comparison to prevent timing attacks."""
        return hmac.compare_digest(a, b)


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Injects correlation ID and logs request lifecycle."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        settings = get_settings()
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        user_id = request.headers.get(settings.user_id_header_name, settings.default_user_id)
        start_time = time.perf_counter()

        request.state.user_id = user_id

        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            user_id=user_id,
            method=request.method,
            path=request.url.path,
        )

        try:
            response = await call_next(request)
            duration_ms = (time.perf_counter() - start_time) * 1000

            logger.info(
                "request_completed",
                status_code=response.status_code,
                duration_ms=round(duration_ms, 2),
            )

            response.headers["X-Request-ID"] = request_id
            response.headers["X-Duration-Ms"] = f"{duration_ms:.2f}"
            return response

        except Exception as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.error(
                "request_failed",
                error=str(exc),
                error_type=type(exc).__name__,
                duration_ms=round(duration_ms, 2),
            )
            raise
