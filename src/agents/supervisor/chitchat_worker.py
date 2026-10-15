"""Chitchat Worker - answers greetings and small talk without triage or RAG."""

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig

from src.agents.state import ITHelpdeskState
from src.agents.supervisor.prompts import CHITCHAT_SYSTEM_PROMPT
from src.core.observability.logging import get_logger

logger = get_logger(__name__)

CHITCHAT_FALLBACK_REPLY = "Hello! Describe your IT problem or question and I will help you."


class ChitchatWorker:
    """Worker that writes a short conversational reply for non-IT messages."""

    def __init__(self, llm):
        self._llm = llm

    async def invoke(self, state: ITHelpdeskState, config: RunnableConfig) -> dict:
        """Return the draft reply; on failure, a static reply plus an error."""
        query = state.get("user_query", "")
        messages = [
            SystemMessage(content=CHITCHAT_SYSTEM_PROMPT),
            HumanMessage(content=query),
        ]
        try:
            response = await self._llm.ainvoke(messages)
        except Exception as e:
            logger.error("chitchat_failed", error=str(e))
            return {
                "draft_response": CHITCHAT_FALLBACK_REPLY,
                "errors": [f"Chitchat reply failed: {e}"],
            }

        reply = str(response.content).strip() or CHITCHAT_FALLBACK_REPLY
        return {"draft_response": reply}
