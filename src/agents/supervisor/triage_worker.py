"""Triage Worker - Classifies emails using tool calling.

Uses YAML prompt templates from src/agents/prompts/templates/.
"""

import time

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig

from src.agents.state import EmailAgentState
from src.agents.supervisor.prompts import TRIAGE_SYSTEM_PROMPT, TRIAGE_USER_PROMPT
from src.agents.utils import sanitize_user_input
from src.api.models.agent import AgentEvent
from src.api.models.email import EmailTriageResult
from src.core.observability.logging import get_logger
from src.core.observability.metrics import EMAILS_PROCESSED
from src.core.user_context import resolve_user_id_from_config
from src.memory.models import OrganizationalFact

logger = get_logger(__name__)


class TriageWorker:
    """Worker agent that triages emails using tool calling."""

    def __init__(self, llm, tools: list):
        self._llm = llm.bind_tools(tools)
        self._structured_llm = llm.with_structured_output(EmailTriageResult)
        self._tools = tools
        self._tools_by_name = {t.name: t for t in tools}

    async def invoke(self, state: EmailAgentState, config: RunnableConfig) -> dict:
        """Run the triage worker.

        Args:
            state: Current workflow state
            config: Runnable config with LLM, tools, and dependencies

        Returns:
            Dict with triage_result and event
        """
        start_time = time.time()
        email = state["email"]
        if not email:
            return {"errors": ["No email provided for triage"]}

        user_id = resolve_user_id_from_config(config)

        # Render user prompt from YAML template
        user_prompt = TRIAGE_USER_PROMPT.format(
            from_name=sanitize_user_input(email.from_address.name),
            from_email=sanitize_user_input(email.from_address.email),
            to_addresses=", ".join(
                sanitize_user_input(a.email) for a in email.to_addresses
            ),
            subject=sanitize_user_input(email.subject),
            body=sanitize_user_input(email.body),
            memory_context=state.get("memory_context", "None"),
        )

        messages = [
            SystemMessage(content=TRIAGE_SYSTEM_PROMPT),
            HumanMessage(content=user_prompt),
        ]

        try:
            # Let the LLM use tools to gather context
            response = await self._llm.ainvoke(messages)

            # Extract tool calls and execute them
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

                # Get structured output from the LLM
                triage_result = await self._structured_llm.ainvoke(messages)
            else:
                # No tool calls, just get structured output
                triage_result = await self._structured_llm.ainvoke(messages)

            # Ensure email_id is set
            triage_result.email_id = email.id

            EMAILS_PROCESSED.labels(
                action="triaged", priority=triage_result.assigned_priority
            ).inc()

            duration = time.time() - start_time
            event = AgentEvent(
                agent_name="triage",
                event_type="classification_complete",
                message=f"Email classified as {triage_result.assigned_priority} priority",
                metadata={
                    "email_id": email.id,
                    "priority": triage_result.assigned_priority,
                    "labels": [lab.value for lab in triage_result.assigned_labels],
                    "duration_ms": int(duration * 1000),
                },
            )

            # Store triage reasoning as organizational fact for future reference
            long_term_memory = config["configurable"].get("long_term_memory")
            if long_term_memory and triage_result.reasoning:
                try:
                    await long_term_memory.store_fact(
                        user_id=user_id,
                        fact=OrganizationalFact(
                            fact=f"{email.subject}: {triage_result.reasoning}",
                            source=f"triage:{email.id}",
                            confidence=0.8,
                        ),
                    )
                except Exception as e:
                    logger.warning("fact_store_failed", error=str(e))

            logger.info(
                "triage_complete",
                email_id=email.id,
                thread_id=config["configurable"].get("thread_id", ""),
                user_id=user_id,
                priority=triage_result.assigned_priority,
                labels=triage_result.assigned_labels,
            )

            return {
                "triage_result": triage_result,
                "events": [event],
                "current_node": "triage",
            }

        except Exception as e:
            logger.error(
                "triage_failed",
                email_id=email.id,
                thread_id=config["configurable"].get("thread_id", ""),
                user_id=user_id,
                error=str(e),
            )
            return {"errors": [f"Triage failed: {e}"], "current_node": "triage"}