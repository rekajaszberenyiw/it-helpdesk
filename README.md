# Email Agent — Intelligent Email Assistant

An enterprise-grade agentic email assistant built with **LangGraph**, **FastAPI**, and **MCP** (Model Context Protocol). The system autonomously triages, summarizes, drafts replies, and schedules follow-ups — all with human-in-the-loop oversight, persistent state, and full observability.

## Architecture

```mermaid
graph TB
    subgraph API["API Layer (FastAPI)"]
        REST["REST Endpoints"]
        SSE["SSE Streaming"]
        APPROVALS["Approvals API"]
    end

    subgraph Supervisor["Supervisor Pattern (LangGraph)"]
        SUP["Supervisor (LLM Router)"]
        TRIAGE["Triage Worker"]
        SUMMARIZE["Summarize Worker"]
        COMPOSE["Compose Worker"]
        SCHEDULE["Schedule Worker"]
        HITL["Human Approval\n(interrupt)"]
        EXEC["Execute Node"]
    end

    subgraph Tools["Tool Layer"]
        subgraph MCP["MCP Servers (External)"]
            EMAIL_MCP["Email MCP\n(fetch_inbox, get_email,\nget_thread, send_reply,\napply_labels)"]
            CAL_MCP["Calendar MCP\n(get_calendar_events)"]
        end
        subgraph INTERNAL["Internal Tools"]
            MEM["Memory Tools\n(search_contacts,\nget_user_preferences,\nsearch_facts)"]
            TASK["Task Tools\n(schedule_followup,\nget_pending_tasks)"]
        end
    end

    subgraph Memory["Memory Layer"]
        SHORT["Short-Term\n(In-Memory TTL)"]
        LONG["Long-Term\n(ChromaDB)"]
    end

    subgraph Persistence["Persistence"]
        PG["PostgreSQL\n(Checkpoints, Approvals,\nTasks, Memory)"]
    end

    subgraph Observability["Observability"]
        LOG["Structured Logging\n(structlog)"]
        TRACE["OpenTelemetry\n+ LangSmith"]
        METRICS["Prometheus\nMetrics"]
    end

    REST --> SUP
    SSE --> SUP
    APPROVALS --> HITL
    
    SUP --> TRIAGE
    SUP --> SUMMARIZE
    SUP --> COMPOSE
    SUP --> SCHEDULE
    SUP --> HITL
    
    TRIAGE --> MCP
    TRIAGE --> MEM
    COMPOSE --> MCP
    COMPOSE --> MEM
    SUMMARIZE --> MCP
    SCHEDULE --> CAL_MCP
    SCHEDULE --> TASK
    
    HITL --> EXEC
    EXEC --> EMAIL_MCP
    EXEC --> CAL_MCP
    
    MEM --> LONG
    TASK --> PG
    HITL --> PG
    SUP --> PG
```

## Workflow

The system uses a **Supervisor Pattern** where an LLM-based supervisor dynamically routes to specialized workers:

```mermaid
stateDiagram-v2
    [*] --> ContextCheck
    ContextCheck --> Supervisor
    
    state Supervisor <<choice>>
    
    Supervisor --> Triage
    Supervisor --> Summarize
    Supervisor --> Compose
    Supervisor --> Schedule
    Supervisor --> HumanApproval
    Supervisor --> [*]
    
    Triage --> Supervisor
    Summarize --> Supervisor
    Compose --> Supervisor
    Schedule --> Supervisor
    
    HumanApproval --> Execute: Approved/Modified
    HumanApproval --> Supervisor: Rejected
    Execute --> Supervisor
```

### Pipeline Flow

```
1. Context Check    → Load long-term memory (ChromaDB) into context
2. Supervisor       → LLM decides which worker runs next
3. Triage           → Classify email priority + labels
4. Summarize        → Summarize thread (if multiple messages)
5. Compose          → Draft reply + create SEND_REPLY PendingAction
6. Human Approval   → Pause via LangGraph interrupt(), wait for human
7. Execute          → Send email, schedule follow-ups
8. Supervisor       → Decide if more work needed, otherwise DONE
```

