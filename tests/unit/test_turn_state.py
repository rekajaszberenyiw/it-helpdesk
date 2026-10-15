"""Per-turn state reset: events from earlier turns of a thread must not accumulate."""

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from src.agents.state import ITHelpdeskState, new_turn_state
from src.api.models.agent import AgentEvent


def _build_graph():
    def guardrails(state, config):
        return {**new_turn_state()}

    def work(state, config):
        event = AgentEvent(
            agent_name="test",
            event_type="step",
            message=state["user_query"],
        )
        return {"events": [event]}

    graph = StateGraph(ITHelpdeskState)
    graph.add_node("guardrails", guardrails)
    graph.add_node("work", work)
    graph.add_edge(START, "guardrails")
    graph.add_edge("guardrails", "work")
    graph.add_edge("work", END)
    return graph.compile(checkpointer=MemorySaver())


def test_events_do_not_accumulate_across_turns_of_one_thread():
    app = _build_graph()
    config = {"configurable": {"thread_id": "thread-1"}}

    app.invoke({"user_query": "i need a new laptop"}, config)
    state = app.invoke({"user_query": "szia"}, config)

    assert [event.message for event in state["events"]] == ["szia"]
