"""Token-aware context window management.

Monitors token usage and automatically summarizes history when the context
window approaches capacity, preventing overflow and controlling costs.
"""

import tiktoken
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    convert_to_openai_messages,
)

from src.core.config import get_settings
from src.core.observability.logging import get_logger

logger = get_logger(__name__)

# Default tokenizer for GPT models
_tokenizer = tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    """Count tokens in a text string."""
    return len(_tokenizer.encode(text))


def count_messages_tokens(messages: list[BaseMessage]) -> int:
    """Count total tokens in a list of messages."""
    openai_msgs = convert_to_openai_messages(messages)
    text = "\n".join(str(m.get("content", "")) for m in openai_msgs)
    return count_tokens(text)


def prune_history(messages: list[BaseMessage]) -> list[BaseMessage]:
    """Prune tool call messages from history (keep system, human, AI without tool calls)."""
    pruned = []
    for m in messages:
        if isinstance(m, (SystemMessage, HumanMessage)):
            pruned.append(m)
        elif isinstance(m, AIMessage):
            tool_calls = getattr(m, "tool_calls", None)
            if not tool_calls:
                pruned.append(m)
    return pruned


def calculate_context_usage_ratio(
    messages: list[BaseMessage],
    context_window: int | None = None,
) -> float:
    """Calculate the ratio of used context window."""
    settings = get_settings()
    window = context_window or settings.context_window_tokens
    pruned = prune_history(messages)
    tokens = count_messages_tokens(pruned)
    return min(tokens / window, 1.0)


def should_summarize(messages: list[BaseMessage], threshold: float | None = None) -> bool:
    """Check if history should be summarized based on token usage."""
    settings = get_settings()
    thresh = threshold or settings.context_summary_threshold
    ratio = calculate_context_usage_ratio(messages)
    if ratio > thresh:
        logger.info("context_window_threshold_exceeded", ratio=round(ratio, 2), threshold=thresh)
        return True
    return False


async def summarize_history(
    messages: list[BaseMessage],
    llm,
    keep_n: int | None = None,
) -> list[BaseMessage]:
    """Summarize old messages and rebuild the conversation history.

    Keeps the last N messages and summarizes the rest into a single summary message.
    """
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

    from src.agents.utils import invoke_with_retry

    settings = get_settings()
    n = keep_n or settings.context_summary_keep_messages

    # Find system prompt
    system_msg = next((m for m in messages if isinstance(m, SystemMessage)), None)

    # Filter user/AI messages
    user_ai_msgs = [m for m in messages if isinstance(m, (HumanMessage, AIMessage))]

    if len(user_ai_msgs) <= n:
        return messages  # Nothing to summarize

    # Keep last N, summarize the rest
    kept_msgs = user_ai_msgs[-n:]
    summarize_msgs = user_ai_msgs[:-n]

    history_text = "\n\n".join(str(m.content) for m in summarize_msgs)

    # Generate summary
    summary_prompt = f"""Summarize the following conversation history concisely.
Focus on key decisions, action items, and important context.

{history_text}

Summary:"""

    summary_response = await invoke_with_retry(
        llm,
        [HumanMessage(content=summary_prompt)],
        "context_summarizer",
    )

    # Rebuild: system + summary + kept messages
    new_messages = []
    if system_msg:
        new_messages.append(system_msg)
    new_messages.append(HumanMessage(content=f"[Conversation summary]: {summary_response.content}"))
    new_messages.extend(kept_msgs)

    logger.info(
        "history_summarized",
        original_count=len(messages),
        new_count=len(new_messages),
        kept_count=n,
    )

    return new_messages