### Key Concepts

- **Supervisor Pattern**: LLM routes to workers based on state, not hardcoded rules
- **MCP Tools**: External services (Email, Calendar) exposed via Model Context Protocol
- **Internal Tools**: Memory and Task tools are Python functions (direct DB access)
- **Human-in-the-Loop**: LangGraph `interrupt()` + ApprovalService for persistence
- **Checkpoint Separation**: Logical Thread ID (RAG/memory) vs Checkpoint Run ID (workflow state)
- **Thread Safety**: `asyncio.Lock` on all shared mutable state

### LangGraph Features Used

| Feature | Status | Description |
|---------|--------|-------------|
| **StateGraph** | ✅ | Typed state machine with conditional routing |
| **Checkpointer** | ✅ | PostgreSQL (`AsyncPostgresSaver`) for persistent state |
| **interrupt()** | ✅ | Native human-in-the-loop with structured payloads |
| **Resume** | ✅ | `/approvals/decide` resumes interrupted workflows via `Command(resume=...)` |
| **Thread-based** | ✅ | Unique checkpoint run ID per email (prevents state restoration bugs) |
| **Recursion Limit** | ✅ | Explicit `recursion_limit=50` to prevent infinite loops |
| **Streaming** | ✅ | `astream(stream_mode="updates")` for SSE responses |
| **Conditional Edges** | ✅ | Dynamic routing based on supervisor LLM decisions |

## Quick Start

### Option 1: Docker (Recommended)

```bash
# 1. Configure environment (optional)
copy .env.example .env
# Edit .env with your OpenAI API key and other settings

# 2. Start all services (PostgreSQL, Ollama, MCP servers, Email Agent)
docker-compose up --build -d

# 3. Check logs
docker-compose logs -f email-agent

# 4. Test the API
curl http://localhost:8000/health

# 5. Process an email
curl -X POST http://localhost:8000/api/v1/emails/process \
  -H "Content-Type: application/json" \
  -d '{
    "email": {
      "id": "test-001",
      "thread_id": "thread-001",
      "from_address": {"name": "Alice", "email": "alice@example.com"},
      "to_addresses": [{"email": "me@example.com"}],
      "subject": "Meeting notes",
      "body": "Please review the attached notes.",
      "timestamp": "2026-08-04T10:00:00Z"
    }
  }'

# 6. Access services
# - API:        http://localhost:8000
# - Grafana:   http://localhost:3000 (admin/admin) — "Email Agent Dashboard" auto-imported
# - Prometheus: http://localhost:9090
# - Ollama:    http://localhost:11434
# - MCP Health: http://localhost:9113/health

# 7. Stop everything
docker-compose down
```

### Option 2: Local Development

```bash
# 1. Create and activate virtual environment
python -m venv venv
venv\Scripts\activate  # Windows
# source venv/bin/activate  # Linux/Mac

# 2. Install dependencies
pip install -e ".[dev]"

# 3. Configure environment
copy .env.example .env
# Edit .env with your OpenAI API key

# 4. Run the demo (mock mode - no API key needed)
python -m demo.demo_flow

# 5. Run the server
uvicorn src.api.main:app --reload

# 6. Run tests
pytest tests/ -v
```

### Option 3: Make Commands

```bash
make dev        # Run server with auto-reload
make test       # Run all tests
make docker-up  # Start with PostgreSQL
make docker-down # Stop all services
```

## LLM Configuration

The agent supports multiple LLM providers:

| Provider | Config | Description |
|----------|--------|-------------|
| **Ollama** (default) | `LLM_PROVIDER=ollama` | Local LLM via Ollama (included in Docker Compose) |
| **OpenAI** | `LLM_PROVIDER=openai` | GPT-4o-mini or other OpenAI models |

**Docker Compose** includes Ollama with `llama3.2` pre-loaded. No API key needed for local development.

To use OpenAI instead, set in `.env`:
```bash
LLM_PROVIDER=openai
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-4o-mini
```

