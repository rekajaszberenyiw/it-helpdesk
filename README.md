# IT Helpdesk & Security Agent

A local assessment prototype for policy-grounded IT support, built with LangGraph, FastAPI, Streamlit, ChromaDB, PostgreSQL, Ollama, and MCP.

The workflow classifies a request, searches the indexed IT policies, drafts a response, and may propose a service ticket or security alert. Both MCP servers are **mocks**: they return simulated results and do not contact external systems. Every proposed side effect pauses for human approval.

## Problem and Goal

Employees ask the IT helpdesk the same questions repeatedly: how to request hardware, what a VPN error code means, when a password must be rotated, or which software needs CISO approval. The answers are in the internal policies, but finding the right clause is slow, and a wrong answer can lead to a wrong action, such as an unapproved software installation.

The prototype answers these questions from the policy corpus and cites the source sections. When a message asks for an action, such as a hardware request or a security incident report, it drafts a service ticket or security alert and waits for human approval instead of acting on its own. The target users are employees who need policy and IT support answers, and the admins who approve proposed actions.

Why agentic RAG fits this problem:

- **Question or action:** the same message can be a policy question (answer with citations) or an action request (triage, then propose a ticket). A single retrieve-and-answer chain cannot make that routing decision.
- **Multi-step retrieval:** the query is rewritten, retrieved, and synthesized in a dedicated RAG subgraph that can be tested and changed on its own.
- **Controlled side effects:** tool calls that change state stop at a human approval interrupt, which is an explicit node in the graph.

## Data Source

The corpus is two synthetic policy documents written for this prototype, not real company policies. They are stored in `rag-docs/`:

| File | Chapters | Sections | Topics |
|------|----------|----------|--------|
| `IT_Hardware_and_Support_Procedures.md` | 4 | 13 | Hardware requests and returns, software support and troubleshooting, printers, network connectivity and NAC |
| `IT_Security_and_Remote_Access_Policy.md` | 4 | 13 | VPN client and error codes, password and MFA rules, admin rights and software requests (CISO approval matrix), incident reporting |

Both files are Markdown with a `#`, `##`, `###` heading hierarchy. The ingestor splits them by heading, keeps the heading breadcrumb as chunk metadata, and then applies the size-based chunking described above, so each retrieved chunk carries its section context.

## Workflow

```mermaid
flowchart TD
    A[Guardrails] --> B[Supervisor router]
    B -->|intent: chitchat| C0[Chitchat reply]
    B -->|intent: question| D[RAG worker tool]
    D --> E[Dedicated RAG subgraph]
    E --> B
    B -->|intent: action| C[Triage]
    C --> B
    B -->|action: draft| F[Action composer]
    F --> B
    B -->|Action proposed| G[Human approval interrupt]
    G -->|Approved| H[Execute mapped MCP tool]
    G -->|Rejected| I[End]
    H --> I
    C0 --> I
    B -->|question answered, no action| I
```

The main graph has nine nodes: guardrails, supervisor, intent, chitchat, triage, RAG worker, action composer, human approval, and execute. The LLM-backed workers make the decisions: the intent worker classifies the request, the triage worker categorizes IT requests, and the action composer proposes an action. The action composer also has a rule-based fallback that proposes an action for categories that require one when the LLM does not. The supervisor is a deterministic router (`route_next_step`), not an LLM: it picks the next node from the state produced by those workers, and every worker returns to it. The separately compiled RAG subgraph has query-rewriter, retriever, and answer-synthesizer nodes. The typed graph state carries the request type, triage results, retrieved evidence, the draft, proposed action, approval decision, execution result, and errors.

The worker tool map is the single source of tool access:

| Worker | Tools |
|--------|-------|
| `it_rag` | `search_it_policies` (calls the dedicated RAG subgraph) |
| `execute` | `create_it_service_ticket`, `send_security_alert_email` |
| `triage`, `action_composer` | No tools |

