"""Summarize Worker - Summarizes email threads using tool calling.

Uses YAML prompt templates from src/agents/prompts/templates/.
"""

import time

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig

from src.agents.state import EmailAgentState
from src.agents.supervisor.prompts import SUMMARIZE_SYSTEM_PROMPT, SUMMARIZE_USER_PROMPT
from src.agents.utils import sanitize_user_input
from src.api.models.agent import AgentEvent
from src.api.models.email import EmailSummaryResponse
from src.core.observability.logging import get_logger

logger = get_logger(__name__)


class SummarizeWorker:
    """Worker agent that summarizes email threads using tool calling."""

    def __init__(self, llm, tools: list):
        self._llm = llm.bind_tools(tools)
        self._structured_llm = llm.with_structured_output(EmailSummaryResponse)
        self._tools = tools
        self._tools_by_name = {t.name: t for t in tools}

    async def invoke(self, state: EmailAgentState, config: RunnableConfig) -> dict:
        """Run the summarize worker.

        Args:
            state: Current workflow state
            config: Runnable config with LLM, tools, and dependencies

        Returns:
            Dict with summary and event
        """
        start_time = time.time()
        email = state.get("email")
        thread_emails = state.get("thread_emails", [])

        if not email:
            return {"errors": ["No email provided for summarization"]}

        # Format thread data for template
        all_messages = thread_emails if thread_emails else [email]
        messages_text = ""
        participants = set()
        for msg in all_messages:
            participants.add(
                f"{sanitize_user_input(msg.from_address.name)} "
                f"<{sanitize_user_input(msg.from_address.email)}>"
            )
            messages_text += (
                f"\n---\nFrom: {sanitize_user_input(msg.from_address.name)}\n"
                f"Date: {msg.timestamp.isoformat()}\n"
                f"{sanitize_user_input(msg.body)}\n"
            )

        # Render user prompt from YAML template
        user_prompt = SUMMARIZE_USER_PROMPT.format(
            subject=sanitize_user_input(email.subject),
            participants=", ".join(participants),
            messages_text=messages_text,
        )

        messages = [
            SystemMessage(content=SUMMARIZE_SYSTEM_PROMPT),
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

            summary = await self._structured_llm.ainvoke(messages)
            summary.thread_id = email.thread_id

            duration = time.time() - start_time
            event = AgentEvent(
                agent_name="summarize",
                event_type="summary_complete",
                message=f"Thread summarized: {len(all_messages)} messages",
                metadata={
                    "thread_id": email.thread_id,
                    "message_count": len(all_messages),
                    "duration_ms": int(duration * 1000),
                },
            )

            logger.info(
                "summarize_complete",
                thread_id=email.thread_id,
                message_count=len(all_messages),
            )

            return {
                "summary": summary,
                "events": [event],
                "current_node": "summarize",
            }

        except Exception as e:
            logger.error("summarize_failed", error=str(e))
            return {"errors": [f"Summarization failed: {e}"], "current_node": "summarize"}