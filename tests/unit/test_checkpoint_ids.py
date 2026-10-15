"""Unit tests for checkpoint ID architecture.

Tests the separation between Logical Thread ID (for RAG/memory) and 
Checkpoint Run ID (unique per workflow execution) to prevent state 
restoration bugs when processing multiple emails on the same thread.
"""


from datetime import UTC, datetime

from src.api.models.email import Email, EmailAddress
from src.core.dependencies import build_checkpoint_run_id, resolve_workflow_thread_id
from src.core.user_context import build_user_scoped_thread_id


def _make_test_email(thread_id: str = "thread-001") -> Email:
    return Email(
        id="test-001",
        thread_id=thread_id,
        from_address=EmailAddress(name="Test Sender", email="sender@test.com"),
        to_addresses=[EmailAddress(name="User", email="user@company.com")],
        subject="Test Email",
        body="Test body",
        timestamp=datetime.now(UTC),
    )


class TestLogicalThreadId:
    """Test Logical Thread ID construction for RAG/memory grouping."""

    def test_build_user_scoped_thread_id(self):
        """User-scoped thread ID should combine user and thread."""
        result = build_user_scoped_thread_id("thread-001", user_id="user-123")
        assert result == "user-123:thread-001"

    def test_resolve_workflow_thread_id_prefers_override(self):
        """Should use override thread_id when provided (takes precedence over email thread)."""
        email = _make_test_email(thread_id="thread-from-email")
        result = resolve_workflow_thread_id(email, user_id="user-123", thread_id="thread-override")
        # thread_id parameter takes precedence
        assert result == "user-123:thread-override"

    def test_resolve_workflow_thread_id_uses_email_thread_when_no_override(self):
        """Should use email's thread_id when no override is provided."""
        email = _make_test_email(thread_id="thread-from-email")
        result = resolve_workflow_thread_id(email, user_id="user-123")
        assert result == "user-123:thread-from-email"

    def test_same_thread_same_logical_id(self):
        """Emails on the same thread should have the same logical ID."""
        email1 = _make_test_email(thread_id="shared-thread")
        email2 = _make_test_email(thread_id="shared-thread")

        logical1 = resolve_workflow_thread_id(email1, user_id="user-123")
        logical2 = resolve_workflow_thread_id(email2, user_id="user-123")

        assert logical1 == logical2 == "user-123:shared-thread"

    def test_different_users_different_logical_ids(self):
        """Same thread, different users should have different logical IDs."""
        email = _make_test_email(thread_id="shared-thread")

        logical_a = resolve_workflow_thread_id(email, user_id="user-a")
        logical_b = resolve_workflow_thread_id(email, user_id="user-b")

        assert logical_a == "user-a:shared-thread"
        assert logical_b == "user-b:shared-thread"
        assert logical_a != logical_b


class TestCheckpointRunId:
    """Test Checkpoint Run ID generation for unique workflow executions."""

    def test_build_checkpoint_run_id_is_unique(self):
        """Each checkpoint run ID should be unique."""
        logical_id = "user-123:thread-001"

        run_id_1 = build_checkpoint_run_id(logical_id)
        run_id_2 = build_checkpoint_run_id(logical_id)

        # Should be different even for the same logical thread
        assert run_id_1 != run_id_2

    def test_build_checkpoint_run_id_format(self):
        """Checkpoint run ID should have the correct format (thread_id:uuid_short)."""
        logical_id = "user-123:thread-001"
        run_id = build_checkpoint_run_id(logical_id)

        # Should contain the logical ID prefix
        assert run_id.startswith(logical_id + ":")
        # Should have 8-char hex suffix
        suffix = run_id.split(":")[-1]
        assert len(suffix) == 8
        assert all(c in "0123456789abcdef" for c in suffix)

    def test_same_logical_id_different_run_ids(self):
        """Same logical thread ID should produce different checkpoint run IDs."""
        logical_id = "user-123:thread-001"

        # Simulate processing 5 emails on the same thread
        run_ids = [build_checkpoint_run_id(logical_id) for _ in range(5)]

        # All should be unique
        assert len(set(run_ids)) == 5

    def test_different_logical_ids_can_have_same_run_id_format(self):
        """Different logical IDs should produce valid run IDs."""
        logical_a = "user-a:thread-001"
        logical_b = "user-b:thread-002"

        run_a = build_checkpoint_run_id(logical_a)
        run_b = build_checkpoint_run_id(logical_b)

        # Both should start with their logical ID
        assert run_a.startswith(logical_a + ":")
        assert run_b.startswith(logical_b + ":")


class TestCheckpointIdSeparation:
    """Test the complete checkpoint ID separation architecture."""

    def test_processing_multiple_emails_on_same_thread(self):
        """
        Critical test: Processing email B on the same thread as email A
        should NOT restore email A's workflow state.
        """
        email_a = _make_test_email(thread_id="shared-thread")
        email_b = _make_test_email(thread_id="shared-thread")

        # Email A processing
        logical_a = resolve_workflow_thread_id(email_a, user_id="user-123")
        checkpoint_run_a = build_checkpoint_run_id(logical_a)

        # Email B processing (same thread, different execution)
        logical_b = resolve_workflow_thread_id(email_b, user_id="user-123")
        checkpoint_run_b = build_checkpoint_run_id(logical_b)

        # Logical IDs should be the same (for RAG/memory grouping)
        assert logical_a == logical_b == "user-123:shared-thread"

        # Checkpoint run IDs should be different (to prevent state restoration)
        assert checkpoint_run_a != checkpoint_run_b

    def test_user_isolation_with_checkpoint_ids(self):
        """Different users should have completely isolated checkpoint IDs."""
        email = _make_test_email(thread_id="shared-thread")

        # User A
        logical_a = resolve_workflow_thread_id(email, user_id="user-a")
        checkpoint_a = build_checkpoint_run_id(logical_a)

        # User B
        logical_b = resolve_workflow_thread_id(email, user_id="user-b")
        checkpoint_b = build_checkpoint_run_id(logical_b)

        # Both logical and checkpoint IDs should be different
        assert logical_a != logical_b
        assert checkpoint_a != checkpoint_b


class TestWorkflowConfigIntegration:
    """Test that workflow config uses correct checkpoint IDs."""

    def test_checkpoint_run_id_differs_from_logical_thread_id(self):
        """Checkpoint run ID should always differ from logical thread ID."""
        logical_thread_id = "user-123:thread-001"
        run_id = build_checkpoint_run_id(logical_thread_id)

        # Run ID should contain logical ID but be different (has suffix)
        assert run_id != logical_thread_id
        assert run_id.startswith(logical_thread_id + ":")