## Project Structure

```
src/
├── api/                          # API Layer
│   ├── main.py                   # FastAPI entry point (lifespan, middleware, exception handler)
│   ├── middleware.py             # Request context (correlation IDs, lifecycle logging, rate limiting)
│   ├── routes/                   # REST endpoints
│   │   ├── emails.py             # Email processing, streaming, threads
│   │   ├── approvals.py          # Human-in-the-loop decisions + LangGraph resume
│   │   └── health.py             # /health, /ready, /metrics
│   └── models/                   # Pydantic request/response models
│       ├── email.py              # Email, TriageResult, DraftReply schemas
│       ├── approval.py           # PendingAction, ApprovalDecision, ApprovalResponse
│       ├── agent.py              # AgentStatus, WorkflowStatus, AgentEvent
│       └── streaming.py          # SSE event types (NodeStart, NodeEnd, Error, etc.)
├── core/                         # Core Layer (shared infrastructure)
│   ├── config.py                 # Pydantic settings (PostgreSQL, multi-LLM, MCP, LangSmith)
│   ├── dependencies.py           # ServiceContainer DI + workflow runner/streamer
│   ├── circuit_breaker.py        # Circuit breaker pattern for external services (thread-safe)
│   ├── prompt_templates.py       # YAML prompt loader with variable validation
│   ├── tracing_langsmith.py      # LangSmith tracing integration
│   ├── user_context.py           # User ID resolution and thread ID building
│   ├── llms/                     # LLM factories (dedicated models per task)
│   │   └── factory.py            # create_agent_llm(), create_refine_llm(), create_summarize_llm()
│   └── observability/            # Observability stack
│       ├── logging.py            # structlog configuration
│       ├── tracing.py            # OpenTelemetry setup
│       └── metrics.py            # Prometheus counters/histograms/gauges
├── agents/                       # Agent Orchestration Layer (Supervisor Pattern)
│   ├── state.py                  # EmailAgentState (extends MessagesState)
│   ├── utils.py                  # invoke_with_retry() — timeout + exponential backoff
│   ├── nodes/                    # Individual agent nodes
│   │   ├── context_check.py      # Token-aware context monitoring
│   │   ├── execute.py            # Execute approved actions (send email, schedule follow-ups)
│   │   └── human_approval.py     # Native LangGraph interrupt() for HiTL
│   ├── prompts/                  # YAML prompt templates
│   │   ├── templates/            # Individual YAML files (triage, compose, summarize, schedule)
│   │   └── loader.py             # Re-exports from core.prompt_templates
│   └── supervisor/               # Supervisor-based workflow
│       ├── supervisor.py         # LLM-based supervisor that routes to workers
│       ├── workflow.py           # LangGraph StateGraph with conditional routing
│       ├── workers.py            # Worker re-exports
│       ├── triage_worker.py      # TriageWorker (LLM-based, tool-using)
│       ├── compose_worker.py     # ComposeWorker (LLM-based, tool-using)
│       ├── summarize_worker.py   # SummarizeWorker (LLM-based, tool-using)
│       ├── schedule_worker.py    # ScheduleWorker (LLM-based, tool-using, rule fallback)
│       └── prompts.py            # Supervisor and worker prompts
├── tools/                        # Tool Layer
│   ├── mcp_loader.py             # Dynamic MCP tool loading (MultiServerMCPClient)
│   ├── tool_loader.py            # Internal tool creation + worker-to-domain mapping
│   ├── email_client.py           # Mail API adapter (mock with seed data, thread-safe)
│   ├── calendar_client.py        # Calendar/task integration (mock, thread-safe)
│   ├── memory_client.py          # Unified memory client for tool operations
│   └── fixtures/                 # Seed email data
├── memory/                       # Memory Layer
│   ├── short_term.py             # In-memory TTL-based conversation context (thread-safe)
│   ├── long_term.py              # ChromaDB persistent vector store (circuit breaker protected)
│   └── models.py                 # ConversationEntry, UserPreference, ContactInfo, OrganizationalFact
├── store/                        # Persistent Storage Layer
│   └── persistent.py             # ApprovalStore, MemoryStore, TaskStore (PostgreSQL-backed with cache)
├── checkpoint/                   # State Persistence
│   └── postgres.py               # AsyncPostgresSaver with connection pool
├── context/                      # Context Management
│   └── manager.py                # Token counting (tiktoken), auto-summarize threshold
├── services/                     # Business Logic
│   ├── email_service.py          # Email operations coordination
│   └── approval_service.py       # Human-in-the-loop workflow + feedback learning (thread-safe)
└── workers/                      # Background Processing
    └── base.py                   # TaskQueue with semaphore-limited async processing

mcp/                              # MCP Server (separate Docker service)
├── src/
│   ├── main.py                   # MCP server entry point
│   ├── email_server.py           # Email MCP tools (fetch_inbox, get_email, get_thread, send_reply, apply_labels)
│   └── calendar_server.py        # Calendar MCP tools (get_calendar_events)
├── Dockerfile
└── requirements.txt

demo/                             # Demo scripts
├── demo_flow.py                  # End-to-end demo (mock LLM support, container-aware)
└── __init__.py

tests/                            # Test suite
├── unit/                         # Unit tests
│   ├── test_approval.py          # Approval service tests
│   ├── test_circuit_breaker.py   # Circuit breaker tests
│   ├── test_email_client.py      # Email client tests
│   ├── test_memory.py            # Memory store tests
│   ├── test_nodes.py             # Agent node tests
│   └── test_utils.py             # Utility function tests
└── integration/                  # Integration tests
    ├── test_api_routes.py        # API endpoint tests
    ├── test_multi_user.py        # Multi-user isolation tests
    └── test_orchestrator.py      # Workflow orchestration tests
```

