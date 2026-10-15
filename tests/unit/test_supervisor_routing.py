"""Table-driven tests for the deterministic supervisor router."""

import pytest
from langgraph.graph import END

from src.agents.supervisor.supervisor import route_next_step

ACTION = {"action_type": "CREATE_IT_TICKET", "description": "Laptop", "payload": {}}


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ({"blocked": True}, END),
        ({}, "intent"),
        ({"request_type": "chitchat"}, "chitchat"),
        ({"request_type": "chitchat", "draft_response": "Hello"}, END),
        # Question path: RAG first, composer answers, never triage or approval
        ({"request_type": "question"}, "it_rag"),
        ({"request_type": "question", "rag_answer": ""}, "action_composer"),
        ({"request_type": "question", "rag_answer": "x"}, "action_composer"),
        ({"request_type": "question", "rag_answer": "x", "draft_response": "Answer"}, END),
        ({"request_type": "question", "rag_answer": "x", "draft_response": "Answer",
          "proposed_action": ACTION}, END),
        # Action path: triage first, no RAG, approval gate before any side effect
        ({"request_type": "action"}, "triage"),
        ({"request_type": "action", "issue_category": "hardware_request"}, "action_composer"),
        ({"request_type": "action", "issue_category": "hardware_request", "draft_response": "A"},
         END),
        ({"request_type": "action", "issue_category": "hardware_request", "draft_response": "A",
          "proposed_action": ACTION}, "human_approval"),
        ({"request_type": "action", "issue_category": "hardware_request", "draft_response": "A",
          "proposed_action": ACTION, "action_approved": False}, END),
        ({"request_type": "action", "issue_category": "hardware_request", "draft_response": "A",
          "proposed_action": ACTION, "action_approved": True}, "execute"),
        ({"request_type": "action", "issue_category": "hardware_request", "draft_response": "A",
          "proposed_action": ACTION, "action_approved": True,
          "execution_result": {"status": "executed"}}, END),
    ],
)
def test_route_next_step(state, expected):
    assert route_next_step(state) == expected
