"""Execute node: runs the approved proposed_action through its MCP tool.

Final step of the Side-Effect Gate pattern:
    RAG (read-only) -> Proposed Action -> HIL Gate (interrupt) -> Execute (side-effect)

The action_type is the name of the MCP tool, so only actions that have an MCP server
behind them (ticket, security alert email) can be executed.
"""

import time

from langchain_core.runnables import RunnableConfig

from src.agents.state import ITHelpdeskState
from src.api.models.agent import AgentEvent
from src.core.observability.logging import get_logger
from src.core.observability.metrics import TOOL_CALLS, TOOL_DURATION
from src.core.user_context import resolve_user_id_from_config

logger = get_logger(__name__)

# Tool argument that identifies the requesting employee.
_USER_ARG = {
    "create_it_service_ticket": "user_id",
    "send_security_alert_email": "reporter_id",
}


async def execute_node(state: ITHelpdeskState, config: RunnableConfig) -> dict:
    """Call the MCP tool named by the approved proposed_action."""
    start = time.time()
    proposed = state.get("proposed_action")
    thread_id = config["configurable"].get("thread_id", "")
    user_id = state.get("user_id") or resolve_user_id_from_config(config)

    if proposed is None:
        logger.warning("execute_node_no_action", thread_id=thread_id)
        return {"execution_result": {"status": "no_action"}, "current_node": "execute"}

    action_type = proposed.get("action_type", "")
    payload = proposed.get("payload") or {}
    tools = config["configurable"].get("tools_by_worker", {}).get("execute", [])
    tool = next((t for t in tools if t.name == action_type), None)

    tool_started = time.perf_counter()
    if action_type not in _USER_ARG or tool is None:
        result = {
            "status": "failed",
            "action_type": action_type,
            "error": f"No MCP tool available for action '{action_type}' (is the MCP server up?)",
        }
        logger.error("execute_tool_unavailable", action_type=action_type, thread_id=thread_id)
    else:
        args = {key: value for key, value in payload.items() if key in tool.args}
        if _USER_ARG[action_type] in tool.args:
            args.setdefault(_USER_ARG[action_type], user_id)

        logger.info("execute_tool_started", tool=action_type, args=args, thread_id=thread_id)
        try:
            output = await tool.ainvoke(args)
            result = {
                "status": "executed",
                "action_type": action_type,
                "args": args,
                "result": output if isinstance(output, str) else str(output),
            }
            logger.info("execute_tool_completed", tool=action_type, result=result["result"])
        except Exception as e:
            logger.exception("execute_tool_failed", tool=action_type)
            result = {
                "status": "failed",
                "action_type": action_type,
                "args": args,
                "error": str(e),
            }

    if tool is not None:
        TOOL_DURATION.labels(tool=action_type).observe(time.perf_counter() - tool_started)
    TOOL_CALLS.labels(
        tool=action_type, status="success" if result["status"] == "executed" else "failed"
    ).inc()
    duration_ms = int((time.time() - start) * 1000)
    event = AgentEvent(
        agent_name="execute",
        event_type="action_executed",
        message=f"{action_type}: {result['status']}",
        metadata={
            "action_type": action_type,
            "status": result["status"],
            "thread_id": thread_id,
            "user_id": user_id,
            "duration_ms": duration_ms,
        },
    )
    return {"execution_result": result, "events": [event], "current_node": "execute"}
