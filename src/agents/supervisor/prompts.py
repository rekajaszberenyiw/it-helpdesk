"""Supervisor worker prompts — loaded from YAML templates.

IT Helpdesk & Security Agent prompt definitions.
"""

from src.agents.prompts.loader import get_prompt

# Intent classifier (chitchat vs IT request)
INTENT_SYSTEM_PROMPT = get_prompt("supervisor_intent", "system")

# Chitchat reply
CHITCHAT_SYSTEM_PROMPT = get_prompt("supervisor_chitchat", "system")

# Triage worker
TRIAGE_SYSTEM_PROMPT = get_prompt("supervisor_triage", "system")

# Action composer
COMPOSE_SYSTEM_PROMPT = get_prompt("supervisor_compose", "system")

__all__ = [
    "INTENT_SYSTEM_PROMPT",
    "CHITCHAT_SYSTEM_PROMPT",
    "TRIAGE_SYSTEM_PROMPT",
    "COMPOSE_SYSTEM_PROMPT",
]