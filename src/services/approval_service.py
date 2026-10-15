"""Approval service managing the human-in-the-loop workflow."""

import asyncio
from datetime import UTC, datetime, timedelta

from src.api.models.approval import (
    ActionType,
    ApprovalDecision,
    ApprovalResponse,
    ApprovalStatus,
    PendingAction,
)
from src.core.config import get_settings
from src.core.observability.logging import get_logger
from src.core.observability.metrics import PENDING_APPROVALS
from src.core.user_context import resolve_user_id
from src.memory.long_term import LongTermMemoryStore
from src.memory.models import UserPreference
from src.store.persistent import ApprovalStore

logger = get_logger(__name__)


class ApprovalService:
    """Manages pending actions requiring human approval before execution.

    Captures human feedback to improve future agent behavior via long-term memory.
    Uses ApprovalStore for persistence so pending actions survive restarts.
    """

    def __init__(
        self,
        long_term_memory: LongTermMemoryStore | None = None,
        approval_store: ApprovalStore | None = None,
    ) -> None:
        self._pending: dict[str, PendingAction] = {}
        self._memory = long_term_memory
        self._store = approval_store
        self._lock = asyncio.Lock()

    async def submit_for_approval(
        self,
        action_type: ActionType,
        description: str,
        payload: dict,
        reasoning: str = "",
        thread_id: str = "",
        user_id: str = "",
        action_id: str = "",
    ) -> PendingAction:
        settings = get_settings()
        expires_at = datetime.now(UTC) + timedelta(minutes=settings.approval_timeout_minutes)
        resolved_user_id = resolve_user_id(user_id)

        action = PendingAction(
            id=action_id or PendingAction.model_fields["id"].default_factory(),
            user_id=resolved_user_id,
            action_type=action_type,
            description=description,
            payload=payload,
            agent_reasoning=reasoning,
            thread_id=thread_id,
            expires_at=expires_at,
        )
        self._pending[action.id] = action
        # Persist to store if available
        if self._store:
            await self._store.save(action.id, action.model_dump(mode="json"))
        PENDING_APPROVALS.set(len(self._pending))
        logger.info(
            "action_submitted_for_approval",
            action_id=action.id,
            action_type=action_type,
        )
        return action

    async def get_pending_actions(self, user_id: str | None = None) -> list[PendingAction]:
        # Load from store if available and cache is empty
        if self._store and not self._pending:
            await self._load_from_store(user_id=user_id)
        
        now = datetime.now(UTC)
        resolved_user_id = resolve_user_id(user_id)
        pending = []
        for action in self._pending.values():
            # Skip expired actions — auto-reject them
            if action.status == ApprovalStatus.PENDING and action.expires_at and now > action.expires_at:
                action.status = ApprovalStatus.REJECTED
                logger.warning(
                    "action_expired_auto_rejected",
                    action_id=action.id,
                    expired_at=action.expires_at.isoformat(),
                )
                # Update persistent store
                if self._store:
                    await self._store.save(action.id, action.model_dump(mode="json"))
                continue
            if action.status == ApprovalStatus.PENDING and action.user_id == resolved_user_id:
                pending.append(action)
        return pending

    async def get_action(self, action_id: str, user_id: str | None = None) -> PendingAction | None:
        action = self._pending.get(action_id)
        if action is None and self._store:
            # Try loading from store
            data = await self._store.load(action_id)
            if data:
                action = PendingAction(**data)
                self._pending[action_id] = action
        if action and user_id is not None and action.user_id != resolve_user_id(user_id):
            return None
        return action

    async def _load_from_store(self, user_id: str | None = None) -> None:
        """Load all pending actions from the persistent store."""
        if not self._store:
            return
        try:
            pending_data = await self._store.get_pending(user_id=user_id)
            for data in pending_data:
                action = PendingAction(**data)
                self._pending[action.id] = action
            logger.info("approval_actions_loaded_from_store", count=len(pending_data))
        except Exception as e:
            logger.warning("failed_to_load_approval_actions_from_store", error=str(e))

    async def decide(self, decision: ApprovalDecision) -> ApprovalResponse:
        action = await self.get_action(decision.action_id)
        if not action:
            return ApprovalResponse(
                action_id=decision.action_id,
                status=ApprovalStatus.REJECTED,
                executed=False,
                message="Action not found",
            )

        action.status = decision.status
        if decision.status == ApprovalStatus.MODIFIED:
            action.payload.update(decision.modifications)

        # Update persistent store
        if self._store:
            await self._store.save(action.id, action.model_dump(mode="json"))
        PENDING_APPROVALS.set(len([a for a in self._pending.values() if a.status == ApprovalStatus.PENDING]))

        # Learn from human feedback
        await self._learn_from_feedback(decision)

        if decision.status == ApprovalStatus.APPROVED:
            logger.info("action_approved", action_id=action.id)
            return ApprovalResponse(
                action_id=action.id,
                status=ApprovalStatus.APPROVED,
                executed=True,
                message="Action approved and queued for execution",
            )
        elif decision.status == ApprovalStatus.MODIFIED:
            logger.info("action_modified", action_id=action.id)
            return ApprovalResponse(
                action_id=action.id,
                status=ApprovalStatus.MODIFIED,
                executed=True,
                message="Action modified and queued for execution",
            )
        else:
            logger.info("action_rejected", action_id=action.id, feedback=decision.feedback)
            return ApprovalResponse(
                action_id=action.id,
                status=ApprovalStatus.REJECTED,
                executed=False,
                message=f"Action rejected: {decision.feedback}",
            )

    async def _learn_from_feedback(self, decision: ApprovalDecision) -> None:
        """Store human feedback in long-term memory for future learning.

        Uses categorical keys (by action type) so feedback can be retrieved
        and aggregated by category, not by unique action ID.
        """
        if not self._memory or not decision.feedback:
            return

        try:
            # Use action type as category for meaningful retrieval
            action = self._pending.get(decision.action_id)
            category = action.action_type if action else "general"

            await self._memory.store_preference(
                user_id=action.user_id if action else resolve_user_id(),
                preference=UserPreference(
                    key=f"feedback_{category}",
                    value=decision.feedback,
                    category=category,
                ),
            )
            logger.info("feedback_stored", action_id=decision.action_id, category=category)
        except Exception:
            logger.warning("feedback_store_failed", action_id=decision.action_id)
