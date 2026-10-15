"""Compose Worker - Drafts email replies using tool calling.

Uses YAML prompt templates from src/agents/prompts/templates/.
"""

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig

from src.agents.state import EmailAgentState
from src.agents.supervisor.prompts import COMPOSE_SYSTEM_PROMPT, COMPOSE_USER_PROMPT
from src.agents.utils import sanitize_user_input
from src.api.models.agent import AgentEvent
from src.api.models.approval import ActionType, PendingAction
from src.api.models.email import DraftReplyResponse
from src.core.observability.logging import get_logger
from src.core.user_context import resolve_user_id_from_config

logger = get_logger(__name__)


class ComposeWorker:
    """Worker agent that drafts email replies using tool calling."""

    def __init__(self, llm, tools: list):
        self._llm = llm.bind_tools(tools)
        self._structured_llm = llm.with_structured_output(DraftReplyResponse)
        self._tools = tools
        self._tools_by_name = {t.name: t for t in tools}

    async def invoke(self, state: EmailAgentState, config: RunnableConfig) -> dict:
        """Run the compose worker.

        Args:
            state: Current workflow state
            config: Runnable config with LLM, tools, and dependencies

        Returns:
            Dict with draft_reply and event
        """
        email = state.get("email")
        if not email:
            return {"errors": ["No email provided for composition"]}

        user_id = resolve_user_id_from_config(config)

        # Build thread context
        thread_emails = state.get("thread_emails", [])
        thread_context = ""
        if thread_emails:
            for msg in thread_emails:
                thread_context += (
                    f"From: {sanitize_user_input(msg.from_address.name)}\n"
                    f"{sanitize_user_input(msg.body)}\n---\n"
                )

        # Render user prompt from YAML template
        user_prompt = COMPOSE_USER_PROMPT.format(
            from_name=sanitize_user_input(email.from_address.name),
            from_email=sanitize_user_input(email.from_address.email),
            subject=sanitize_user_input(email.subject),
            body=sanitize_user_input(email.body),
            thread_context=thread_context or "No thread context available.",
            instructions=sanitize_user_input(
                state.get("user_instructions", "") or "Reply appropriately"
            ),
        )

        messages = [
            SystemMessage(content=COMPOSE_SYSTEM_PROMPT),
            HumanMessage(content=user_prompt),
        ]

        try:
            # Let the LLM use tools to gather context
            response = await self._llm.ainvoke(messages)

            if hasattr(response, "tool_calls") and response.tool_calls:
                # Add the AI message with tool calls
                messages.append(response)

                # Execute tools and add results as ToolMessage (required by LLM APIs)
                for call in response.tool_calls:
                    tool_name = call["name"]
                    tool_args = call.get("args", {})
                    tool_id = call["id"]

                    if tool_name in self._tools_by_name:
                        try:
                            result = await self._tools_by_name[tool_name].ainvoke(tool_args)
                        except Exception as e:
                            result = f"Tool {tool_name} failed: {e}"
                    else:
                        result = f"Tool {tool_name} not found"

                    messages.append(ToolMessage(content=str(result), tool_call_id=tool_id))

            draft = await self._structured_llm.ainvoke(messages)
            draft.email_id = email.id

            # Create a SEND_REPLY pending action so execute_node can send it
            reply_action = PendingAction(
                user_id=user_id,
                action_type=ActionType.SEND_REPLY,
                description=f"Reply to: {email.subject}",
                payload={
                    "email_id": email.id,
                    "body": draft.draft_body,
                },
                agent_reasoning=(
                    f"Draft composed with confidence {draft.confidence:.2f}. "
                    f"Subject: {draft.suggested_subject}."
                ),
                thread_id=config["configurable"].get("thread_id", ""),
            )

            logger.info(
                "compose_complete",
                email_id=email.id,
                thread_id=config["configurable"].get("thread_id", ""),
                user_id=user_id,
                confidence=draft.confidence,
            )

            event = AgentEvent(
                agent_name="compose",
                event_type="draft_composed",
                message=f"Draft reply composed (confidence: {draft.confidence:.2f})",
                metadata={
                    "email_id": email.id,
                    "confidence": draft.confidence,
                },
            )

            return {
                "draft_reply": draft,
                "pending_actions": [reply_action],
                "events": [event],
                "current_node": "compose",
            }

        except Exception as e:
            logger.error("compose_failed", email_id=email.id, error=str(e))
            return {"errors": [f"Compose failed: {e}"], "current_node": "compose"}