## Design Decisions

- **LLM: `llama3.2:latest` through Ollama.** It is an open-weight model that runs locally, so there is no API cost and no data leaves the host. The trade-off is speed and quality: on a CPU-only container it is slow, and a model of this size answers less reliably than a larger one. Smaller models are faster but weaker, and larger models need GPU memory. The model is configurable through `OLLAMA_MODEL`.
- **Routing: deterministic router over LLM-backed workers.** The LLM workers decide the intent, the triage category, and the proposed action. `route_next_step` picks the next node from the resulting state. This keeps routing testable without an LLM and avoids an extra LLM call per step. The trade-off is that a new routing rule needs a code change rather than a prompt change.
- **Dedicated RAG subgraph.** Query rewriting, retrieval, and answer synthesis live in their own compiled graph. The main workflow reaches it only through the `search_it_policies` tool, so the retrieval logic can change without touching the main graph.
- **Human approval before side effects.** Ticket creation and security alerts are proposed first. Execution runs only after an approved decision, and a rejected action ends the run.
- **Mock MCP servers.** The email and ticket servers simulate delivery, so the prototype never contacts external systems.

## Runtime

- **LLM:** Local Ollama model configured by `OLLAMA_MODEL` (Compose defaults to `llama3.2:latest`). The application factory has no production DummyLLM or paid-provider path; tests use local scripted doubles.
- **Retrieval:** ChromaDB stores the IT policy corpus. PDF ingestion uses pypdf and extracts text only; scanned PDFs need OCR before ingestion. Markdown and TXT are also supported.
- **Persistence:** PostgreSQL stores LangGraph checkpoints, approval actions, and demo UI users. Conversation history is short-term, in-memory data with a TTL; long-term memory learning is not part of this application.
- **UI roles:** Admin/employee roles only change the Streamlit demo view. They are not backend authorization controls.
- **MCP:** The email-named server simulates security-alert delivery; the ticket server simulates ticket creation.

## User Interface

The Streamlit prototype UI (`src/ui/`) has two views:

- **Chat view:** sends messages to the API and shows the workflow steps while a request runs. After the answer, it lists the tools used in the turn with their call counts, and an expandable "Referenced IT Policies & Sources" section shows each retrieved chunk with its file, section, and relevance score.
- **Admin view:** lists pending human-in-the-loop approvals with their action payloads and agent reasoning, lets an admin approve, edit and approve, or reject them, uploads new policy documents, and shows knowledge base statistics.

## Run with Docker Compose

The Compose stack includes PostgreSQL, Ollama, the one-shot model download, the API, MCP mocks, Streamlit, Prometheus, and Grafana. The first startup downloads the configured local model.

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
docker compose up -d --build
docker compose ps
Invoke-RestMethod http://localhost:8000/health
```

Open the UI at `http://localhost:8501`. Demo UI credentials are `admin/admin123` and `employee/emp123`. Do not expose the default stack to an untrusted network.

Grafana runs at `http://localhost:3000` with the default demo login `admin` / `admin` (set in `docker-compose.yml`). The provisioned **IT Helpdesk Dashboard** shows approvals, intent classifications, app and MCP tool calls and latency, MCP connections, and scrape health. Prometheus runs at `http://localhost:9090`. Dashboard and datasource files live in `monitoring/grafana/`; after changing them, run `docker compose up -d grafana` to recreate the container. MCP tool metrics are served by the MCP server on port 9113. Load-test results are not published to Prometheus; they are written to `load_test_results.json`.

To stop the stack while keeping data volumes:

```powershell
docker compose down
```

The stack is built from three Dockerfiles:

- `Dockerfile` (project root): the API and workflow service (`it-helpdesk` in Compose).
- `src/ui/Dockerfile`: the Streamlit UI (`ui` service).
- `mcp/Dockerfile`: the MCP mock servers (`mcp` service).

Compose builds all of them. To build a single image without Compose, run for example `docker build -t it-helpdesk-api .` from the project root.