## Design Principles

### Agent Architecture
- **Supervisor Pattern**: LLM-based supervisor dynamically routes to specialized workers (triage, compose, summarize, schedule)
- **Tool Filtering**: Each worker only sees tools relevant to its domain (prevents hallucination)
- **Schema-validated I/O**: All inter-agent communication uses Pydantic models
- **Lazy Compilation**: Graph compiled at startup with checkpointer attached (not at import time)
- **Structured Interrupts**: Human-in-the-loop uses typed payloads with `Command(resume=...)` for continuation

### Checkpoint ID Architecture

A critical architectural decision prevents state restoration bugs:

| Concept | Purpose | Example |
|---------|---------|---------|
| **Logical Thread ID** | Groups emails for RAG/memory lookup | `thread:{thread_id}:user:{user_id}` |
| **Checkpoint Run ID** | Unique per workflow execution | `run:{uuid4()}` |

**Why this matters**: When processing email B on the same thread as email A, using the same checkpoint ID would restore email A's workflow state (already-triage, already-composed). By using unique checkpoint run IDs, each email starts fresh while still sharing the same logical thread for memory/RAG lookups.

**Implementation**:
```python
# In API routes:
logical_thread_id = resolve_workflow_thread_id(email, user_id=user_id, thread_id=email.thread_id)
run_id = build_checkpoint_run_id(logical_thread_id)  # Generates unique ID
config = build_workflow_config(container, settings, run_id, user_id=user_id)
```

### Thread Safety

All shared mutable state is protected with `asyncio.Lock`:

| Component | Lock Purpose |
|-----------|-------------|
| **CircuitBreaker** | Protects failure count and state transitions |
| **EmailClient** | Protects in-memory email store |
| **CalendarClient** | Protects calendar events list |
| **InMemoryShortTermStore** | Protects conversation entries |
| **ApprovalService** | Protects pending actions dict |
| **ApprovalStore** | Protects cached pending actions |

This ensures correctness when multiple workflows run concurrently (e.g., processing multiple emails simultaneously).

