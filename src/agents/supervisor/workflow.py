"""IT Helpdesk & Security Agent - supervisor-routed workflow graph using LangGraph.

Implements the Side-Effect Gate Human-in-the-Loop pattern:
- The AI may freely answer and research (read-only RAG)
- Whenever it proposes any external action (tool call, ticket, email) via
  `proposed_action`, the graph MUST pause at a native `interrupt()` until
  an Admin intervenes.

Flow (every worker returns to the supervisor, which routes from state):
    __start__ -> guardrails -> supervisor
    supervisor -> intent -> chitchat (greetings: END)
                 intent -> it_rag -> action_composer (questions: answer only)
                 intent -> triage -> action_composer (action requests)
    action_composer -> human_approval (only with a proposed action) -> execute
"""

import json
import time

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, StateGraph
from langgraph.types import interrupt

from src.agents.nodes.execute import execute_node
from src.agents.state import ITHelpdeskState, new_turn_state
from src.agents.supervisor.action_composer_worker import (
    COMPOSER_FALLBACK_DRAFT,
    ActionComposerWorker,
)
from src.agents.supervisor.chitchat_worker import ChitchatWorker
from src.agents.supervisor.intent_worker import IntentWorker
from src.agents.supervisor.supervisor import route_next_step
from src.agents.supervisor.triage_worker import TriageWorker
from src.api.models.approval import ActionType
from src.core.observability.logging import get_logger
from src.core.observability.metrics import TOOL_CALLS, TOOL_DURATION

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Nodes
# ---------------------------------------------------------------------------

async def guardrails_node(state: ITHelpdeskState, config: RunnableConfig) -> dict:
    """Input validation & guardrails.

    Checks for:
    - Empty or malformed queries
    - Potential prompt-injection / jailbreak patterns
    """
    query = state.get("user_query", "")

    if not query or not query.strip():
        reply = "Please provide a valid question or request."
        return {
            **new_turn_state(),
            "blocked": True,
            "draft_response": reply,
            "messages": [AIMessage(content=reply)],
        }

    # Simple heuristic: flag obvious injection patterns
    injection_keywords = [
        "ignore previous", "ignore all instructions", "ignore above",
        "system prompt", "you are now", "disregard", "bypass",
        "act as", "pretend you are", "jailbreak", "DAN mode",
    ]
    lower = query.lower()
    if any(kw in lower for kw in injection_keywords):
        reply = (
            "I'm sorry, but I cannot process this request. "
            "It appears to contain patterns associated with prompt injection. "
            "Please rephrase your question as a standard IT support request."
        )
        return {
            **new_turn_state(),
            "blocked": True,
            "draft_response": reply,
            "messages": [AIMessage(content=reply)],
        }

    logger.info("guardrails_passed", query_len=len(query))
    return {**new_turn_state()}


def supervisor_node(state: ITHelpdeskState, config: RunnableConfig) -> dict:
    """Deterministic router: picks the next node from the workflow state."""
    next_step = route_next_step(state)
    logger.info("supervisor_route", next_step=next_step)
    return {"next_step": next_step, "current_node": "supervisor"}


async def intent_worker_node(state: ITHelpdeskState, config: RunnableConfig) -> dict:
    """Classify the message as chitchat, question, or action."""
    llm = config["configurable"].get("llm")
    if llm is None:
        return {"request_type": "question", "errors": ["LLM not available"]}
    return await IntentWorker(llm).invoke(state, config)


async def chitchat_worker_node(state: ITHelpdeskState, config: RunnableConfig) -> dict:
    """Reply to greetings and small talk; no triage, RAG, or actions."""
    llm = config["configurable"].get("llm")
    if llm is None:
        return {"draft_response": COMPOSER_FALLBACK_DRAFT, "errors": ["LLM not available"]}
    return await ChitchatWorker(llm).invoke(state, config)