## Local Development

Requires Python 3.11+, a reachable PostgreSQL instance, and Ollama with the configured model available.

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Copy-Item .env.example .env
uvicorn src.api.main:app --reload
```

The API listens on port 8000. The MCP mock service is normally started by Compose on ports 9110 and 9112.

## Ingesting Policy Documents

Policies are chunked and stored in the ChromaDB collection `knowledge_base`. Supported formats are PDF, Markdown, and TXT. PDF text is extracted with pypdf, so scanned PDFs need OCR before ingestion. Chunks are 500 characters with a 50-character overlap, and chunks shorter than 100 characters are merged with adjacent chunks.

Three ways to ingest documents:

- **Bulk script:** ingests the `rag-docs/` folder by default, or the directory passed as an argument. For local runs, the store is written to `data/chroma`.

  ```powershell
  python -m scripts.ingest_policies
  python -m scripts.ingest_policies .\my_docs\
  ```

- **API:** `POST /api/v1/ingest/document` ingests one PDF, Markdown, or TXT file. `GET /api/v1/ingest/stats` returns the chunk count of the collection.
- **Admin UI:** the admin view has an "Upload New IT Policy" section, and it shows the knowledge base statistics.

## API

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/health`, `/ready`, `/metrics` | Health and metrics |
| `POST` | `/api/v1/chat/message/sync` | Run the complete workflow and wait for its result |
| `POST` | `/api/v1/chat/stream` | Stream graph-node and response events over SSE |
| `GET` | `/api/v1/chat/history/{thread_id}` | Read short-term conversation history |
| `POST` | `/api/v1/approvals/decide` | Approve/reject a pending action and resume the workflow |
| `GET` | `/api/v1/approvals/pending` | List pending approval actions |
| `POST` | `/api/v1/ingest/document` | Ingest a PDF, Markdown, or TXT policy |
| `GET` | `/api/v1/ingest/stats` | Read the policy collection's chunk count |

## Tests and Evaluation

Install the dev extras (includes `fastmcp` for the MCP server tests), then run the unit suite and lint from the project root in PowerShell:

```powershell
.\venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m pytest tests -q
python -m ruff check src tests mcp/src scripts
```

Run a single file, for example the email MCP tests:

```powershell
python -m pytest tests\unit\test_email_mcp.py -q
```

### Functional tests

The functional test suite is the `tests/unit` directory: 19 test files with 106 test functions (parametrized cases not counted). All unit tests pass.

| Area | Test files | Coverage |
|------|------------|----------|
| Supervisor routing and workers | `test_supervisor_routing.py`, `test_supervisor_workers.py`, `test_turn_state.py` | Next-step routing from state, triage classification, action proposal for hardware requests, no action for policy questions, per-turn event isolation |
| RAG subgraph | `test_it_rag.py`, `test_policy_loader.py` | Retrieval and empty-result handling, search errors, LLM timeout and failure fallback, citations, confidence calculation, PDF and Markdown parsing and chunk metadata |
| Approval and execution | `test_approval.py`, `test_approval_decide_route.py`, `test_execute_node.py` | Pending, approve, reject, and modify flow, user-scoped approvals, persistence, execution of mapped tools only, failure propagation |
| MCP tools | `test_email_mcp.py`, `test_mcp_metrics.py`, `test_tool_visibility.py` | Security-alert tool contract, MCP call metrics, tool visibility per worker |
| API and ingestion | `test_auth_route.py`, `test_ingest_route.py`, `test_checkpoint_ids.py` | Auth response without password hash, ingest stats and document ingestion, user-scoped thread and checkpoint IDs |
| Infrastructure | `test_circuit_breaker.py`, `test_thread_safety.py`, `test_memory.py`, `test_llm_factory.py`, `test_utils.py` | Circuit breaker states, concurrent state and cache access, short-term memory, LLM provider selection, JSON extraction from LLM output |