### LangGraph Patterns
- **Persistent checkpointing**: PostgreSQL (`AsyncPostgresSaver`) for state across restarts
- **Unique checkpoint runs**: Each email processing gets a unique checkpoint run ID (prevents state restoration bugs)
- **Native interrupt/resume**: `interrupt()` pauses workflow; `/approvals/decide` resumes via `Command(resume=...)`
- **Recursion protection**: Explicit `recursion_limit=50` prevents infinite loops
- **SSE streaming**: `astream(stream_mode="updates")` for real-time node progress
- **Conditional routing**: Supervisor LLM decides next worker based on current state

### Memory Strategy
- **Short-term**: In-memory store with TTL expiry for conversation context. Sessions are isolated per user and email thread.
- **Long-term**: ChromaDB `PersistentClient` for semantic search over contacts, preferences, and organizational facts. Persists across sessions, scoped by `user_id`.
- **Circuit Breaker**: ChromaDB calls are protected by a circuit breaker (failure_threshold=3, recovery_timeout=15s) to prevent cascading failures
- **Feedback learning**: Human decisions (approve/reject/modify) are stored to long-term memory for future improvement

### Runtime Persistence
- **PostgreSQL** stores LangGraph checkpoints plus approval, task, and short-term memory persistence.
- **ChromaDB** stores long-term semantic memory under the directory configured by `CHROMA_PERSIST_DIR`.
- **Request-scoped user context** comes from the `X-User-ID` header by default and flows through the workflow, approvals, long-term memory, and user-scoped workflow checkpoint IDs.

### Human-in-the-Loop
- All outgoing actions (send reply, schedule follow-up) pass through a LangGraph `interrupt()`
- Users can approve, reject, or modify actions via REST API (`/approvals/decide`)
- Agent reasoning is preserved for human review
- Workflow resumes from the interrupt point after human decision using `Command(resume=...)`
- **Approve-Edit Flow**: When a user modifies a draft, the `SEND_REPLY` action payload is updated with the edited body before execution

### Observability
| Layer | Technology | Purpose |
|-------|-----------|---------|
| Logging | structlog | Structured JSON logs with context propagation |
| Tracing | OpenTelemetry | Initialized (console exporter in dev, OTLP in prod) |
| Tracing | LangSmith | LLM call tracing (automatic via LangChain, opt-in) |
| Metrics | Prometheus client | Counters, histograms, gauges exposed via `/metrics` |
| Correlation | Request IDs | Unique correlation ID per HTTP request |

### SOLID Principles Applied
- **S** — Each node/service has one responsibility
- **O** — Memory stores use abstract interfaces; new backends can be added without modifying existing code
- **L** — All memory implementations are substitutable via their abstract base
- **I** — Slim, focused interfaces (ShortTermMemoryStore vs LongTermMemoryStore)
- **D** — FastAPI dependency injection; agents receive dependencies via config dict

### Security
- **Prompt Injection Protection**: User-provided text (email body, subject) is sanitized before being included in LLM prompts — common injection patterns ("ignore all instructions", jailbreak attempts) are detected and neutralized

## Observability

### Logging
- **structlog** with JSON output (production) or console renderer (development)
- Structured logs with context: `email_id`, `thread_id`, `user_id`, `priority`, `duration`
- Dynamic log level change via `POST /log-level`
- Request correlation via `X-Request-ID` header (middleware)

### Metrics
- **Prometheus client** library with `/metrics` endpoint
- Metrics tracked: agent invocations, agent duration, emails processed, pending approvals, memory operations, MCP connections
- **Prometheus + Grafana included** in Docker Compose — access Grafana at `http://localhost:3000` (default: admin/admin)
- **Auto-provisioned dashboard**: "Email Agent Dashboard" is automatically imported on startup — no manual setup needed

### Tracing
- **OpenTelemetry** initialized (console exporter in development, OTLP in production if `OTEL_EXPORTER_OTLP_ENDPOINT` is set)
- **LangSmith** tracing for LLM calls (automatic via LangChain when `LANGCHAIN_API_KEY` is set)
- No Jaeger/Zipkin included — configure OTLP endpoint to export to your own tracing backend

