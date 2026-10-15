# IT Helpdesk Architecture

## Main Workflow

```mermaid
graph TD
    API[FastAPI chat route] --> G[Guardrails]
    G --> S[Supervisor router]
    S -->|intent first| IN[Intent worker]
    IN -->|chitchat| CC[Chitchat reply]
    CC --> END[End]
    IN -->|question| RW[RAG worker]
    IN -->|action| T[Triage worker]
    RW -->|search_it_policies| RAG[Dedicated RAG subgraph]
    RAG --> S
    T --> S
    S -->|action, no draft| AC[Action composer]
    AC --> S
    S -->|action, proposed action| H[Human approval interrupt]
    S -->|question, answered| END
    H -->|approved| X[Execute]
    H -->|rejected| END
    X -->|mapped MCP call| MCP[Ticket or security-alert mock]
    X --> END
    RET[Policy retriever] --> DB[(ChromaDB policy collection)]
    RAG --> RET
    H -. approval and checkpoint state .-> PG[(PostgreSQL)]
    API[FastAPI chat route] -. checkpoint state .-> PG
```

The main `StateGraph` contains nine nodes: `guardrails`, `supervisor`, `intent`, `chitchat`, `triage`, `it_rag`, `action_composer`, `human_approval`, and `execute`. The supervisor is a deterministic router (`route_next_step` in `src/agents/supervisor/supervisor.py`): it reads the state and picks the next node without an LLM call, and every worker returns to it. Each worker writes its own output field on every exit path, so the graph cannot loop. The intent worker is the only LLM call before the branch. It classifies the request as `chitchat`, `question`, or `action`:

- `chitchat`: a reply without triage, RAG, or actions.
- `question`: RAG answers the question. Triage, approval, and side effects are skipped, and the composer does not propose an action.
- `action`: triage, then the action composer, then human approval, then execution. RAG is not called.

The workflow also clears `proposed_action` for any request that is not `action`, so a ticket or alert can only come from the action path.

The RAG subgraph is separate and has three nodes: query rewriting, policy retrieval, and answer synthesis. The main graph reaches it through the worker-mapped `search_it_policies` tool. Each LLM call and the search log start and duration events (`rag_llm_call_started`, `rag_llm_call_completed`, `rag_llm_call_failed`, `rag_search_results` with `duration_ms`). Each RAG LLM call is capped at `LLM_TIMEOUT_SECONDS`; a stalled rewrite or multi-query call falls back to the original query.

## Worker Tool Map

`src/tools/tool_loader.py` defines the allowed tools and `src/core/dependencies.py` injects the resulting map into workflow configuration.

| Worker | Allowed tools |
|--------|---------------|
| `triage` | None |
| `it_rag` | `search_it_policies` |
| `action_composer` | None |
| `execute` | `create_it_service_ticket`, `send_security_alert_email` |

The action composer proposes an action; it does not invoke MCP side effects. The execute node selects the mapped MCP tool only after approval. The ticket and security-alert servers are local mocks that return simulated results.

## Approval Flow

1. The action composer creates a draft and may propose one of the two supported actions.
2. The workflow registers a pending approval and reaches LangGraph `interrupt()`.
3. The UI sends an approve or reject decision through the approvals API.
4. Approval resumes the checkpoint and calls the matching execute tool. Rejection ends without an MCP call. The decide response carries `execution_result` and an accurate `executed`/`message`, and the outcome is appended to the chat history under the chat thread id.

PostgreSQL stores LangGraph checkpoints and approval actions. Approval persistence also has an in-process cache for operation when the database pool is unavailable. The PostgreSQL user store supports demo UI login only; role-based API authorization is out of scope.

## Retrieval and Ingestion

- ChromaDB contains the IT policy knowledge base; it is not used for long-term user memory.
- `PolicyDocumentIngestor` parses Markdown, TXT, and text-based PDF files. PDF extraction uses pypdf and does not provide OCR for scanned pages.
- Chunks retain source, section, sequence, and available page metadata. Metadata values are kept compatible with ChromaDB.
- Retrieved evidence and citations flow into the response state and Streamlit UI.

## Runtime Boundaries

| Component | Responsibility |
|-----------|----------------|
| FastAPI | Synchronous chat, SSE chat, approvals, ingestion, health, and metrics routes |
| LangGraph | Guardrails, LLM routing, workers, approval interrupt, and approved execution |
| Ollama | One local Llama model used by the runtime agent |
| ChromaDB | Policy document retrieval |
| PostgreSQL | Workflow checkpoints, approval actions, and demo users |
| Short-term store | In-memory conversation history with TTL |
| MCP mocks | Simulated IT ticket creation and security-alert delivery |
| Streamlit | Chat, graph progress, policy ingestion, and approval demonstration |

The Streamlit admin/employee distinction is a UI convenience, not a security boundary. Do not expose the default development stack to an untrusted network.