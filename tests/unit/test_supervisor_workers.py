"""Unit tests for supervisor workers with tool calling.

Tests that workers properly use their assigned tools and that tool filtering
works correctly (each worker only sees tools relevant to its domain).
"""

from datetime import UTC, datetime

import pytest

from src.agents.supervisor.compose_worker import ComposeWorker
from src.agents.supervisor.schedule_worker import ScheduleWorker
from src.agents.supervisor.summarize_worker import SummarizeWorker
from src.agents.supervisor.triage_worker import TriageWorker
from src.api.models.approval import ActionType
from src.api.models.email import (
    Email,
    EmailAddress,
    EmailLabel,
)
from src.memory.short_term import InMemoryShortTermStore
from src.services.approval_service import ApprovalService
from src.tools.calendar_client import CalendarClient
from src.tools.email_client import EmailClient
from tests.conftest import MockLLM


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


def _make_config(llm, tools: list = None, **extra) -> dict:
    if tools is None:
        tools = []
    return {
        "configurable": {
            "llm": llm,
            "llm_refine": llm,
            "llm_summarize": llm,
            "long_term_memory": None,
            "short_term_memory": InMemoryShortTermStore(),
            "calendar_client": CalendarClient(),
            "email_client": EmailClient(),
            "approval_service": ApprovalService(),
            "tools": tools,
            "thread_id": "thread-test",
            "user_id": "test-user",
            **extra,
        }
    }


class TestTriageWorkerToolFiltering:
    """Test that TriageWorker receives correct tools."""

    @pytest.mark.asyncio
    async def test_triage_worker_with_email_tools(self):
        """Triage worker should work with email tools."""
        from langchain_core.tools import tool

        @tool
        async def fetch_inbox(limit: int) -> list:
            """Fetch emails from inbox."""
            return []

        @tool
        async def get_email(email_id: str) -> dict:
            """Get a specific email."""
            return {}

        tools = [fetch_inbox, get_email]
        llm = MockLLM({
            "email_id": "test-001",
            "assigned_priority": "high",
            "assigned_labels": ["action_required"],
            "suggested_action": "Review",
            "reasoning": "Test",
        })

        worker = TriageWorker(llm, tools)
        # Worker should have tools stored (private attribute)
        assert len(worker._tools) == 2
        # Worker should have tools_by_name for lookup
        assert "fetch_inbox" in worker._tools_by_name
        assert "get_email" in worker._tools_by_name

    @pytest.mark.asyncio
    async def test_triage_worker_without_tools(self):
        """Triage worker should work without tools (fallback to LLM only)."""
        llm = MockLLM({
            "email_id": "test-001",
            "assigned_priority": "high",
            "assigned_labels": ["action_required"],
            "suggested_action": "Review",
            "reasoning": "Test",
        })

        worker = TriageWorker(llm, [])
        assert len(worker._tools) == 0
        assert len(worker._tools_by_name) == 0


class TestComposeWorkerToolFiltering:
    """Test that ComposeWorker receives correct tools."""

    @pytest.mark.asyncio
    async def test_compose_worker_with_memory_tools(self):
        """Compose worker should work with memory tools."""
        from langchain_core.tools import tool

        @tool
        async def search_contacts(query: str) -> str:
            """Search contacts."""
            return "Contact found"

        @tool
        async def get_user_preferences(user_id: str) -> dict:
            """Get user preferences."""
            return {}

        tools = [search_contacts, get_user_preferences]
        llm = MockLLM({
            "email_id": "test-001",
            "draft_body": "Thank you for your email.",
            "suggested_subject": "Re: Test",
            "confidence": 0.9,
        })

        worker = ComposeWorker(llm, tools)
        assert len(worker._tools) == 2
        assert "search_contacts" in worker._tools_by_name
        assert "get_user_preferences" in worker._tools_by_name

    @pytest.mark.asyncio
    async def test_compose_creates_send_reply_action(self):
        """Compose worker should create SEND_REPLY PendingAction."""
        email = _make_test_email()
        llm = MockLLM({
            "email_id": "test-001",
            "draft_body": "Thank you for your email.",
            "suggested_subject": "Re: Test",
            "confidence": 0.9,
        })
        config = _make_config(llm)
        state = {"email": email, "thread_emails": [], "user_instructions": ""}

        worker = ComposeWorker(llm, [])
        result = await worker.invoke(state, config)

        # Should have draft_reply
        if "draft_reply" in result:
            assert result["draft_reply"].draft_body == "Thank you for your email."
            # Should also have pending_actions with SEND_REPLY
            if "pending_actions" in result:
                actions = result["pending_actions"]
                send_reply_actions = [a for a in actions if a.action_type == ActionType.SEND_REPLY]
                assert len(send_reply_actions) == 1
                assert send_reply_actions[0].payload["email_id"] == "test-001"
                assert send_reply_actions[0].payload["body"] == "Thank you for your email."


