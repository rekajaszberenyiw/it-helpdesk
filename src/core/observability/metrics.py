from prometheus_client import Counter, Gauge, Histogram

# Supervisor routing
INTENT_CLASSIFICATIONS = Counter(
    "intent_classifications_total",
    "Intent classifications by the supervisor's intent worker",
    ["request_type"],  # chitchat, question, action
)

# Tool calls made by workflow workers (RAG subgraph and MCP side effects)
TOOL_CALLS = Counter(
    "tool_calls_total",
    "Tool calls made by workflow workers",
    ["tool", "status"],  # status: success, failed
)

TOOL_DURATION = Histogram(
    "tool_call_duration_seconds",
    "Latency of workflow tool calls",
    ["tool"],
    buckets=[0.1, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0, 60.0, 120.0],
)

# Approval queue metrics
PENDING_APPROVALS = Gauge(
    "pending_approvals",
    "Number of IT actions awaiting admin approval",
)

APPROVAL_DECISIONS = Counter(
    "approval_decisions_total",
    "Total approval decisions made",
    ["decision", "action_type"],  # decision: approved, rejected, modified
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