### Error Handling
- Structured error logs with context (email_id, thread_id, user_id)
- Circuit breaker for external services (ChromaDB, PostgreSQL) with automatic recovery
- FastAPI global exception handler returns JSON errors
- No external error tracking service (Sentry/Rollbar) — errors are logged locally

### Sample Logs & Metrics
See [`docs/SAMPLE_LOGS.md`](docs/SAMPLE_LOGS.md) for real sample output from the observability stack, including:
- Structured log examples (console and JSON format)
- Real Prometheus metrics from `/metrics` endpoint
- Instructions for capturing logs from Docker or the demo script

## API Endpoints

### Health & Observability
| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Liveness probe |
| GET | `/ready` | Readiness probe (checks dependencies) |
| GET | `/metrics` | Prometheus metrics |

### Emails
| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/v1/emails/inbox?limit=50` | Fetch inbox |
| GET | `/api/v1/emails/{email_id}` | Get a specific email |
| POST | `/api/v1/emails/process` | Process email through full workflow |
| POST | `/api/v1/emails/process/stream` | Process email with SSE streaming |
| POST | `/api/v1/emails/{id}/triage` | Triage a specific email |
| GET | `/api/v1/emails/thread/{id}/summary` | Summarize a thread |
| POST | `/api/v1/emails/{id}/draft-reply` | Draft a reply |

### Approvals (Human-in-the-Loop)
| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/v1/approvals/pending` | List pending approvals |
| GET | `/api/v1/approvals/{action_id}` | Get action details |
| POST | `/api/v1/approvals/decide` | Approve/reject/modify + optionally resume workflow |

### MCP (Model Context Protocol)
| Method | Path | Description |
|--------|------|-------------|
| GET | `/mcp/sse` | MCP tools via Server-Sent Events |

### Approval Decision Example

```json
POST /api/v1/approvals/decide
{
    "action_id": "abc-123",
    "status": "approved",
    "feedback": "Looks good, send it.",
    "modifications": {},
    "resume_workflow": true
}
```

Setting `resume_workflow: true` will automatically resume the interrupted LangGraph workflow
from the `human_approval` node using the stored `thread_id`.

## Technology Stack

| Category | Technology | Version |
|----------|-----------|---------|
| **Language** | Python | 3.11+ |
| **Orchestration** | LangGraph | 1.2.10 |
| **Local LLM** | Ollama | latest (llama3.2) |
| **LLM Integration** | LangChain | latest |
| **API Framework** | FastAPI | 0.141.1 |
| **Tool Protocol** | MCP | 2.0.0 |
| **Vector DB** | ChromaDB | 1.5.9 |
| **State DB** | PostgreSQL | 16 |
| **Validation** | Pydantic | v2 |
| **Logging** | structlog | latest |
| **Tracing** | OpenTelemetry | latest |
| **LLM Tracing** | LangSmith | latest |
| **Metrics** | Prometheus | latest |
| **Dashboard** | Grafana | latest |
| **Token Counting** | tiktoken | latest |
| **Testing** | pytest + pytest-asyncio | latest |
| **Linting** | ruff | latest |

## Demo Script

The demo script (`demo/demo_flow.py`) demonstrates the full workflow end-to-end using the HTTP API (same as manual curl testing):

```bash
# Run inside Docker container (uses real LLM)
docker exec -it email-agent-email-agent-1 python -m demo.demo_flow

# Run locally (requires Docker services running + real LLM)
python -m demo.demo_flow
```

**What the demo does:**
1. Initializes services (Email Client, Approval Service, Memory Client)
2. Fetches inbox emails from mock seed data
3. Sends an email to the API (`POST /api/v1/emails/process`)
4. Supervisor workflow routes through: triage → summarize → compose → schedule
5. Checks for pending approvals (`GET /api/v1/approvals/pending`) — demonstrates HiTL
6. Approves actions via API (`POST /api/v1/approvals/decide`) — simulates human decision
7. Shows checkpoint ID separation (logical thread vs checkpoint run)

