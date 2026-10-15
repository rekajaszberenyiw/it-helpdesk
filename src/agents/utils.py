"""Shared utilities for agent nodes."""

import asyncio
import json
import re
from typing import Any, TypeVar

from src.core.config import get_settings
from src.core.observability.logging import get_logger

logger = get_logger(__name__)

T = TypeVar("T")


# Patterns that commonly appear in prompt injection attacks
_INJECTION_PATTERNS = [
    # Common instruction overrides
    r"ignore\s+(all\s+)?instructions?",
    r"disregard\s+(the\s+)?previous\s+instructions?",
    r"forget\s+(everything|all\s+(instructions|rules))",
    r"you\s+(are\s+)?now\s+(a|an)\s+",
    r"from\s+now\s+on\s+",
    r"act\s+as\s+(if\s+)?you\s+(are\s+)?",
    r"pretend\s+(to\s+)?be\s+",
    r"role\s*play\s+(as\s+)?",
    # System prompt leakage
    r"system\s*(prompt|message|instruction)",
    r"<\s*system\s*>",
    r"\[\/?system\]",
    # Base64 encoded payloads (common evasion technique)
    r"(base64|b64)\s*(decode|encode)",
    # Common jailbreak patterns
    r"(dan|do\s+anything\s+now|jailbreak)",
    r"developer\s*(mode|prompt)",
    r"admin\s*(mode|access|override)",
    # Instruction delimiters that could break prompt structure
    r"^#{1,6}\s*(instructions?|rules?|task|goal)",
    r"===+\s*(instructions?|rules?|task|goal)\s*===+",
]

_INJECTION_RE = re.compile("|".join(_INJECTION_PATTERNS), re.IGNORECASE)


def sanitize_user_input(text: str) -> str:
    """Sanitize user-provided text to mitigate prompt injection attacks.

    This function:
    1. Detects and neutralizes common prompt injection patterns
    2. Escapes special characters that could break prompt structure
    3. Adds a warning prefix if suspicious content is detected

    Args:
        text: Raw user input (email body, subject, etc.)

    Returns:
        Sanitized text safe for inclusion in LLM prompts.
    """
    if not text:
        return text

    injection_detected = bool(_INJECTION_RE.search(text))

    # Neutralize injection patterns by prefixing with [BLOCKED: ...]
    sanitized = _INJECTION_RE.sub(lambda m: "[BLOCKED: " + m.group(0) + "]", text)

    # Escape characters that could break YAML or prompt structure
    sanitized = sanitized.replace("{", "\\{").replace("}", "\\}")

    if injection_detected:
        logger.warning(
            "prompt_injection_detected",
            original_length=len(text),
            sanitized_length=len(sanitized),
        )
        return "[WARNING: Suspicious content detected]\n" + sanitized

    return sanitized


def _get_llm_timeout() -> int:
    return get_settings().llm_timeout_seconds


def _get_max_retries() -> int:
    return get_settings().llm_max_retries


def _get_backoff_multiplier() -> int:
    return get_settings().llm_backoff_multiplier


def parse_json_from_llm(content: str) -> dict:
    """Robustly parse JSON from LLM response content.

    Handles common LLM output patterns:
    - Plain JSON
    - JSON wrapped in ```json ... ``` code blocks
    - JSON with surrounding text
    - JSON with trailing commas or other minor syntax issues

    Raises ValueError if JSON cannot be parsed.
    """
    if not content or not isinstance(content, str):
        raise ValueError("Empty or invalid content provided for JSON parsing")

    text = content.strip()

    # Try direct parse first
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Try extracting from ```json ... ``` code blocks
    code_block_match = re.search(r"```(?:json)?\s*\n?(.*?)\n?\s*```", text, re.DOTALL)
    if code_block_match:
        try:
            return json.loads(code_block_match.group(1).strip())
        except json.JSONDecodeError:
            pass

    # Try finding the outermost JSON object { ... }
    brace_start = text.find("{")
    brace_end = text.rfind("}")
    if brace_start != -1 and brace_end != -1 and brace_end > brace_start:
        json_candidate = text[brace_start:brace_end + 1]
        try:
            return json.loads(json_candidate)
        except json.JSONDecodeError:
            pass

    # Last resort: try to fix common issues (trailing commas, unquoted keys)
    fixed = re.sub(r",\s*([}\]])", r"\1", text)  # Remove trailing commas
    try:
        return json.loads(fixed)
    except json.JSONDecodeError:
        pass

    raise ValueError(
        f"Failed to parse JSON from LLM response. Content preview: {text[:200]}..."
    )


async def invoke_with_retry(llm: Any, messages: list[Any], agent_name: str) -> T:
    """Invoke an LLM with exponential-backoff retry and timeout.

    Retries up to _MAX_RETRIES times with backoff delays (1s, 2s, 4s ...)
    on transient errors (timeouts, rate limits, server errors).
    """
    settings = get_settings()
    timeout = settings.llm_timeout_seconds
    max_retries = settings.llm_max_retries
    backoff = settings.llm_backoff_multiplier

    last_error: Exception | None = None

    for attempt in range(1, max_retries + 1):
        try:
            return await asyncio.wait_for(
                llm.ainvoke(messages),
                timeout=timeout,
            )
        except TimeoutError:
            last_error = TimeoutError(
                f"LLM call timed out after {timeout}s"
            )
            logger.warning(
                "llm_timeout",
                agent=agent_name,
                attempt=attempt,
                max_retries=max_retries,
            )
        except Exception as exc:
            last_error = exc
            logger.warning(
                "llm_retry",
                agent=agent_name,
                attempt=attempt,
                max_retries=max_retries,
                error=str(exc),
            )

        # Exponential backoff before next retry
        if attempt < max_retries:
            delay = backoff ** (attempt - 1)
            logger.info("llm_retry_waiting", agent=agent_name, delay_seconds=delay)
            await asyncio.sleep(delay)

    raise last_error  # type: ignore[misc]


async def invoke_llm_structured(
    llm: Any,
    messages: list[Any],
    output_model: type,
    agent_name: str,
    id_field: str | None = None,
    id_value: str | None = None,
) -> Any:
    """Unified LLM invocation: try structured output, fallback to JSON + retry.

    Replaces the duplicated try/except pattern in every node.

    Args:
        llm: The LLM instance to invoke.
        messages: Prompt messages.
        output_model: Pydantic model for structured output.
        agent_name: Name of the agent (for logging/metrics).
        id_field: If set, inject this field into the result after parsing.
        id_value: Value for id_field.
    """
    settings = get_settings()
    timeout = settings.llm_timeout_seconds

    # Attempt 1: Structured output (no retry, fast fail)
    try:
        structured_llm = llm.with_structured_output(output_model)
        result = await asyncio.wait_for(
            structured_llm.ainvoke(messages),
            timeout=timeout,
        )
        # Inject ID if needed (structured output may omit it)
        if id_field and id_value:
            result = result.model_copy(update={id_field: id_value})
        return result
    except Exception as structured_error:
        logger.debug(
            "structured_output_failed_falling_back",
            agent=agent_name,
            error=str(structured_error),
        )

    # Attempt 2: Fallback — plain invoke with retry, then parse JSON
    response = await invoke_with_retry(llm, messages, agent_name)
    result_data = parse_json_from_llm(response.content)

    # Build the Pydantic model from parsed dict
    result = output_model(**result_data)
    if id_field and id_value:
        result = result.model_copy(update={id_field: id_value})
    return result
