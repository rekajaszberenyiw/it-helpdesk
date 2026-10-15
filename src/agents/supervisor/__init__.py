"""Supervisor and Worker agents for the email processing workflow.

Implements the Supervisor pattern where:
- Supervisor (Orchestrator): LLM-based routing that decides which worker runs next
- Workers: Tool-using agents that perform specific tasks
- Human-in-the-loop: Approval gate before actions are executed

Prompts are loaded from YAML templates in src/agents/prompts/templates/.
"""

from src.agents.supervisor.compose_worker import ComposeWorker
from src.agents.supervisor.schedule_worker import ScheduleWorker
from src.agents.supervisor.summarize_worker import SummarizeWorker
from src.agents.supervisor.supervisor import SupervisorAgent
from src.agents.supervisor.triage_worker import TriageWorker

__all__ = [
    "SupervisorAgent",
    "TriageWorker",
    "ComposeWorker",
    "ScheduleWorker",
    "SummarizeWorker",
]