**LLM Mode**: When running inside Docker, the demo uses the real configured LLM (Ollama, OpenAI, etc.). When running locally without Docker, it falls back to a mock LLM.

## Infrastructure

### Docker
- **Multi-stage build**: Builder stage (dependencies) + runtime stage (minimal image)
- **Non-root user**: Security-hardened container
- **Health check**: `/health` endpoint for container orchestration

### Docker Compose
- **PostgreSQL 16**: Persistent state with automatic initialization (`docker/init.sql`)
- **Email Agent**: Application service with health checks and dependency ordering

### PostgreSQL Schema
- `approval_actions` — Persistent approval decisions
- `conversation_memory` — Long-term conversation history
- `task_queue` — Scheduled follow-ups and tasks
- `human_feedback` — Feedback for agent learning

## Testing

```bash
# Run all tests
pytest tests/ -v

# Run with coverage
pytest tests/ --cov=src --cov-report=term-missing

# Run specific test categories
pytest tests/unit/ -v      # Unit tests only
pytest tests/integration/ -v  # Integration tests only
```

Current test coverage: **103 tests** (unit + integration)

### Test Categories
| Category | File | Description |
|----------|------|-------------|
| **Approval** | `test_approval.py` | Approval service, persistence, user scoping |
| **Checkpoint IDs** | `test_checkpoint_ids.py` | Logical thread ID vs checkpoint run ID separation |
| **Circuit Breaker** | `test_circuit_breaker.py` | Circuit breaker states, recovery, thread safety |
| **Email Client** | `test_email_client.py` | Email CRUD operations, labels, priority |
| **Memory** | `test_memory.py` | Short-term memory, persistent stores, user scoping |
| **Nodes** | `test_nodes.py` | Supervisor workers, execute, context check, human approval |
| **Supervisor Workers** | `test_supervisor_workers.py` | Tool filtering, error handling, SEND_REPLY action creation |
| **Thread Safety** | `test_thread_safety.py` | Concurrent access to shared mutable state |
| **Utils** | `test_utils.py` | JSON parsing from LLM responses |
| **API Routes** | `test_api_routes.py` | FastAPI endpoints, health checks, user isolation |
| **Multi-User** | `test_multi_user.py` | User isolation for approvals and thread IDs |
| **Orchestrator** | `test_orchestrator.py` | Full workflow with mock LLM, priority-based routing |

## Load Testing

Simulates concurrent users against FastAPI endpoints. Results are published to Prometheus and visible in Grafana.

```bash
# Default: 10 concurrent users, 30s duration
python -m tests.load.load_test

# Custom: 20 users, 60s duration
python -m tests.load.load_test --concurrency 20 --duration 60

# Options:
#   --base-url      Server URL (default: http://localhost:8000)
#   --concurrency   Virtual users (default: 10)
#   --duration      Test duration in seconds (default: 30)
#   --email-ratio   Email vs approval request ratio (default: 0.7)
```

**Metrics**: RPS, P50/P95/P99 Latency, Error Rate

```bash
# Check for issues
ruff check src/

# Auto-fix issues
ruff check src/ --fix

# Format code
ruff format src/
```

## Environment Variables

See `.env.example` for the complete list of configuration options:

| Variable | Description | Default |
|----------|-------------|---------|
| `OPENAI_API_KEY` | OpenAI API key | — |
| `OPENAI_MODEL` | Primary LLM model | `gpt-4o-mini` |
| `OPENAI_MODEL_REFINE` | Cheaper model for refinement | `gpt-4o-mini` |
| `OPENAI_MODEL_SUMMARIZE` | Cheaper model for summarization | `gpt-4o-mini` |
| `POSTGRES_URI` | PostgreSQL connection string | — |
| `CHROMA_PERSIST_DIR` | ChromaDB persistence directory | `./data/chroma` |
| `LANGCHAIN_API_KEY` | LangSmith API key (opt-in) | — |
| `CONTEXT_WINDOW_TOKENS` | Token limit for context window | 8192 |
| `CORS_ORIGINS` | Allowed CORS origins | `["*"]` |