The tests use scripted LLM and retriever doubles and an in-memory MCP client.

### Load test

Requires the API running on `http://localhost:8000`. Most requests are chitchat; every 10th request is an IT RAG/action query:

```powershell
$env:PYTHONIOENCODING = "utf-8"
python -m tests.load.load_test --num-requests 50 --rag-every 10
```

Use `--rag-every 0` for chitchat only, and `--concurrency N` to change the number of virtual users. The script prints measured latency and success/failure counts and writes them to `load_test_results.json` in the current directory.

### Load test summary

Observed behavior under load:

- **The LLM call is the bottleneck.** IT requests call the LLM several times (intent, triage or query rewriting, answer synthesis, action composition), and each call is slow on the local Ollama setup. On a CPU-only container, cold model loads take minutes.
- **Timeouts.** Because the LLM calls are slow, requests exceed the server-side timeout of the synchronous endpoint and return HTTP 504.
- **Other components.** Deterministic routing, ChromaDB retrieval, and MCP tool calls were not identified as the limiting factor.

### Optimization proposals

1. **Reduce LLM round-trips per request (highest priority).** Merge intent classification and triage into one structured-output call, and detect chitchat with a deterministic check before any LLM call. Fewer sequential LLM calls shorten every request and reduce the chance of a timeout.
2. **Keep the model resident and bound generation.** Set a longer `OLLAMA_KEEP_ALIVE` and warm the model with one request at startup, so user requests do not pay the cold-load cost. Set `num_predict` and `num_ctx` for the synthesis and composition calls to cap generation time.

Further options, not yet evaluated: cache answers for normalized repeated questions, use GPU offload where available, and use a smaller model for intent and triage. Do not raise `OLLAMA_NUM_PARALLEL` on a small CPU host, because extra parallel slots share the same CPU and RAM.

Known non-blocking warning: the LangGraph checkpoint serializer logs an `AgentEvent` msgpack warning. It does not affect routing, approval, or responses.

## Known Limitations

- **Mock external systems:** the ticket and security-alert MCP servers simulate execution, so approved actions do not reach a real ticketing system or mail server.
- **In-process short-term memory:** the conversation history used for follow-up context is kept in `InMemoryShortTermStore` with a TTL (3600 seconds by default). It is lost on API restart and is not shared between API replicas. The LangGraph checkpointer uses PostgreSQL, but the chat history itself does not.
- **Text-based PDFs only:** PDF ingestion uses `pypdf`, which extracts embedded text. A scanned PDF produces no chunks and needs OCR first, which the prototype does not include.
- **Optional API key:** the API key middleware is active only when the `api_key` setting is configured. The login endpoint checks credentials against the PostgreSQL user table.
- **LLM latency on CPU:** response time is dominated by local LLM inference (see the load test summary above), so a CPU-only host will not meet interactive latency targets without a smaller model or GPU.

## Project Map

- `src/agents/supervisor/workflow.py` — main LangGraph graph, routing, and approval interrupt
- `src/agents/subgraphs/it_rag.py` — dedicated policy retrieval subgraph
- `src/tools/tool_loader.py` — worker-to-tool map and RAG tool adapter
- `src/tools/mcp_loader.py` — MCP client lifecycle
- `src/ingestion/policy_loader.py` — PDF/Markdown/TXT parser and chunker
- `src/api/` — FastAPI routes and request/response models
- `src/ui/` — Streamlit chat, approval, and ingestion UI
- `src/store/persistent.py` — PostgreSQL approval and demo-user stores
- `mcp/src/` — mock email and ticket MCP servers and their Prometheus metrics
- `monitoring/` — Prometheus scrape config and Grafana provisioning and dashboard
- `rag-docs/` — source IT hardware and security policy documents
- `tests/` — unit tests (`tests/unit`) and the load test (`tests/load`)

See [docs/architecture.md](docs/architecture.md) for the component flow.