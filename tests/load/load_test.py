"""Load testing for the IT Helpdesk & Security Agent FastAPI endpoints.

Tests the synchronous endpoint (POST /api/v1/chat/message/sync) which waits
for the full LangGraph workflow to complete — measuring real end-to-end latency
including LLM inference, RAG retrieval, and action composition.

Metrics:
- RPS (Requests Per Second)
- P50, P95, P99 latency (end-to-end workflow)
- Error rate

Usage:
    python -m tests.load.load_test
    python -m tests.load.load_test --concurrency 5 --num-requests 50
"""

import argparse
import asyncio
import json
import statistics
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from src.core.observability.logging import get_logger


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


# Simple greetings and small talk: routed to the chitchat node, no RAG or tools
CHITCHAT_QUERIES = [
    "Szia!",
    "Hello, how are you?",
    "Jó reggelt!",
    "Köszönöm, ez nagyon segített.",
    "Thanks, bye!",
    "Szép napot!",
    "Good morning",
    "Hogy vagy?",
    "Hi there",
    "Köszi, szia!",
]

# Full IT queries: routed to RAG or the action path
IT_QUERIES = [
    "My VPN connection keeps dropping every 10 minutes.",
    "How do I reset my Active Directory password?",
    "I need admin access to the production database.",
    "My laptop screen is cracked, I need a replacement.",
    "How do I connect to the corporate Wi-Fi?",
    "I received a suspicious phishing email from HR.",
    "Can you grant me AWS console access for staging?",
    "I'd like to request a second monitor for my workstation.",
    "What is the password policy for new accounts?",
    "My computer is running very slowly, can you help?",
]


