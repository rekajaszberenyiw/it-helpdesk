# Sample Logs & Metrics

This document shows real output from the Email Agent's observability stack.

## How to Capture Real Logs

### Option 1: Run the Demo (Standalone)
```bash
python -m demo.demo_flow
```
The demo runs the full workflow (triage -> compose -> human_approval) and prints
structured logs to stderr via structlog.

### Option 2: Run via Docker
```bash
docker-compose up --build -d
docker-compose logs -f email-agent
```

### Option 3: Hit the Metrics Endpoint
```bash
curl http://localhost:8000/metrics
```

---

## Sample Structured Logs (JSON Format - Production)

In production mode (`env=production`), structlog outputs JSON. The examples
below are real log lines captured from a Docker run that exercised memory
loading, triage, human approval, and execution.

Workflow path used in this capture:

```
context_check -> supervisor -> triage -> summarize -> compose -> human_approval -> decide -> execute -> done
```

### Context Check - Memory Loading

```json
{"context_ratio": 0.0, "should_summarize": false, "memory_sources": 0, "thread_id": "user-a:thread-001:8d9e9791", "user_id": "user-a", "event": "context_check_complete", "level": "info", "timestamp": "2026-08-04T17:46:40.545645Z"}
{"context_ratio": 0.0, "should_summarize": false, "memory_sources": 1, "thread_id": "user-a:thread-001:af35506c", "user_id": "user-a", "event": "context_check_complete", "level": "info", "timestamp": "2026-08-04T17:50:09.493875Z"}
```

The first email has no prior memory. The second run for the same user loads one
memory source, proving that previously stored long-term memory is being reused.

### Triage - Fact Stored in Long-Term Memory

```json
{"user_id": "user-a", "source": "triage:msg-001", "event": "fact_stored", "level": "info", "timestamp": "2026-08-04T17:47:43.633516Z"}
{"email_id": "msg-001", "thread_id": "user-a:thread-001:8d9e9791", "user_id": "user-a", "priority": "high", "labels": ["action_required"], "event": "triage_complete", "level": "info", "timestamp": "2026-08-04T17:47:43.633675Z"}
```

`fact_stored` shows the triage reasoning being persisted to ChromaDB.

### Compose - Draft Ready

```json
{"email_id": "msg-001", "thread_id": "user-a:thread-001:8d9e9791", "user_id": "user-a", "confidence": 0.8, "event": "compose_complete", "level": "info", "timestamp": "2026-08-04T17:49:49.824164Z"}
```

### Human Approval - Workflow Paused

```json
{"thread_id": "user-a:thread-001:8d9e9791", "user_id": "user-a", "pending_action_count": 1, "action_types": ["send_reply"], "event": "workflow_paused_waiting_for_human", "level": "info", "timestamp": "2026-08-04T17:50:02.367511Z"}
```

### Human Feedback - Preference Stored

```json
{"user_id": "demo-user", "key": "feedback_send_reply", "event": "preference_stored", "level": "info", "timestamp": "2026-08-04T17:45:22.584298Z"}
{"action_id": "53af17c4-5cd5-482c-8127-662b328fddc8", "category": "send_reply", "event": "feedback_stored", "user_id": "demo-user", "level": "info", "timestamp": "2026-08-04T17:45:22.584586Z"}
```

These two events show that approval feedback is stored as user preference data.

### Execute - Reply Sent and Contact Learned

```json
{"email_id": "msg-001", "to": "alice@company.com", "subject": "Q3 Budget Review - Action Needed", "body_preview": "KOSZI ALICE, ATNEZTEM...", "event": "send_reply_email_content", "user_id": "user-a", "level": "info", "timestamp": "2026-08-04T17:54:15.971025Z"}
{"email_id": "msg-f1e3ddc7", "to": ["alice@company.com"], "event": "email_sent", "user_id": "user-a", "level": "info", "timestamp": "2026-08-04T17:54:15.971199Z"}
{"user_id": "user-a", "email": "alice@company.com", "event": "contact_stored", "level": "info", "timestamp": "2026-08-04T17:54:16.223835Z"}
{"thread_id": "user-a:thread-001:8d9e9791", "executed": 1, "failed": 0, "duration_ms": 253, "event": "execute_node_completed", "user_id": "user-a", "level": "info", "timestamp": "2026-08-04T17:54:16.224090Z"}
```

`contact_stored` confirms that successful execution teaches the system about the
email sender.

### Workflow Completion

```json
{"next_worker": "done", "reasoning": "Since triage_result exists and draft_reply also exists, the workflow is complete...", "user_id": "user-a", "event": "supervisor_decision", "level": "info", "timestamp": "2026-08-04T17:54:20.437849Z"}
```

---

## Memory Lifecycle in Logs

