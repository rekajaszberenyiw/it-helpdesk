# Email Agent Architecture

## Supervisor Pattern

```mermaid
graph TB
    subgraph API["FastAPI API"]
        A[POST /emails/process]
        B[POST /approvals/decide]
        C[GET /approvals/pending]
    end

    subgraph Supervisor["Supervisor Agent (LLM)"]
        S[Supervisor Decision]
    end

    subgraph Workers["Tool-Using Workers"]
        T[Triage Worker]
        CO[Compose Worker]
        SC[Schedule Worker]
        SU[Summarize Worker]
    end

    subgraph Human["Human-in-the-Loop"]
        H[Approval Gate]
        D[Human Decision]
    end

    subgraph Execution["Execute Node"]
        E[Execute Actions]
    end

    subgraph Tools["LangChain Tools"]
        E1[fetch_inbox]
        E2[get_email]
        E3[get_thread]
        E4[send_reply]
        E5[apply_labels]
        E6[schedule_followup]
        E7[get_pending_tasks]
        E8[get_calendar_events]
        E9[search_contacts]
        E10[get_user_preferences]
        E11[search_facts]
    end

    subgraph Storage["PostgreSQL"]
        P1[(Checkpoints)]
        P2[(Approvals)]
        P3[(Memory)]
        P4[(Tasks)]
    end

    subgraph LLM["Ollama / LLM"]
        L[llama3.2:latest]
    end

    A --> S
    B --> H
    S -->|triage| T
    S -->|compose| CO
    S -->|schedule| SC
    S -->|summarize| SU
    S -->|human_approval| H
    S -->|done| END

    T --> S
    CO --> S
    SC --> S
    SU --> S

    H -->|approve| E
    H -->|reject| S
    E --> S

    T -.-> Tools
    CO -.-> Tools
    SC -.-> Tools
    SU -.-> Tools

    S -.-> LLM
    T -.-> LLM
    CO -.-> LLM
    SU -.-> LLM

    S -.-> Storage
    T -.-> Storage
    CO -.-> Storage
    SC -.-> Storage
    SU -.-> Storage
    H -.-> Storage
    E -.-> Storage
```

## Workflow Flow

```mermaid
sequenceDiagram
    participant User
    participant API
    participant ContextCheck
    participant Supervisor
    participant Worker
    participant Human
    participant Execute
    participant LLM
    participant DB

    User->>API: POST /emails/process
    API->>ContextCheck: initial state
    ContextCheck->>DB: load long-term memory (ChromaDB)
    DB-->>ContextCheck: contacts, preferences, facts
    ContextCheck->>Supervisor: state + memory_context
    Supervisor->>LLM: decide next worker
    LLM-->>Supervisor: triage
    Supervisor->>Worker: invoke triage
    Worker->>LLM: bind_tools + structured output
    LLM-->>Worker: EmailTriageResult
    Worker-->>Supervisor: triage_result
    Supervisor->>LLM: decide next worker
    LLM-->>Supervisor: compose
    Supervisor->>Worker: invoke compose
    Worker->>LLM: bind_tools + structured output
    LLM-->>Worker: DraftReplyResponse
    Worker-->>Supervisor: draft_reply
    Supervisor->>LLM: decide next worker
    LLM-->>Supervisor: schedule
    Supervisor->>Worker: invoke schedule
    Worker-->>Supervisor: pending_actions
    Supervisor->>LLM: decide next worker
    LLM-->>Supervisor: human_approval
    Supervisor->>Human: interrupt()
    Human->>DB: save pending approval
    DB-->>Human: checkpoint saved

    Note over User,Human: Workflow paused here

    User->>API: POST /approvals/decide (approve)
    API->>Execute: resume workflow
    Execute->>DB: apply actions
    Execute-->>Supervisor: actions executed
    Supervisor->>LLM: decide next worker
    LLM-->>Supervisor: done
    Supervisor-->>API: workflow complete
    API-->>User: 200 OK
```

## Multi-User Isolation

```mermaid
graph LR
    subgraph UserA["User A (user-a)"]
        WA[Workflow: user-a:thread-1]
        PA[Approvals: user-a]
        MA[Memory: user-a]
    end

    subgraph UserB["User B (user-b)"]
        WB[Workflow: user-b:thread-2]
        PB[Approvals: user-b]
        MB[Memory: user-b]
    end

    subgraph PostgreSQL
        WA -.-> PostgreSQL
        PA -.-> PostgreSQL
        MA -.-> PostgreSQL
        WB -.-> PostgreSQL
        PB -.-> PostgreSQL
        MB -.-> PostgreSQL
    end
```

## Component Layers

| Layer | Component | Responsibility |
|-------|-----------|----------------|
| **API** | FastAPI routes | REST endpoints, streaming, auth |
| **Supervisor** | SupervisorAgent | LLM-based routing decision |
| **Workers** | Triage/Compose/Schedule/Summarize | Tool-using agents with structured output |
| **Tools** | LangChain tools | Email, calendar, memory operations |
| **Memory** | Short-term + Long-term | Conversation history + ChromaDB facts |
| **Checkpoint** | AsyncPostgresSaver | Persistent workflow state |
| **Approval** | ApprovalStore | Human-in-the-loop queue |
| **Observability** | OpenTelemetry + Prometheus | Tracing, metrics, structured logging |

## Prompt Templates

All prompts are loaded from YAML files in `src/agents/prompts/templates/`:

```
templates/
├── supervisor_system.yaml               # Supervisor routing prompt
├── supervisor_triage_system.yaml        # Triage worker system prompt
├── supervisor_triage_user.yaml
├── supervisor_compose_system.yaml       # Compose worker system prompt
├── supervisor_compose_user.yaml
├── supervisor_schedule_system.yaml      # Schedule worker system prompt
├── supervisor_schedule_user.yaml
├── supervisor_summarize_system.yaml     # Summarize worker system prompt
└── supervisor_summarize_user.yaml
```

## File Structure

```
src/agents/supervisor/
├── __init__.py              # Re-exports
├── prompts.py               # YAML prompt loader
├── supervisor.py            # SupervisorAgent (LLM routing)
├── triage_worker.py         # TriageWorker (LLM-based, tool-using)
├── compose_worker.py        # ComposeWorker (LLM-based, tool-using)
├── schedule_worker.py       # ScheduleWorker (LLM-based, tool-using, rule fallback)
├── summarize_worker.py      # SummarizeWorker (LLM-based, tool-using)
├── workers.py               # Re-exports from individual modules
└── workflow.py              # Graph builder + compiler
```