def _make_test_query(request_id: int, thread_id: str, rag_every: int) -> dict[str, Any]:
    """Create a test query; every `rag_every`-th request is an IT query, the rest are chitchat."""
    if rag_every > 0 and request_id % rag_every == 0:
        query = IT_QUERIES[(request_id // rag_every) % len(IT_QUERIES)]
    else:
        query = CHITCHAT_QUERIES[request_id % len(CHITCHAT_QUERIES)]
    return {
        "user_query": query,
        "thread_id": thread_id,
        "user_id": f"load-test-user-{request_id % 5}",
    }



async def run_chat_sync_test(
    client: httpx.AsyncClient,
    base_url: str,
    request_id: int,
    metrics: LoadTestMetrics,
    semaphore: asyncio.Semaphore,
    rag_every: int,
) -> None:
    """Run a single synchronous chat request (full workflow end-to-end)."""
    async with semaphore:
        thread_id = f"load-thread-{request_id}"
        payload = _make_test_query(request_id, thread_id, rag_every)
        headers = {"X-User-ID": payload.pop("user_id"), "Content-Type": "application/json"}

        start = time.time()
        try:
            response = await client.post(
                f"{base_url}/api/v1/chat/message/sync",
                json=payload,
                headers=headers,
                timeout=300.0,
            )
            latency_ms = (time.time() - start) * 1000

            result = LoadTestResult(
                endpoint="/chat/message/sync",
                latency_ms=latency_ms,
                status_code=response.status_code,
                success=response.status_code == 200,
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
    """Print a formatted load test report with measured values only."""
    print("\n" + "=" * 70)
    print("  LOAD TEST REPORT — IT Helpdesk Agentic RAG Chatbot")
    print("=" * 70)

    print("\n  Configuration:")
    print("    Endpoint:        POST /api/v1/chat/message/sync")
    print(f"    Concurrency:     {concurrency} virtual users")
    print(f"    Duration:        {duration:.1f}s")
    print(f"    Total Requests:  {metrics.total_requests}")

    print("\n  Throughput:")
    print(f"    RPS:             {metrics.rps:.2f} requests/second")

    print("\n  Latency (end-to-end workflow):")
    print(f"    Average:         {metrics.avg_latency:>10.0f} ms")
    print(f"    P50 (median):    {metrics.p50:>10.0f} ms")
    print(f"    P95:             {metrics.p95:>10.0f} ms")
    print(f"    P99:             {metrics.p99:>10.0f} ms")
    if metrics.latencies:
        print(f"    Min:             {min(metrics.latencies):>10.0f} ms")
        print(f"    Max:             {max(metrics.latencies):>10.0f} ms")

    print("\n  Reliability:")
    print(
        f"    Successful:      {metrics.successful_requests:>6} "
        f"({100 - metrics.error_rate:.1f}%)"
    )
    print(f"    Failed:          {metrics.failed_requests:>6} ({metrics.error_rate:.1f}%)")

    print("=" * 70)


def print_json_results(metrics: LoadTestMetrics, concurrency: int, duration: float) -> dict:
    """Return results as a dict for JSON serialization."""
    return {
        "test_type": "load_test",
        "endpoint": "POST /api/v1/chat/message/sync",
        "concurrency": concurrency,
        "total_requests": metrics.total_requests,
        "successful_requests": metrics.successful_requests,
        "failed_requests": metrics.failed_requests,
        "duration_seconds": round(duration, 2),
        "rps": round(metrics.rps, 3),
        "latency_ms": {
            "avg": round(metrics.avg_latency, 1),
            "p50": round(metrics.p50, 1),
            "p95": round(metrics.p95, 1),
            "p99": round(metrics.p99, 1),
            "min": round(min(metrics.latencies), 1) if metrics.latencies else 0,
            "max": round(max(metrics.latencies), 1) if metrics.latencies else 0,
        },
        "error_rate_pct": round(metrics.error_rate, 2),
    }


async def run_load_test(
    base_url: str = "http://localhost:8000",
    concurrency: int = 5,
    num_requests: int = 50,
    rag_every: int = 10,
) -> LoadTestMetrics:
    """Run the load test against the synchronous chat endpoint.

    Args:
        base_url: Base URL of the FastAPI server
        concurrency: Number of concurrent virtual users
        num_requests: Total number of requests to send
        rag_every: Every N-th request is a RAG/action IT query, the rest are chitchat (0 = none)

    Returns:
        LoadTestMetrics with all results
    """
    metrics = LoadTestMetrics()
    metrics.start_time = time.time()

    print("\n  Load Test Configuration:")
    print(f"    Base URL:        {base_url}")
    print("    Endpoint:        POST /api/v1/chat/message/sync")
    print(f"    Concurrency:     {concurrency}")
    print(f"    Total Requests:  {num_requests}")
    print(f"    RAG every:       {rag_every} (0 = chitchat only)")

    # Semaphore to limit concurrency
    semaphore = asyncio.Semaphore(concurrency)

    # HTTP client with generous timeouts (LLM inference is slow)
    timeout = httpx.Timeout(300.0, connect=10.0)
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

        print("\n  Starting load test (sync endpoint — mixed chitchat and IT queries)...")
        print("  Note: every RAG-every-th request runs the RAG workflow; the rest are chitchat\n")

        # Run all requests with concurrency control
        tasks = [
            run_chat_sync_test(client, base_url, i, metrics, semaphore, rag_every)
            for i in range(num_requests)
        ]
        await asyncio.gather(*tasks)

    metrics.end_time = time.time()
    duration = metrics.end_time - metrics.start_time
    print_load_report(metrics, concurrency, duration)

    logger = get_logger(__name__)
    logger.info(
        "load_test_complete",
        rps=metrics.rps,
        p50=metrics.p50,
        p95=metrics.p95,
        p99=metrics.p99,
        error_rate=metrics.error_rate,
        total_requests=metrics.total_requests,
    )

    # Save JSON results
    results_dict = print_json_results(metrics, concurrency, duration)
    results_path = "load_test_results.json"
    with open(results_path, "w") as f:
        json.dump(results_dict, f, indent=2)
    print(f"\n  Results saved to {results_path}")

    return metrics


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(description="Load test the IT Helpdesk API (sync endpoint)")
    parser.add_argument(
        "--base-url",
        default="http://localhost:8000",
        help="Base URL of the FastAPI server",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=5,
        help="Number of concurrent virtual users (default: 5)",
    )
    parser.add_argument(
        "--num-requests",
        type=int,
        default=50,
        help="Total number of requests to send (default: 50)",
    )
    parser.add_argument(
        "--rag-every",
        type=int,
        default=10,
        help="Every N-th request is a RAG/action IT query, others are chitchat (0 = chitchat only)",
    )

    args = parser.parse_args()
    asyncio.run(run_load_test(
        base_url=args.base_url,
        concurrency=args.concurrency,
        num_requests=args.num_requests,
        rag_every=args.rag_every,
    ))


if __name__ == "__main__":
    main()