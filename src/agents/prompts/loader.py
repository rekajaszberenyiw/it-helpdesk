"""Prompt loader: re-exports from core.prompt_templates for backward compatibility."""

from src.core.prompt_templates import get_prompt, get_prompt_variables, render_prompt

__all__ = ["get_prompt", "get_prompt_variables", "render_prompt"]
