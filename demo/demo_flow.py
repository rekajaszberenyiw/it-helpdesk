"""End-to-end demo script showcasing the email agent workflow.

This script demonstrates the complete Human-in-the-Loop (HiTL) pipeline:

  1. Fetch inbox emails (from mock seed data)
  2. Process an email through the supervisor-based LangGraph workflow:
     - Context Check (loads long-term memory from ChromaDB)
     - Supervisor (LLM decides next worker)
     - Triage (classifies priority + labels)
     - Summarize (summarizes the thread)
     - Compose (drafts a reply + creates SEND_REPLY action)
     - Human Approval (pauses via LangGraph interrupt())
  3. Resume the workflow after human approval (via API or direct call)
  4. Execute approved actions (send email, schedule follow-ups)

Architecture:
  - MCP servers expose external tools (Email, Calendar)
  - Internal tools (Memory, Tasks) are Python functions
  - Supervisor pattern: LLM routes to workers dynamically
  - Human-in-the-Loop: LangGraph interrupt() + ApprovalService
  - Checkpoint separation: Logical Thread ID (RAG) vs Checkpoint Run ID (workflow state)

Usage:
  # Run inside Docker container:
  docker exec -it email-agent-email-agent-1 python -m demo.demo_flow

  # Or run locally (requires Docker services running):
  python -m demo.demo_flow
"""

import asyncio
import sys
from datetime import UTC, datetime
from typing import Any

import httpx

# Fix Windows console encoding for emoji output
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

from src.api.models.email import (
    DraftReplyResponse,
    Email,
    EmailAddress,
    EmailLabel,
    EmailPriority,
    EmailTriageResult,
    EmailSummaryResponse,
)
from src.core.config import get_settings
from src.core.dependencies import get_container, init_container
from src.core.observability.logging import get_logger, setup_logging
from src.tools.email_client import EmailClient

logger = get_logger(__name__)


# =============================================================================
# Demo Helpers
# =============================================================================

def print_section(title: str, emoji: str = "📌") -> None:
    """Print a formatted section header."""
    print(f"\n{emoji} {title}")
    print("-" * 60)


def print_subsection(title: str) -> None:
    """Print a formatted subsection header."""
    print(f"\n  {title}")
    print(f"  {'~' * 40}")


# =============================================================================
# Demo Mock LLM (for offline testing without real LLM)
# =============================================================================

class DemoMockLLM:
    """Mock LLM that returns deterministic responses for demo purposes.
    
    This allows the demo to run without requiring an API key or network access.
    The mock LLM simulates realistic responses for triage, summarize, and compose.
    """

    def __init__(self) -> None:
        self._call_count = 0

    async def ainvoke(self, messages: list[Any], **kwargs: Any) -> Any:
        """Mock LLM invocation that returns tool calls or structured output."""
        self._call_count += 1
        
        # Simulate tool calls for triage (fetch inbox, search contacts)
        if self._call_count == 1:
            response = type('Response', (), {})()
            response.tool_calls = [
                {"name": "fetch_inbox", "args": {"limit": 5}, "id": "call_1"},
                {"name": "search_contacts", "args": {"query": "Alice"}, "id": "call_2"},
            ]
            return response
        
        # For structured output calls, return empty (the structured LLM handles it)
        return type('Response', (), {'tool_calls': []})()

    def bind_tools(self, tools: list) -> "DemoMockLLM":
        """Bind tools to the mock LLM (no-op for mock)."""
        return self

    def with_structured_output(self, model: type) -> "DemoStructuredOutput":
        """Return a structured output wrapper."""
        return DemoStructuredOutput(model)


