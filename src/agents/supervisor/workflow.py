"""Supervisor-based workflow graph using LangGraph.

Implements the Supervisor pattern:
- Context Check: Loads long-term memory (ChromaDB) into memory_context
- Supervisor (LLM) decides which worker runs next
- Workers are tool-using agents that discover tools via MCP protocol
- Each worker gets a filtered tool set appropriate for its domain
- Human-in-the-loop via LangGraph interrupt()
"""

import time

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, StateGraph

from src.agents.nodes.context_check import context_check_node
from src.agents.nodes.execute import execute_node
from src.agents.nodes.human_approval import human_approval_node
from src.agents.state import ApprovalState, EmailAgentState
from src.agents.supervisor.supervisor import SupervisorAgent
from src.agents.supervisor.workers import (
    ComposeWorker,
    ScheduleWorker,
    SummarizeWorker,
    TriageWorker,
)
from src.core.observability.logging import get_logger
from src.core.observability.metrics import (
    AGENT_DURATION,
    AGENT_INVOCATIONS,
)

logger = get_logger(__name__)


def _route_after_supervisor(state: EmailAgentState) -> str:
    """Route based on supervisor's decision.
    
    The supervisor returns next_worker as a string (e.g. "triage"),
    so we match against string values directly.
    """
    next_worker = state.get("next_worker", "")
    
    # Map string values to node names
    routing = {
        "triage": "triage",
        "compose": "compose",
        "schedule": "schedule",
        "summarize": "summarize",
        "human_approval": "human_approval",
        "done": END,
    }
    
    return routing.get(next_worker, END)


def _route_after_human_approval(state: EmailAgentState) -> str:
    """After human approval, either execute or go back to supervisor."""
    if state.get("approval_state") == ApprovalState.APPROVED:
        return "execute"
    elif state.get("approval_state") == ApprovalState.REJECTED:
        # After rejection, let supervisor decide what to do next
        return "supervisor"
    return "supervisor"


def _route_after_execute(state: EmailAgentState) -> str:
    """After execution, let supervisor decide if more work is needed."""
    return "supervisor"


