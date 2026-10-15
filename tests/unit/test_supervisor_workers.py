"""Unit tests for the active IT triage and action-composer workers."""


import pytest

from src.agents.supervisor.action_composer_worker import (
    ActionComposerWorker,
    ComposerResult,
)
from src.agents.supervisor.triage_worker import TriageResult, TriageWorker


class _StructuredLLM:
    def __init__(self, response):
        self.response = response

    def with_structured_output(self, _model):
        return self

    async def ainvoke(self, _messages):
        return self.response


def _config() -> dict:
    return {"configurable": {"user_id": "employee-1", "thread_id": "thread-1"}}


@pytest.mark.asyncio
async def test_triage_classifies_it_query():
    llm = _StructuredLLM(
        TriageResult(category="vpn_connectivity", priority="MEDIUM", reasoning="VPN outage")
    )
    result = await TriageWorker(llm).invoke(
        {"user_query": "My VPN disconnects"}, _config()
    )

    assert result["issue_category"] == "vpn_connectivity"
    assert result["priority"] == "MEDIUM"


@pytest.mark.asyncio
async def test_composer_proposes_ticket_for_hardware_request():
    llm = _StructuredLLM(ComposerResult(draft_response="We can arrange a replacement."))
    result = await ActionComposerWorker(llm).invoke(
        {
            "user_query": "My laptop screen is cracked",
            "issue_category": "hardware_request",
            "priority": "MEDIUM",
        },
        _config(),
    )

    assert result["proposed_action"]["action_type"] == "create_it_service_ticket"
    assert result["proposed_action"]["payload"]["title"] == "My laptop screen is cracked"


@pytest.mark.asyncio
async def test_password_policy_question_does_not_propose_action():
    llm = _StructuredLLM(ComposerResult(draft_response="Follow the password policy."))
    result = await ActionComposerWorker(llm).invoke(
        {
            "user_query": "What is the password reset policy?",
            "issue_category": "password_reset",
            "priority": "LOW",
        },
        _config(),
    )

    assert result["proposed_action"] is None