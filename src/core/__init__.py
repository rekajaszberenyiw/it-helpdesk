"""Core module: shared infrastructure for the IT helpdesk agent.

Contains configuration, dependencies, LLM factories, observability,
and prompt template loading — everything that's shared across layers.

Note: Avoid importing dependencies here to prevent circular imports.
Import directly from submodules instead.
"""

from src.core.config import get_settings

__all__ = ["get_settings"]
