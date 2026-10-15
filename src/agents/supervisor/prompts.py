"""Supervisor worker prompts — loaded from YAML templates."""

from src.agents.prompts.loader import get_prompt

# Supervisor
SUPERVISOR_SYSTEM_PROMPT = get_prompt("supervisor", "system")

# Triage worker
TRIAGE_SYSTEM_PROMPT = get_prompt("supervisor_triage", "system")
TRIAGE_USER_PROMPT = get_prompt("supervisor_triage", "user")

# Compose worker
COMPOSE_SYSTEM_PROMPT = get_prompt("supervisor_compose", "system")
COMPOSE_USER_PROMPT = get_prompt("supervisor_compose", "user")

# Schedule worker
SCHEDULE_SYSTEM_PROMPT = get_prompt("supervisor_schedule", "system")
SCHEDULE_USER_PROMPT = get_prompt("supervisor_schedule", "user")

# Summarize worker
SUMMARIZE_SYSTEM_PROMPT = get_prompt("supervisor_summarize", "system")
SUMMARIZE_USER_PROMPT = get_prompt("supervisor_summarize", "user")

__all__ = [
    "SUPERVISOR_SYSTEM_PROMPT",
    "TRIAGE_SYSTEM_PROMPT",
    "TRIAGE_USER_PROMPT",
    "COMPOSE_SYSTEM_PROMPT",
    "COMPOSE_USER_PROMPT",
    "SCHEDULE_SYSTEM_PROMPT",
    "SCHEDULE_USER_PROMPT",
    "SUMMARIZE_SYSTEM_PROMPT",
    "SUMMARIZE_USER_PROMPT",
]