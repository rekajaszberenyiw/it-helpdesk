
"""Shared test fixtures and utilities."""

import json
from typing import Any, TypeVar

from pydantic import BaseModel
from pytest import fixture

from src.memory.short_term import InMemoryShortTermStore
from src.services.approval_service import ApprovalService
from src.services.email_service import EmailService
from src.tools.calendar_client import CalendarClient
from src.tools.email_client import EmailClient

T = TypeVar("T", bound=BaseModel)


class MockStructuredOutput:
    """Mock for LLM.with_structured_output() — validates dict against Pydantic model."""

    def __init__(self, response_data: dict, model: type[T]) -> None:
        self._response_data = response_data
        self._model = model

    async def ainvoke(self, messages: list, **kwargs: Any) -> T:
        """Validate response_data against the Pydantic model and return it.
        
        For SupervisorDecision, return a proper routing decision instead of triage data.
        For DraftReplyResponse, return proper draft data.
        """
        # Check if the model is SupervisorDecision (needs next_worker + reasoning)
        model_fields = self._model.model_fields
        if "next_worker" in model_fields:
            # SupervisorDecision - route based on state checklist
            from langchain_core.messages import HumanMessage

            from src.agents.supervisor.supervisor import NextWorker, SupervisorDecision
            
            # Only search in HumanMessage content (the state summary), NOT SystemMessage
            # (SystemMessage contains decision rules with "high/critical" keywords)
            state_content = ""
            for m in (messages or []):
                if isinstance(m, HumanMessage):
                    state_content = str(m.content)
                    break
            
            if "triage_result: MISSING" in state_content:
                return SupervisorDecision(next_worker=NextWorker.TRIAGE, reasoning="New email needs classification")
            
            # After triage - decide based on priority in state summary
            if "draft_reply: MISSING" in state_content and "pending_actions: MISSING" in state_content:
                # Check actual triage priority in state, not system prompt
                if "Triage: critical" in state_content or "Triage: high" in state_content:
                    return SupervisorDecision(next_worker=NextWorker.COMPOSE, reasoning="High priority needs reply")
                else:
                    return SupervisorDecision(next_worker=NextWorker.SCHEDULE, reasoning="Low priority, schedule follow-up")
            
            # After compose - go to schedule
            if "draft_reply: EXISTS" in state_content and "pending_actions: MISSING" in state_content:
                return SupervisorDecision(next_worker=NextWorker.SCHEDULE, reasoning="Draft ready, schedule next")
            
            # After schedule - check if approval is needed
            if "pending_actions: EXISTS" in state_content:
                # If approval state is PENDING, go to human_approval
                if "Approval state: pending" in state_content:
                    return SupervisorDecision(next_worker=NextWorker.HUMAN_APPROVAL, reasoning="Approval needed")
                # Otherwise (not_required, approved, rejected) - done
                return SupervisorDecision(next_worker=NextWorker.DONE, reasoning="All done")
            
            # Fallback
            return SupervisorDecision(next_worker=NextWorker.DONE, reasoning="Workflow complete")
        
        # Check if the model is DraftReplyResponse (needs draft_body + confidence)
        if "draft_body" in model_fields:
            # DraftReplyResponse - return proper draft data
            return self._model(
                email_id=self._response_data.get("email_id", "test-001"),
                draft_body=self._response_data.get("draft_body", "Thank you for your email. I will review this and get back to you shortly."),
                suggested_subject=self._response_data.get("suggested_subject", "Re: Test Email"),
                confidence=self._response_data.get("confidence", 0.85),
            )
        
        # Default: validate response_data against the model
        return self._model(**self._response_data)


class MockLLM:
    """Mock LLM that supports both ainvoke() and with_structured_output().

    Usage:
        llm = MockLLM({"key": "value"})
        response = await llm.ainvoke(messages)  # Returns MagicMock with .content
        structured = llm.with_structured_output(MyModel)  # Returns MockStructuredOutput
    """

    def __init__(self, response_data: dict) -> None:
        self._response_data = response_data
        self._last_messages: list | None = None
        self._bound_tools: list | None = None

    async def ainvoke(self, messages: list, **kwargs: Any) -> "MockResponse":
        """Simulate LLM invocation returning a response with .content."""
        self._last_messages = messages
        return MockResponse(json.dumps(self._response_data))

    def with_structured_output(self, model: type[T]) -> MockStructuredOutput:
        """Return a structured output wrapper that validates against the model."""
        return MockStructuredOutput(self._response_data, model)

    def bind_tools(self, tools: list) -> "MockLLM":
        """Return self (mock doesn't actually use tools, just stores them)."""
        self._bound_tools = tools
        return self


class MockResponse:
    """Mock LLM response with .content attribute."""

    def __init__(self, content: str) -> None:
        self.content = content


@fixture
def email_client():
    return EmailClient()


@fixture
def calendar_client():
    return CalendarClient()


@fixture
def short_term_memory():
    return InMemoryShortTermStore(ttl_seconds=3600)


@fixture
def approval_service():
    return ApprovalService()


@fixture
def email_service():
    return EmailService(email_client=EmailClient())
