"""Supervisor routing for the IT Helpdesk workflow.

The supervisor is a deterministic router: it reads the workflow state and picks
the next node without an LLM call. Every worker writes its own output field on
every exit path, so each step moves the state forward and the graph cannot loop.
"""

from langgraph.graph import END

from src.agents.state import ITHelpdeskState


def route_next_step(state: ITHelpdeskState) -> str:
    """Return the next node name, or END, from the current workflow state."""
    if state.get("blocked"):
        return END

    request_type = state.get("request_type")
    if request_type is None:
        return "intent"
    if request_type == "chitchat":
        return END if state.get("draft_response") is not None else "chitchat"

    # Questions are answered from policy evidence only; they never reach triage or approval.
    if request_type == "question":
        if state.get("rag_answer") is None:
            return "it_rag"
        return "action_composer" if state.get("draft_response") is None else END

    # Action requests skip RAG: triage categorises, the composer proposes the tool call.
    if state.get("issue_category") is None:
        return "triage"
    if state.get("draft_response") is None:
        return "action_composer"

    # Side-Effect Gate: only a proposed action can pause for approval or run
    if state.get("proposed_action") is None:
        return END
    if state.get("action_approved") is None:
        return "human_approval"
    if state.get("action_approved") is False:
        return END
    if state.get("execution_result") is None:
        return "execute"
    return END