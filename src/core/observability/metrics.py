from prometheus_client import Counter, Gauge, Histogram

# Agent metrics
AGENT_INVOCATIONS = Counter(
    "agent_invocations_total",
    "Total number of agent invocations",
    ["agent_name", "status"],
)

AGENT_DURATION = Histogram(
    "agent_duration_seconds",
    "Time spent in agent processing",
    ["agent_name"],
    buckets=[0.1, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0],
)

# Workflow metrics (end-to-end latency - requested by assessment)
WORKFLOW_LATENCY = Histogram(
    "workflow_latency_seconds",
    "End-to-end workflow latency (email processed to completion)",
    ["workflow_type", "status"],  # "supervisor"/"chain", "success"/"error"
    buckets=[1.0, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0],
)

# Email processing metrics
EMAILS_PROCESSED = Counter(
    "emails_processed_total",
    "Total emails processed",
    ["action", "priority"],
)

# Approval queue metrics
PENDING_APPROVALS = Gauge(
    "pending_approvals",
    "Number of actions awaiting human approval",
)

# Memory metrics
MEMORY_OPERATIONS = Counter(
    "memory_operations_total",
    "Memory store operations",
    ["operation", "store_type"],
)

# MCP connection metrics
MCP_CONNECTIONS = Gauge(
    "mcp_connections_active",
    "Number of active MCP server connections",
    ["server_name"],
)

MCP_CONNECTION_ERRORS = Counter(
    "mcp_connection_errors_total",
    "MCP connection errors (circuit breaker trips)",
    ["server_name"],
)

# Load test metrics (set by load_test.py)
LOAD_TEST_RPS = Gauge(
    "load_test_rps",
    "Requests per second during load test",
)

LOAD_TEST_LATENCY_P50 = Gauge(
    "load_test_latency_p50_ms",
    "P50 latency in milliseconds during load test",
)

LOAD_TEST_LATENCY_P95 = Gauge(
    "load_test_latency_p95_ms",
    "P95 latency in milliseconds during load test",
)

LOAD_TEST_LATENCY_P99 = Gauge(
    "load_test_latency_p99_ms",
    "P99 latency in milliseconds during load test",
)

LOAD_TEST_ERROR_RATE = Gauge(
    "load_test_error_rate_percent",
    "Error rate percentage during load test",
)

LOAD_TEST_TOTAL_REQUESTS = Gauge(
    "load_test_total_requests",
    "Total number of requests during load test",
)
