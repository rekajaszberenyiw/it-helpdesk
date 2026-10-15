# IT Helpdesk & Security Agent

A local assessment prototype for policy-grounded IT support, built with LangGraph, FastAPI, Streamlit, ChromaDB, PostgreSQL, Ollama, and MCP.

The workflow classifies a request, searches the indexed IT policies, drafts a response, and may propose a service ticket or security alert. Both MCP servers are **mocks**: they return simulated results and do not contact external systems. Every proposed side effect pauses for human approval.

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

The main graph has nine nodes: guardrails, supervisor, intent, chitchat, triage, RAG worker, action composer, human approval, and execute. The supervisor is a deterministic router (`route_next_step`), not an LLM: it picks the next node from the state, and every worker returns to it. The separately compiled RAG subgraph has query-rewriter, retriever, and answer-synthesizer nodes. The typed graph state carries the request type, triage results, retrieved evidence, the draft, proposed action, approval decision, execution result, and errors.

The worker tool map is the single source of tool access:

| Worker | Tools |
|--------|-------|
| `it_rag` | `search_it_policies` (calls the dedicated RAG subgraph) |
| `execute` | `create_it_service_ticket`, `send_security_alert_email` |
| `triage`, `action_composer` | No tools |

## Runtime

- **LLM:** Local Ollama model configured by `OLLAMA_MODEL` (Compose defaults to `llama3.2:latest`). The application factory has no production DummyLLM or paid-provider path; tests use local scripted doubles.
- **Retrieval:** ChromaDB stores the IT policy corpus. PDF ingestion uses pypdf and extracts text only; scanned PDFs need OCR before ingestion. Markdown and TXT are also supported.
- **Persistence:** PostgreSQL stores LangGraph checkpoints, approval actions, and demo UI users. Conversation history is short-term, in-memory data with a TTL; long-term memory learning is not part of this application.
- **UI roles:** Admin/employee roles only change the Streamlit demo view. They are not backend authorization controls.
- **MCP:** The email-named server simulates security-alert delivery; the ticket server simulates ticket creation.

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

The unit tests use scripted LLM and retriever doubles and an in-memory MCP client. They verify routing, approval gating, RAG retrieval, tool visibility, and MCP metrics. They do not measure real-model quality or latency.

Load test (requires the API running on `http://localhost:8000`). Most requests are chitchat; every 10th request is an IT RAG/action query:

```powershell
$env:PYTHONIOENCODING = "utf-8"
python -m tests.load.load_test --num-requests 50 --rag-every 10
```

Use `--rag-every 0` for chitchat only, and `--concurrency N` to change the number of virtual users. The script prints measured latency and success/failure counts and writes them to `load_test_results.json` in the current directory.

**Status:** the load test has not been run for this submission. No measured latency or throughput numbers are reported in this README. Run the command above against your own environment to produce them.

### Performance: observations and optimization options

Observed behavior: the LLM call is the bottleneck. On a CPU-only Ollama container, cold model loads take minutes, and generation speed limits how quickly each request completes. The rest of the workflow (deterministic routing, ChromaDB retrieval, MCP tool calls) is not where the time goes. The options below are general recommendations. None of them has been measured in this repository.

- **Keep the model loaded.** Set a longer `OLLAMA_KEEP_ALIVE` so the model is not evicted between requests, and warm it with a single request at startup. This removes the cold-load cost from user requests.
- **Reduce LLM calls per IT request.** Intent classification and triage can be combined into one structured call. The query rewriter can be skipped when the question is already specific. Chitchat can be detected with a deterministic check before any LLM call.
- **Use a smaller model for classification.** Routing and triage need less capacity than answer synthesis, so a smaller or more heavily quantized model can serve those steps.
- **Cap output and context size.** Set a maximum output length (`num_predict`) and a smaller context window (`num_ctx`) for the synthesis and composition calls. Prompt evaluation and generation cost scale with both.
- **Cache repeated work.** Cache retrieval results and final answers for normalized repeated questions. IT helpdesk questions tend to repeat, so this is likely to help, but the hit rate is unknown until measured.
- **Use GPU offload where available.** Ollama runs far faster with GPU offload than on CPU. This is the largest single change for LLM latency.
- **Do not raise `OLLAMA_NUM_PARALLEL` on a small CPU host.** Extra parallel slots share the same CPU and RAM, so they can slow every request. Measure before changing it.
- **Keep the request budget and fail fast.** The synchronous endpoint already enforces a server-side timeout (HTTP 504). Under load, rejecting requests early is better than letting them queue behind a slow model.

Known non-blocking warning: the LangGraph checkpoint serializer logs an `AgentEvent` msgpack warning. It does not affect routing, approval, or responses.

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