| Step | Log Event | Meaning |
|------|-----------|---------|
| Context check | `context_check_complete` | Loads short-term and long-term memory into runtime context |
| Triage | `fact_stored` | Saves triage reasoning as an organizational fact |
| Approval | `preference_stored`, `feedback_stored` | Saves human feedback as a user preference |
| Execute | `contact_stored` | Saves sender contact information after successful reply |
| Later requests | `memory_sources > 0` | Confirms prior stored memory is being reused |

---

## Sample Error Logs

These examples show the expected error shape, but they are illustrative rather
than copied from the same run above.

```json
{"event": "mcp_connection_failed", "level": "warning", "timestamp": "2026-08-04T10:00:00.500000Z", "server_name": "email", "error": "Connection refused", "retry_count": 1}
{"event": "circuit_breaker_opened", "level": "warning", "timestamp": "2026-08-04T10:00:01.600000Z", "service_name": "chromadb", "failure_count": 3, "retry_after": 15.0}
{"event": "workflow_error", "level": "error", "timestamp": "2026-08-04T10:00:02.700000Z", "email_id": "msg-003", "error": "LLM timeout after 30s", "thread_id": "user-b:thread-002"}
```

---

## Sample Metrics (Prometheus Format)

These are example metrics showing the shape of the `/metrics` endpoint after a
few emails have been processed:

```prometheus
# HELP agent_invocations_total Total number of agent invocations
# TYPE agent_invocations_total counter
agent_invocations_total{agent_name="triage",status="success"} 2.0
agent_invocations_total{agent_name="compose",status="success"} 1.0
agent_invocations_total{agent_name="compose",status="error"} 1.0

# HELP agent_duration_seconds Time spent in agent processing
# TYPE agent_duration_seconds histogram
agent_duration_seconds_bucket{agent_name="triage",le="0.1"} 0.0
agent_duration_seconds_bucket{agent_name="triage",le="0.5"} 1.0
agent_duration_seconds_bucket{agent_name="triage",le="1.0"} 1.0
agent_duration_seconds_bucket{agent_name="triage",le="2.0"} 2.0
agent_duration_seconds_bucket{agent_name="triage",le="+Inf"} 2.0
agent_duration_seconds_count{agent_name="triage"} 2.0
agent_duration_seconds_sum{agent_name="triage"} 1.7

# HELP pending_approvals Number of actions awaiting human approval
# TYPE pending_approvals gauge
pending_approvals 1.0

# HELP memory_operations_total Memory store operations
# TYPE memory_operations_total counter
memory_operations_total{operation="add",store_type="short_term"} 1.0
memory_operations_total{operation="search",store_type="long_term_fact"} 1.0
memory_operations_total{operation="store",store_type="long_term_fact"} 1.0
memory_operations_total{operation="store",store_type="long_term_contact"} 1.0
memory_operations_total{operation="store",store_type="long_term_preference"} 1.0
```

## Metric Descriptions

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `agent_invocations_total` | Counter | `agent_name`, `status` | Total agent invocations by name and outcome |
| `agent_duration_seconds` | Histogram | `agent_name` | Time spent in each agent node |
| `pending_approvals` | Gauge | - | Actions currently awaiting human approval |
| `memory_operations_total` | Counter | `operation`, `store_type` | Memory read/write operations |
| `agent_duration_seconds` | Histogram | `agent_name` | Time spent in each agent node |
| `workflow_latency_seconds` | Histogram | `workflow_type`, `status` | End-to-end workflow latency |
| `emails_processed_total` | Counter | `action`, `priority` | Total emails processed by action and priority |
| `pending_approvals` | Gauge | — | Number of actions awaiting human approval |
| `memory_operations_total` | Counter | `operation`, `store_type` | Memory store operations (add/get/clear) |
| `mcp_connections_active` | Gauge | `server_name` | Active MCP server connections |
| `mcp_connection_errors_total` | Counter | `server_name` | MCP connection errors |

## Viewing Metrics

### Using curl
```bash
curl http://localhost:8000/metrics
```

### Using Prometheus + Grafana (optional)

To visualize metrics, add a Prometheus target:
```yaml
scrape_configs:
  - job_name: 'email-agent'
    static_configs:
      - targets: ['localhost:8000']
    metrics_path: '/metrics'
```

Query examples in Grafana:
```
# Average workflow latency (5m window)
rate(workflow_latency_seconds_sum[5m]) / rate(workflow_latency_seconds_count[5m])

# Pending approvals
pending_approvals

# Error rate
rate(agent_invocations_total{status="error"}[5m]) / rate(agent_invocations_total[5m])
```

## Log Analysis

### Filter by level (JSON logs)
```bash
docker-compose logs email-agent | jq 'select(.level == "error")'
```

### Filter by event type
```bash
docker-compose logs email-agent | jq 'select(.event == "email_sent")'
```

### Count events by type
```bash
docker-compose logs email-agent | jq -r '.event' | sort | uniq -c | sort -rn
```