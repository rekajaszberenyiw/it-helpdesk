"""Integration tests for the supervisor workflow (uses mock LLM)."""

from datetime import UTC, datetime

import pytest

from src.agents.supervisor.workflow import build_supervisor_workflow
from src.api.models.email import Email, EmailAddress, EmailLabel, EmailPriority
from src.memory.short_term import InMemoryShortTermStore
from src.services.approval_service import ApprovalService
from src.tools.calendar_client import CalendarClient
from tests.conftest import MockLLM


def _make_mock_llm(triage_response: dict | None = None):
    """Create a mock LLM that returns predetermined JSON responses."""
    default_triage = {
        "email_id": "test-001",
        "assigned_priority": "high",
        "assigned_labels": ["action_required"],
        "suggested_action": "Review and respond to budget proposal",
        "reasoning": "Contains deadline and requires action from the user",
    }
    response_data = triage_response or default_triage
    return MockLLM(response_data)


def _make_test_email() -> Email:
    return Email(
        id="test-001",
        thread_id="thread-test",
        from_address=EmailAddress(name="Test Sender", email="sender@test.com"),
        to_addresses=[EmailAddress(name="User", email="user@company.com")],
        subject="Test Email - Action Needed",
        body="Please review this document by Friday.",
        timestamp=datetime.now(UTC),
        labels=[EmailLabel.INBOX],
    )


@pytest.fixture
def workflow():
    """Create a compiled supervisor workflow without checkpointer for testing."""
    llm = _make_mock_llm()
    
    class MockContainer:
        def get_tools_for_worker(self, worker_type):
            return []
    
    graph = build_supervisor_workflow(llm, MockContainer())
    return graph.compile()


@pytest.mark.asyncio
async def test_workflow_triage_only(workflow):
    """Test that the workflow can triage a single email."""
    email = _make_test_email()
    mock_llm = _make_mock_llm()

    config = {
        "configurable": {
            "llm": mock_llm,
            "long_term_memory": None,
            "short_term_memory": InMemoryShortTermStore(),
            "calendar_client": CalendarClient(),
            "approval_service": ApprovalService(),
        }
    }

    initial_state = {
        "email": email,
        "thread_emails": [],
        "user_instructions": "",
        "workflow_id": "test-wf-001",
        "messages": [],
    }

    result = await workflow.ainvoke(initial_state, config=config)

    assert result.get("triage_result") is not None
    assert result["triage_result"].assigned_priority == EmailPriority.HIGH
    assert EmailLabel.ACTION_REQUIRED in result["triage_result"].assigned_labels


@pytest.mark.asyncio
async def test_workflow_low_priority_skips_compose():
    """Low priority emails skip the compose node."""
    email = _make_test_email()
    mock_llm = _make_mock_llm({
        "email_id": "test-001",
        "assigned_priority": "low",
        "assigned_labels": ["informational"],
        "suggested_action": "Read when convenient",
        "reasoning": "Newsletter, no action needed",
    })

    class MockContainer:
        def get_tools_for_worker(self, worker_type):
            return []

    # Build workflow with low-priority LLM (not the shared fixture)
    graph = build_supervisor_workflow(mock_llm, MockContainer())
    workflow = graph.compile()

    config = {
        "configurable": {
            "llm": mock_llm,
            "long_term_memory": None,
            "short_term_memory": InMemoryShortTermStore(),
            "calendar_client": CalendarClient(),
            "approval_service": ApprovalService(),
        }
    }

    initial_state = {
        "email": email,
        "thread_emails": [],
        "user_instructions": "",
        "workflow_id": "test-wf-002",
        "messages": [],
    }

    result = await workflow.ainvoke(initial_state, config=config)

    assert result.get("triage_result") is not None
    assert result["triage_result"].assigned_priority == EmailPriority.LOW
    # Should not have a draft reply for low-priority
    assert result.get("draft_reply") is None