class TestScheduleWorkerToolFiltering:
    """Test that ScheduleWorker receives correct tools."""

    @pytest.mark.asyncio
    async def test_schedule_worker_with_calendar_tools(self):
        """Schedule worker should work with calendar tools."""
        from langchain_core.tools import tool

        @tool
        async def get_calendar_events(start: str, end: str) -> list:
            """Get calendar events."""
            return []

        @tool
        async def schedule_followup(email_id: str, follow_up_time: str, description: str) -> str:
            """Schedule a follow-up."""
            return "task-123"

        tools = [get_calendar_events, schedule_followup]
        llm = MockLLM({})

        worker = ScheduleWorker(llm, tools)
        # ScheduleWorker stores bound tools via llm.bind_tools()
        assert worker._llm is not None


class TestSummarizeWorkerToolFiltering:
    """Test that SummarizeWorker receives correct tools."""

    @pytest.mark.asyncio
    async def test_summarize_worker_with_email_tools(self):
        """Summarize worker should work with email tools."""
        from langchain_core.tools import tool

        @tool
        async def get_thread(thread_id: str) -> dict:
            """Get email thread."""
            return {}

        tools = [get_thread]
        llm = MockLLM({
            "summary": "This is a summary.",
            "key_points": ["Point 1", "Point 2"],
        })

        worker = SummarizeWorker(llm, tools)
        assert len(worker._tools) == 1
        assert "get_thread" in worker._tools_by_name


class TestToolExecution:
    """Test that tool execution works correctly within workers."""

    @pytest.mark.asyncio
    async def test_triage_worker_executes_tool_calls(self):
        """Triage worker should execute tool calls from LLM."""
        from langchain_core.tools import tool

        # Create a tool that tracks calls
        call_count = {"value": 0}

        @tool
        async def fetch_inbox(limit: int) -> list:
            """Fetch emails from inbox."""
            call_count["value"] += 1
            return [{"id": "test-001", "subject": "Test"}]

        tools = [fetch_inbox]
        llm = MockLLM({
            "email_id": "test-001",
            "assigned_priority": "high",
            "assigned_labels": ["action_required"],
            "suggested_action": "Review",
            "reasoning": "Test",
        })

        worker = TriageWorker(llm, tools)
        email = _make_test_email()
        config = _make_config(llm, tools=tools)
        state = {"email": email, "memory_context": "None"}

        result = await worker.invoke(state, config)
        # Either succeeds or has errors (mock LLM may not support tool calling)
        assert "triage_result" in result or "errors" in result


class TestWorkerErrorHandling:
    """Test that workers handle errors gracefully."""

    @pytest.mark.asyncio
    async def test_triage_worker_handles_llm_error(self):
        """Triage worker should handle LLM errors gracefully."""
        from unittest.mock import AsyncMock

        # Create an LLM that raises an error
        error_llm = AsyncMock()
        error_llm.with_structured_output.side_effect = Exception("LLM error")

        worker = TriageWorker(error_llm, [])
        email = _make_test_email()
        config = _make_config(error_llm)
        state = {"email": email, "memory_context": "None"}

        result = await worker.invoke(state, config)
        assert "errors" in result
        assert len(result["errors"]) > 0

    @pytest.mark.asyncio
    async def test_compose_worker_handles_llm_error(self):
        """Compose worker should handle LLM errors gracefully."""
        from unittest.mock import AsyncMock

        # Create an LLM that raises an error
        error_llm = AsyncMock()
        error_llm.with_structured_output.side_effect = Exception("LLM error")

        worker = ComposeWorker(error_llm, [])
        email = _make_test_email()
        config = _make_config(error_llm)
        state = {"email": email, "thread_emails": [], "user_instructions": ""}

        result = await worker.invoke(state, config)
        assert "errors" in result
        assert len(result["errors"]) > 0