class DemoStructuredOutput:
    """Mock structured output that returns realistic demo data."""

    _TRIAGE_RESULT = EmailTriageResult(
        email_id="demo-email-001",
        assigned_priority=EmailPriority.HIGH,
        assigned_labels=[EmailLabel.ACTION_REQUIRED, EmailLabel.FOLLOW_UP],
        suggested_action="Review Q3 budget proposal and provide feedback by Friday",
        reasoning="Email contains a deadline and requires explicit action. High priority due to board meeting dependency.",
    )

    _SUMMARY_RESULT = EmailSummaryResponse(
        thread_id="demo-thread-001",
        summary="Alice shared Q3 budget proposal requiring review by Friday for board meeting. Bob flagged concerns about travel budget cuts.",
        key_points=[
            "Marketing budget increased 15%",
            "Engineering headcount +3",
            "Travel budget reduced 20%",
            "Bob concerned about August client visits",
        ],
        action_items=[
            "Review Q3 budget proposal",
            "Provide feedback by Friday",
            "Address Bob's travel budget concern",
        ],
        participants=["Alice Chen", "Bob Martinez"],
    )

    _DRAFT_RESULT = DraftReplyResponse(
        email_id="demo-email-001",
        draft_body=(
            "Hi Alice,\n\n"
            "Thank you for sharing the Q3 budget proposal. I've reviewed the key "
            "changes and have a few thoughts:\n\n"
            "1. The marketing budget increase is well-justified given our Q2 results.\n"
            "2. I agree with Bob's concern about the travel budget - we should carve "
            "out an exception for the planned August client visits.\n"
            "3. The engineering headcount addition aligns with our roadmap.\n\n"
            "Can we schedule a quick sync tomorrow to finalize before sending to the board?\n\n"
            "Best regards"
        ),
        suggested_subject="Re: Q3 Budget Review - Action Needed",
        confidence=0.85,
    )

    def __init__(self, model: type) -> None:
        self._model = model

    async def ainvoke(self, messages: list[Any], **kwargs: Any) -> Any:
        """Return the appropriate mock result based on the model type."""
        if self._model == EmailTriageResult:
            return self._TRIAGE_RESULT
        elif self._model == EmailSummaryResponse:
            return self._SUMMARY_RESULT
        elif self._model == DraftReplyResponse:
            return self._DRAFT_RESULT
        else:
            raise ValueError(f"Unknown model type: {self._model}")


# =============================================================================
# Demo Main Flow
# =============================================================================