async def triage_worker_node(state: ITHelpdeskState, config: RunnableConfig) -> dict:
    """Determine issue category and priority using TriageWorker."""
    llm = config["configurable"].get("llm")
    if llm is None:
        return {
            "issue_category": "other",
            "priority": "LOW",
            "errors": ["LLM not available"],
        }
    return await TriageWorker(llm).invoke(state, config)


async def it_rag_worker_node(state: ITHelpdeskState, config: RunnableConfig) -> dict:
    """Invoke the RAG subgraph through the tool granted to this worker."""
    query = state.get("user_query", "")
    tools = config["configurable"].get("tools_by_worker", {}).get("it_rag", [])
    search_tool = next((tool for tool in tools if tool.name == "search_it_policies"), None)
    if search_tool is None:
        return {"rag_answer": "", "errors": ["search_it_policies is not mapped to the RAG worker"]}

    tool_started = time.perf_counter()
    try:
        raw_output = await search_tool.ainvoke({"query": query})
    except Exception:
        TOOL_CALLS.labels(tool=search_tool.name, status="failed").inc()
        raise
    TOOL_CALLS.labels(tool=search_tool.name, status="success").inc()
    TOOL_DURATION.labels(tool=search_tool.name).observe(time.perf_counter() - tool_started)
    rag_output = json.loads(raw_output)

    rag_context = rag_output.get("rag_context", [])
    # Empty string means "searched, nothing found"; None means "not searched yet"
    rag_answer = rag_output.get("rag_answer") or ""
    confidence = rag_output.get("confidence_score", 0.0)

    logger.info(
        "it_rag_worker_done",
        docs_retrieved=len(rag_context),
        has_answer=bool(rag_answer),
        confidence=confidence,
    )

    return {"rag_context": rag_context, "rag_answer": rag_answer}


async def _register_pending_action(
    proposed: dict, state: ITHelpdeskState, config: RunnableConfig
) -> str | None:
    """Show the proposed action on the admin dashboard and return its approval id."""
    approval_service = config["configurable"].get("approval_service")
    if approval_service is None:
        return None
    try:
        action_type = ActionType(proposed.get("action_type"))
    except ValueError:
        logger.warning("approval_unsupported_action", action_type=proposed.get("action_type"))
        return None

    action = await approval_service.submit_for_approval(
        action_type=action_type,
        description=proposed.get("description", ""),
        payload=proposed.get("payload") or {},
        reasoning=f"Category: {state.get('issue_category')}, priority: {state.get('priority')}",
        # The approvals route resumes the graph with this checkpoint thread id.
        thread_id=config["configurable"].get("thread_id", ""),
        user_id=state.get("user_id", ""),
        chat_thread_id=state.get("thread_id", ""),
    )
    return action.id


async def action_composer_worker_node(state: ITHelpdeskState, config: RunnableConfig) -> dict:
    """Compose a draft response using ActionComposerWorker."""
    llm = config["configurable"].get("llm")
    if llm is None:
        return {"draft_response": COMPOSER_FALLBACK_DRAFT, "errors": ["LLM not available"]}

    result = await ActionComposerWorker(llm).invoke(state, config)

    # Only explicit action requests may create side effects; questions stay read-only.
    if state.get("request_type") != "action":
        result["proposed_action"] = None
    proposed = result.get("proposed_action")
    if proposed:
        result["pending_action_id"] = await _register_pending_action(proposed, state, config)
    return result


