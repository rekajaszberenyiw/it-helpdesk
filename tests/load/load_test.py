"""Asynchronous load testing for the email agent FastAPI endpoints.

Simulates concurrent user traffic against:
- POST /api/v1/emails/process
- POST /api/v1/approvals/decide

Metrics:
- RPS (Requests Per Second)
- P50, P95, P99 latency
- Error rate
- Workflow interrupt handling (approval decisions with modifications)

Usage:
    python -m tests.load.load_test
    python -m tests.load.load_test --concurrency 20 --duration 30
"""

import argparse
import asyncio
import statistics
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from src.core.observability.logging import get_logger
from src.core.observability.metrics import (
    LOAD_TEST_ERROR_RATE,
    LOAD_TEST_LATENCY_P50,
    LOAD_TEST_LATENCY_P95,
    LOAD_TEST_LATENCY_P99,
    LOAD_TEST_RPS,
    LOAD_TEST_TOTAL_REQUESTS,
)


@dataclass
class LoadTestResult:
    """Result of a single request."""
    endpoint: str
    latency_ms: float
    status_code: int
    success: bool
    error: str | None = None


@dataclass
class LoadTestMetrics:
    """Aggregated load test metrics."""
    total_requests: int = 0
    successful_requests: int = 0
    failed_requests: int = 0
    latencies: list[float] = field(default_factory=list)
    start_time: float = 0.0
    end_time: float = 0.0

    @property
    def rps(self) -> float:
        duration = self.end_time - self.start_time
        return self.total_requests / duration if duration > 0 else 0.0

    @property
    def p50(self) -> float:
        return statistics.median(self.latencies) if self.latencies else 0.0

    @property
    def p95(self) -> float:
        if not self.latencies:
            return 0.0
        sorted_l = sorted(self.latencies)
        idx = int(len(sorted_l) * 0.95)
        return sorted_l[min(idx, len(sorted_l) - 1)]

    @property
    def p99(self) -> float:
        if not self.latencies:
            return 0.0
        sorted_l = sorted(self.latencies)
        idx = int(len(sorted_l) * 0.99)
        return sorted_l[min(idx, len(sorted_l) - 1)]

    @property
    def avg_latency(self) -> float:
        return statistics.mean(self.latencies) if self.latencies else 0.0

    @property
    def error_rate(self) -> float:
        return (self.failed_requests / self.total_requests * 100) if self.total_requests else 0.0


def _make_test_email(email_id: str, thread_id: str) -> dict[str, Any]:
    """Create a test email payload."""
    return {
        "email": {
            "id": email_id,
            "thread_id": thread_id,
            "user_id": "load-test-user",
            "from_address": {
                "name": f"User {email_id}",
                "email": f"user{email_id}@example.com",
            },
            "to_addresses": [
                {"name": "Me", "email": "me@company.com"}
            ],
            "subject": f"Load Test Email {email_id}",
            "body": f"This is a load test email #{email_id}. "
                    f"Generated at {datetime.now(UTC).isoformat()}. "
                    f"Please review and respond.",
            "timestamp": datetime.now(UTC).isoformat(),
            "labels": [],
        }
    }


def _make_approval_decision(action_id: str, modify: bool = False) -> dict[str, Any]:
    """Create an approval decision payload."""
    payload = {
        "action_id": action_id,
        "status": "approved",
        "feedback": "Approved via load test",
        "resume_workflow": False,
    }
    if modify:
        payload["modifications"] = {
            "body": "Modified reply body from load test",
        }
    return payload


async def run_email_process_test(
    client: httpx.AsyncClient,
    base_url: str,
    request_count: int,
    metrics: LoadTestMetrics,
    semaphore: asyncio.Semaphore,
) -> None:
    """Run concurrent email processing requests."""
    for i in range(request_count):
        async with semaphore:
            email_id = f"load-{int(time.time()*1000)}-{i}"
            thread_id = f"thread-{i % 10}"
            payload = _make_test_email(email_id, thread_id)

            start = time.time()
            try:
                async with client.stream("POST", f"{base_url}/api/v1/emails/process", json=payload) as response:
                    # Read response to complete the request
                    await response.aread()
                    latency_ms = (time.time() - start) * 1000

                    result = LoadTestResult(
                        endpoint="/emails/process",
                        latency_ms=latency_ms,
                        status_code=response.status_code,
                        success=response.status_code < 500,
                    )

                    metrics.total_requests += 1
                    metrics.latencies.append(latency_ms)
                    if result.success:
                        metrics.successful_requests += 1
                    else:
                        metrics.failed_requests += 1

            except httpx.TimeoutException:
                latency_ms = (time.time() - start) * 1000
                metrics.total_requests += 1
                metrics.latencies.append(latency_ms)
                metrics.failed_requests += 1
            except Exception:
                latency_ms = (time.time() - start) * 1000
                metrics.total_requests += 1
                metrics.latencies.append(latency_ms)
                metrics.failed_requests += 1