async def run_demo():
    """Run the complete email agent demo flow."""
    
    setup_logging()
    
    print("=" * 70)
    print("  EMAIL AGENT - End-to-End Demo")
    print("  Human-in-the-Loop Pipeline with Supervisor Pattern")
    print("=" * 70)

    # ------------------------------------------------------------------
    # Step 0: Initialize services
    # ------------------------------------------------------------------
    print_section("Step 0: Initializing Services", "⚙️")
    
    settings = get_settings()
    print(f"  LLM Provider: {settings.llm_provider}")
    print(f"  Environment: {settings.env}")
    
    # Try to use the real container (if running inside Docker)
    try:
        container = get_container()
        print("  ✅ Using running application container")
        use_container = True
    except RuntimeError:
        # Running standalone - initialize manually
        print("  ℹ️  Running standalone (outside Docker)")
        container = init_container()
        await container.initialize_persistent_stores()
        use_container = False

    email_client = container.email_client
    calendar_client = container.calendar_client
    approval_service = container.approval_service
    memory_client = container.memory_client

    # Choose LLM: mock for standalone, real for Docker
    if use_container:
        llm = container.get_llm()
        print("  ✅ Using real LLM from container")
    else:
        llm = DemoMockLLM()
        print("  ✅ Using mock LLM (no API key needed)")

    # ------------------------------------------------------------------
    # Step 1: Fetch inbox
    # ------------------------------------------------------------------
    print_section("Step 1: Fetching Inbox", "📨")
    
    inbox = await email_client.fetch_inbox(limit=5)
    print(f"  Found {len(inbox)} emails:")
    for email in inbox:
        priority_marker = "🔴" if email.labels else "⚪"
        print(f"  {priority_marker} [{email.id}] {email.from_address.name}: {email.subject}")

    # Pick the first email for the demo
    demo_email = inbox[0] if inbox else None
    if not demo_email:
        print("  ❌ No emails in inbox. Creating a demo email...")
        demo_email = Email(
            id="demo-email-001",
            thread_id="demo-thread-001",
            user_id="demo-user",
            from_address=EmailAddress(name="Alice Chen", email="alice@company.com"),
            to_addresses=[EmailAddress(name="Me", email="me@company.com")],
            subject="Q3 Budget Review - Action Needed",
            body="Hi,\n\nCan we schedule a budget review for next week? I need to present the Q3 numbers to the board on Friday.\n\nKey changes:\n- Marketing budget increased 15%\n- Engineering headcount +3\n- Travel budget reduced 20%\n\nPlease review and let me know your thoughts.\n\nThanks,\nAlice",
            timestamp=datetime.now(UTC),
            labels=[],
        )

    print(f"\n  📧 Processing: '{demo_email.subject}' from {demo_email.from_address.name}")

    # ------------------------------------------------------------------
    # Step 2: Process through supervisor workflow (via HTTP API)
    # ------------------------------------------------------------------
    print_section("Step 2: Processing through Supervisor Workflow", "🔄")
    print("  Flow: context_check → supervisor → triage → summarize → compose → human_approval")
    print("  (Using HTTP API — same as manual curl testing)")

    # Run the workflow via HTTP API (same as manual testing)
    print("\n  ⏳ Sending email to API for processing...")

    async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=10.0)) as client:
        # Step 2: Process email via API
        response = await client.post(
            "http://localhost:8000/api/v1/emails/process",
            json={"email": demo_email.model_dump(mode="json")},
            headers={"X-User-ID": "demo-user"},
        )

        if response.status_code != 200:
            print(f"  ❌ API error: {response.status_code} - {response.text}")
            return

        workflow_status = response.json()
        print(f"  ✅ Workflow submitted: {workflow_status.get('workflow_id', 'unknown')}")
        print(f"  Status: {workflow_status.get('status', 'unknown')}")

        # Step 3: Check for pending approvals (HiTL)
        print_section("Step 3: Checking for Pending Approvals (Human-in-the-Loop)", "👤")

        approvals_response = await client.get(
            "http://localhost:8000/api/v1/approvals/pending",
            headers={"X-User-ID": "demo-user"},
        )

        pending_actions = approvals_response.json()

        if not pending_actions:
            print("  ℹ️  No pending approvals (workflow completed without HiTL)")
            print("  (The LLM decided no human approval was needed for this email)")
        else:
            print(f"  ⏸️  Workflow PAUSED — {len(pending_actions)} action(s) awaiting approval:")
            for action in pending_actions:
                print(f"  📋 [{action['id'][:8]}...] {action['action_type']}: {action['description']}")
                print(f"     Reasoning: {action.get('agent_reasoning', '')[:80]}...")
                if action.get('payload'):
                    print(f"     Payload keys: {', '.join(action['payload'].keys())}")

            # Step 4: Approve via API (simulating human decision)
            print_section("Step 4: Approving Actions (Human Decision)", "✅")
            print("  🤔 Simulating human decision: APPROVE with modifications")

            # Pick first action to approve
            action_id = pending_actions[0]["id"]

            approve_response = await client.post(
                "http://localhost:8000/api/v1/approvals/decide",
                json={
                    "action_id": action_id,
                    "status": "approved",
                    "feedback": "Looks good, send it.",
                    "modifications": {},
                    "resume_workflow": True,
                },
                headers={"X-User-ID": "demo-user"},
            )

            approve_result = approve_response.json()
            print(f"  ✅ Approval submitted: {approve_result.get('message', 'unknown')}")
            print(f"  Executed: {approve_result.get('executed', False)}")

            # Step 5: Wait for workflow to complete after resume
            print_section("Step 5: Waiting for Workflow Completion", "⏳")
            print("  The workflow resumed and is executing approved actions...")
            await asyncio.sleep(5)  # Give workflow time to complete

            # Check pending approvals again (should be empty now)
            final_approvals = await client.get(
                "http://localhost:8000/api/v1/approvals/pending",
                headers={"X-User-ID": "demo-user"},
            )
            remaining = final_approvals.json()
            if remaining:
                print(f"  ℹ️  {len(remaining)} action(s) still pending")
            else:
                print("  ✅ All actions processed")

    # ------------------------------------------------------------------
    # Step 6: Check logs for workflow details
    # ------------------------------------------------------------------
    print_section("Step 6: Workflow Logs (Observability)", "📋")
    print("  Check Docker logs for detailed workflow execution:")
    print("    docker-compose logs -f email-agent | grep 'triage\\|supervisor\\|human_approval'")
    print()
    print("  Or check Grafana dashboard:")
    print("    http://localhost:3000 (admin/admin) → 'Email Agent Dashboard'")

    # ------------------------------------------------------------------
    # Summary
    # ------------------------------------------------------------------
    print("\n" + "=" * 70)
    print("  Demo Complete!")
    print("=" * 70)
    print("\n  Pipeline executed (via HTTP API):")
    print("    POST /emails/process → workflow starts")
    print("    GET /approvals/pending → check for HiTL pause")
    print("    POST /approvals/decide → approve + resume workflow")
    print()
    print("  This is the EXACT same flow as manual API testing:")
    print("    1. curl -X POST http://localhost:8000/api/v1/emails/process")
    print("    2. curl http://localhost:8000/api/v1/approvals/pending")
    print("    3. curl -X POST http://localhost:8000/api/v1/approvals/decide")
    print("\n  Key concepts demonstrated:")
    print("    • Supervisor pattern (LLM routes to workers)")
    print("    • MCP tools (Email, Calendar) + Internal tools (Memory, Tasks)")
    print("    • Human-in-the-Loop (LangGraph interrupt + ApprovalService)")
    print("    • Checkpoint separation (Logical Thread ID vs Checkpoint Run ID)")
    print("    • Real LLM inference (Ollama in Docker, OpenAI with API key)")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(run_demo())