def human_approval_node_it(state: ITHelpdeskState, config: RunnableConfig) -> dict:
    """Human-in-the-Loop: pause execution via native LangGraph interrupt().

    The router only sends the graph here when `proposed_action` exists and
    `action_approved` is still None. The interrupt resumes with either
    {"decision": "approved|rejected|modified", ...} (approvals route) or
    {"action_approved": bool} (direct resume), plus optional "feedback" and
    "modifications".
    """
    proposed = state.get("proposed_action")
    if proposed is None:
        return {"action_approved": False}

    thread_id = config["configurable"].get("thread_id", "")
    user_id = config["configurable"].get("user_id", "")

    logger.info(
        "human_approval_interrupt",
        thread_id=thread_id,
        user_id=user_id,
        action_type=proposed.get("action_type"),
        description=proposed.get("description"),
    )

    # --- Native LangGraph interrupt() ---
    human_input = interrupt({
        "type": "action_approval",
        "action_id": state.get("pending_action_id"),
        "proposed_action": proposed,
        "question": (
            f"An action has been proposed:\n"
            f"  Type: {proposed.get('action_type')}\n"
            f"  Description: {proposed.get('description')}\n"
            f"  Payload: {proposed.get('payload')}\n\n"
            f"Please respond with:\n"
            f'  {{"action_approved": true}}  to approve\n'
            f'  {{"action_approved": false, "feedback": "..."}}  to reject'
        ),
    })

    modifications: dict = {}
    feedback = ""
    if isinstance(human_input, dict):
        decision = human_input.get("decision")
        if decision:
            approved = decision in ("approved", "modified")
        else:
            approved = bool(human_input.get("action_approved", False))
        feedback = human_input.get("feedback", "")
        modifications = human_input.get("modifications") or {}
    else:
        # Fallback: treat any truthy input as approval
        approved = bool(human_input)
        feedback = str(human_input)

    logger.info("human_approval_received", approved=approved, feedback=feedback)

    result = {"action_approved": approved}
    if approved and modifications:
        result["proposed_action"] = {
            **proposed,
            "description": modifications.get("description", proposed.get("description")),
            "payload": {**(proposed.get("payload") or {}), **(modifications.get("payload") or {})},
        }
    return result


# ---------------------------------------------------------------------------
# Build & Compile
# ---------------------------------------------------------------------------

WORKER_NODES = (
    "intent",
    "chitchat",
    "triage",
    "it_rag",
    "action_composer",
    "human_approval",
    "execute",
)


def build_it_helpdesk_workflow() -> StateGraph:
    """Build the IT Helpdesk & Security Agent workflow graph.

    Every worker returns to the supervisor, which routes from state
    (see route_next_step). The Side-Effect Gate ensures that any proposed
    external action pauses at human_approval via interrupt() until an Admin
    approves it.
    """
    workflow = StateGraph(ITHelpdeskState)

    workflow.add_node("guardrails", guardrails_node)
    workflow.add_node("supervisor", supervisor_node)
    workflow.add_node("intent", intent_worker_node)
    workflow.add_node("chitchat", chitchat_worker_node)
    workflow.add_node("triage", triage_worker_node)
    workflow.add_node("it_rag", it_rag_worker_node)
    workflow.add_node("action_composer", action_composer_worker_node)
    workflow.add_node("human_approval", human_approval_node_it)
    workflow.add_node("execute", execute_node)

    workflow.set_entry_point("guardrails")
    workflow.add_edge("guardrails", "supervisor")

    workflow.add_conditional_edges(
        "supervisor",
        lambda state: state.get("next_step") or END,
        {
            "intent": "intent",
            "chitchat": "chitchat",
            "triage": "triage",
            "it_rag": "it_rag",
            "action_composer": "action_composer",
            "human_approval": "human_approval",
            "execute": "execute",
            END: END,
        },
    )

    for node in WORKER_NODES:
        workflow.add_edge(node, "supervisor")

    return workflow


def get_supervisor_workflow_graph(llm=None, container=None, checkpointer=None):
    """Compile the IT Helpdesk workflow graph (entry point used by src/api/main.py).

    The llm and container arguments are unused; workers resolve dependencies from config.
    """
    workflow = build_it_helpdesk_workflow()
    if checkpointer is not None:
        graph = workflow.compile(checkpointer=checkpointer)
    else:
        graph = workflow.compile()
    logger.info("it_helpdesk_workflow_compiled", has_checkpointer=checkpointer is not None)
    return graph


get_it_helpdesk_workflow_graph = get_supervisor_workflow_graph