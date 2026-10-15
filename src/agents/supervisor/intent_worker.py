"""Intent Worker - classifies the latest message as chitchat, question, or action.

Read-only classification. On failure it falls back to a question, so a broken
classifier never triggers a side effect.
"""

import time
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field

from src.agents.state import ITHelpdeskState
from src.agents.supervisor.prompts import INTENT_SYSTEM_PROMPT
from src.core.observability.logging import get_logger
from src.core.observability.metrics import INTENT_CLASSIFICATIONS

logger = get_logger(__name__)


class IntentResult(BaseModel):
    """Structured intent classification of the latest user message."""

    request_type: Literal["chitchat", "question", "action"] = Field(
        description=(
            "chitchat for greetings; question for IT information or help; "
            "action for a ticket, device/access request, or security incident"
        )
    )
    reasoning: str = Field(description="Brief explanation of the choice")


class IntentWorker:
    """Worker that classifies the latest user message as chitchat, question, or action."""

    def __init__(self, llm):
        self._structured_llm = llm.with_structured_output(IntentResult)

    async def invoke(self, state: ITHelpdeskState, config: RunnableConfig) -> dict:
        """Return the request_type, or an IT request with an error on failure."""
        query = state.get("user_query", "")
        messages = [
            SystemMessage(content=INTENT_SYSTEM_PROMPT),
            HumanMessage(content=f"User message: {query}"),
        ]
        started = time.perf_counter()
        try:
            result = await self._structured_llm.ainvoke(messages)
        except Exception as e:
            logger.error(
                "intent_failed",
                error=str(e),
                duration_ms=round((time.perf_counter() - started) * 1000),
            )
            return {
                "request_type": "question",
                "errors": [f"Intent classification failed: {e}"],
            }

        INTENT_CLASSIFICATIONS.labels(request_type=result.request_type).inc()
        logger.info(
            "intent_complete",
            request_type=result.request_type,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        return {"request_type": result.request_type}