def build_supervisor_workflow(llm, container) -> StateGraph:
    """Build a supervisor-based workflow graph.
    
    Flow: __start__ → context_check → supervisor → workers → ... → END
    
    Each worker discovers its tools from the container at runtime,
    getting only the tools appropriate for its domain.
    
    Args:
        llm: The LLM to use for supervisor and workers
        container: ServiceContainer with get_tools_for_worker() method
    
    Returns:
        StateGraph ready to be compiled
    """
    workflow = StateGraph(EmailAgentState)
    
    # Create supervisor (no tools needed - it just routes)
    supervisor = SupervisorAgent(llm)
    
    # Context check node (loads ChromaDB facts into memory_context)
    # This is the FIRST node - ensures long-term memory is available before triage
    workflow.add_node("context_check", context_check_node)
    
    # Supervisor node
    async def supervisor_node(state: EmailAgentState, config: RunnableConfig) -> dict:
        # --- Hard step limit to prevent infinite loops ---
        step_count = state.get("step_count", 0) + 1
        if step_count >= 10:
            logger.warning(
                "supervisor_step_limit_reached",
                step_count=step_count,
            )
            return {
                "next_worker": "done",
                "supervisor_reasoning": f"Step limit reached ({step_count})",
                "step_count": step_count,
            }

        result = await supervisor.decide(state, config)
        result["step_count"] = step_count
        return result
    
    # Worker nodes - each gets its filtered tools from container at runtime
    async def triage_node(state: EmailAgentState, config: RunnableConfig) -> dict:
        start = time.time()
        email_id = state.get("email") and state["email"].id
        logger.info("triage_node_entering", email_id=email_id)
        try:
            tools = container.get_tools_for_worker("triage")
            logger.info("triage_node_tools_loaded", count=len(tools))
            worker = TriageWorker(llm, tools)
            result = await worker.invoke(state, config)
            duration = time.time() - start
            AGENT_DURATION.labels(agent_name="triage").observe(duration)
            AGENT_INVOCATIONS.labels(agent_name="triage", status="success").inc()
            logger.info("triage_node_exiting", has_triage=result.get("triage_result") is not None, has_errors=bool(result.get("errors")), duration=round(duration, 3))
            return result
        except Exception as e:
            duration = time.time() - start
            AGENT_DURATION.labels(agent_name="triage").observe(duration)
            AGENT_INVOCATIONS.labels(agent_name="triage", status="error").inc()
            logger.error("triage_node_error", error=str(e), duration=round(duration, 3))
            return {"errors": [str(e)]}
    
    async def compose_node(state: EmailAgentState, config: RunnableConfig) -> dict:
        start = time.time()
        try:
            tools = container.get_tools_for_worker("compose")
            worker = ComposeWorker(llm, tools)
            result = await worker.invoke(state, config)
            duration = time.time() - start
            AGENT_DURATION.labels(agent_name="compose").observe(duration)
            AGENT_INVOCATIONS.labels(agent_name="compose", status="success").inc()
            return result
        except Exception as e:
            duration = time.time() - start
            AGENT_DURATION.labels(agent_name="compose").observe(duration)
            AGENT_INVOCATIONS.labels(agent_name="compose", status="error").inc()
            logger.error("compose_node_error", error=str(e), duration=round(duration, 3))
            return {"errors": [str(e)]}
    
    async def schedule_node(state: EmailAgentState, config: RunnableConfig) -> dict:
        start = time.time()
        try:
            tools = container.get_tools_for_worker("schedule")
            worker = ScheduleWorker(llm, tools)
            result = await worker.invoke(state, config)
            duration = time.time() - start
            AGENT_DURATION.labels(agent_name="schedule").observe(duration)
            AGENT_INVOCATIONS.labels(agent_name="schedule", status="success").inc()
            return result
        except Exception as e:
            duration = time.time() - start
            AGENT_DURATION.labels(agent_name="schedule").observe(duration)
            AGENT_INVOCATIONS.labels(agent_name="schedule", status="error").inc()
            logger.error("schedule_node_error", error=str(e), duration=round(duration, 3))
            return {"errors": [str(e)]}
    
    async def summarize_node(state: EmailAgentState, config: RunnableConfig) -> dict:
        start = time.time()
        try:
            tools = container.get_tools_for_worker("summarize")
            worker = SummarizeWorker(llm, tools)
            result = await worker.invoke(state, config)
            duration = time.time() - start
            AGENT_DURATION.labels(agent_name="summarize").observe(duration)
            AGENT_INVOCATIONS.labels(agent_name="summarize", status="success").inc()
            return result
        except Exception as e:
            duration = time.time() - start
            AGENT_DURATION.labels(agent_name="summarize").observe(duration)
            AGENT_INVOCATIONS.labels(agent_name="summarize", status="error").inc()
            logger.error("summarize_node_error", error=str(e), duration=round(duration, 3))
            return {"errors": [str(e)]}
    
    # Add nodes
    workflow.add_node("supervisor", supervisor_node)
    workflow.add_node("triage", triage_node)
    workflow.add_node("compose", compose_node)
    workflow.add_node("schedule", schedule_node)
    workflow.add_node("summarize", summarize_node)
    workflow.add_node("human_approval", human_approval_node)
    workflow.add_node("execute", execute_node)
    
    # Entry point: context_check first (loads memory), then supervisor decides
    workflow.set_entry_point("context_check")
    workflow.add_edge("context_check", "supervisor")
    
    # Supervisor routes to workers or END
    workflow.add_conditional_edges(
        "supervisor",
        _route_after_supervisor,
        {
            "triage": "triage",
            "compose": "compose",
            "schedule": "schedule",
            "summarize": "summarize",
            "human_approval": "human_approval",
            END: END,
        },
    )
    
    # Workers route back to supervisor (which decides next step)
    workflow.add_edge("triage", "supervisor")
    workflow.add_edge("compose", "supervisor")
    workflow.add_edge("summarize", "supervisor")
    workflow.add_edge("schedule", "supervisor")
    
    # Human approval routes to execute (if approved) or supervisor (if rejected)
    workflow.add_conditional_edges(
        "human_approval",
        _route_after_human_approval,
        {
            "execute": "execute",
            "supervisor": "supervisor",
            END: END,
        },
    )
    
    # Execute routes back to supervisor (for more work) or END
    workflow.add_edge("execute", "supervisor")
    
    return workflow


def get_supervisor_workflow_graph(llm, container, checkpointer=None):
    """Get the compiled supervisor workflow graph.
    
    Args:
        llm: The LLM to use
        container: ServiceContainer with get_tools_for_worker() method
        checkpointer: Optional checkpointer (passed from lifespan, since get_checkpointer() is async)
    
    Returns:
        Compiled LangGraph application
    """
    workflow = build_supervisor_workflow(llm, container)
    
    if checkpointer is not None:
        graph = workflow.compile(checkpointer=checkpointer)
        logger.info("supervisor_workflow_compiled", has_checkpointer=True)
    else:
        graph = workflow.compile()
        logger.info("supervisor_workflow_compiled", has_checkpointer=False)
    
    return graph