async def run_approval_decision_test(
    client: httpx.AsyncClient,
    base_url: str,
    request_count: int,
    metrics: LoadTestMetrics,
    semaphore: asyncio.Semaphore,
) -> None:
    """Run concurrent approval decision requests."""
    for i in range(request_count):
        async with semaphore:
            action_id = f"action-load-{i}"
            # Alternate between approve and modify
            modify = i % 3 == 0
            payload = _make_approval_decision(action_id, modify=modify)

            start = time.time()
            try:
                response = await client.post(
                    f"{base_url}/api/v1/approvals/decide",
                    json=payload,
                )
                latency_ms = (time.time() - start) * 1000

                result = LoadTestResult(
                    endpoint="/approvals/decide",
                    latency_ms=latency_ms,
                    status_code=response.status_code,
                    success=response.status_code < 500,
                )

                metrics.total_requests += 1
                metrics.latencies.append(latency_ms)
                if result.success:
                    metrics.successful_requests += 1
                else:
                    metrics.failed_requests += 1

            except httpx.TimeoutException:
                latency_ms = (time.time() - start) * 1000
                metrics.total_requests += 1
                metrics.latencies.append(latency_ms)
                metrics.failed_requests += 1
            except Exception:
                latency_ms = (time.time() - start) * 1000
                metrics.total_requests += 1
                metrics.latencies.append(latency_ms)
                metrics.failed_requests += 1


def print_load_report(metrics: LoadTestMetrics, concurrency: int, duration: float) -> None:
    """Print a formatted load test report."""
    print("\n" + "=" * 70)
    print("  LOAD TEST REPORT")
    print("=" * 70)

    print("\n  Configuration:")
    print(f"    Concurrency:     {concurrency} virtual users")
    print(f"    Duration:        {duration:.1f}s")
    print(f"    Total Requests:  {metrics.total_requests}")

    print("\n  Throughput:")
    print(f"    RPS:             {metrics.rps:.2f} requests/second")

    print("\n  Latency:")
    print(f"    Average:         {metrics.avg_latency:>8.2f}ms")
    print(f"    P50:             {metrics.p50:>8.2f}ms")
    print(f"    P95:             {metrics.p95:>8.2f}ms")
    print(f"    P99:             {metrics.p99:>8.2f}ms")

    print("\n  Reliability:")
    print(f"    Successful:      {metrics.successful_requests:>6} ({100 - metrics.error_rate:.1f}%)")
    print(f"    Failed:          {metrics.failed_requests:>6} ({metrics.error_rate:.1f}%)")

    print("\n" + "=" * 70)


async def run_load_test(
    base_url: str = "http://localhost:8000",
    concurrency: int = 10,
    duration: float = 30.0,
    email_ratio: float = 0.7,
) -> LoadTestMetrics:
    """Run the full load test.

    Args:
        base_url: Base URL of the FastAPI server
        concurrency: Number of concurrent virtual users
        duration: Test duration in seconds
        email_ratio: Ratio of email processing vs approval requests (0.7 = 70% email, 30% approval)

    Returns:
        LoadTestMetrics with all results
    """
    metrics = LoadTestMetrics()
    metrics.start_time = time.time()

    # Calculate request counts based on duration and concurrency
    # Estimate ~2s per request, so ~concurrency*2 requests per second
    estimated_rps = concurrency * 0.5
    total_requests = int(estimated_rps * duration)
    email_requests = int(total_requests * email_ratio)
    approval_requests = total_requests - email_requests

    print("\n  Load Test Configuration:")
    print(f"    Base URL:        {base_url}")
    print(f"    Concurrency:     {concurrency}")
    print(f"    Duration:        {duration:.1f}s")
    print(f"    Email Requests:  {email_requests}")
    print(f"    Approval Reqs:   {approval_requests}")
    print(f"    Estimated Total: {total_requests}")

    # Semaphore to limit concurrency
    semaphore = asyncio.Semaphore(concurrency)

    # HTTP client with timeouts
    timeout = httpx.Timeout(30.0, connect=5.0)
    async with httpx.AsyncClient(timeout=timeout, http2=False) as client:
        # Check server health
        try:
            health = await client.get(f"{base_url}/health")
            if health.status_code != 200:
                print(f"  ⚠️  Server health check failed (status {health.status_code})")
        except Exception as e:
            print(f"  ❌ Server unreachable: {e}")
            print("  Make sure the server is running: docker-compose up --build -d")
            return metrics

        print("\n  Starting load test...")

        # Run both test types concurrently
        await asyncio.gather(
            run_email_process_test(client, base_url, email_requests, metrics, semaphore),
            run_approval_decision_test(client, base_url, approval_requests, metrics, semaphore),
        )

    metrics.end_time = time.time()
    print_load_report(metrics, concurrency, duration)

    # Publish metrics to Prometheus (available via /metrics endpoint)
    LOAD_TEST_RPS.set(metrics.rps)
    LOAD_TEST_LATENCY_P50.set(metrics.p50)
    LOAD_TEST_LATENCY_P95.set(metrics.p95)
    LOAD_TEST_LATENCY_P99.set(metrics.p99)
    LOAD_TEST_ERROR_RATE.set(metrics.error_rate)
    LOAD_TEST_TOTAL_REQUESTS.set(metrics.total_requests)

    logger = get_logger(__name__)
    logger.info(
        "load_test_metrics_published_to_prometheus",
        rps=metrics.rps,
        p50=metrics.p50,
        p95=metrics.p95,
        p99=metrics.p99,
        error_rate=metrics.error_rate,
        total_requests=metrics.total_requests,
    )

    return metrics


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(description="Load test the email agent API")
    parser.add_argument(
        "--base-url",
        default="http://localhost:8000",
        help="Base URL of the FastAPI server",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=10,
        help="Number of concurrent virtual users (default: 10)",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=30.0,
        help="Test duration in seconds (default: 30)",
    )
    parser.add_argument(
        "--email-ratio",
        type=float,
        default=0.7,
        help="Ratio of email processing requests (0.0-1.0, default: 0.7)",
    )

    args = parser.parse_args()
    asyncio.run(run_load_test(
        base_url=args.base_url,
        concurrency=args.concurrency,
        duration=args.duration,
        email_ratio=args.email_ratio,
    ))


if __name__ == "__main__":
    main()