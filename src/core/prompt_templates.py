"""Prompt templates: loads individual YAML prompt templates with explicit variables.

Each prompt is stored in a YAML file under `agents/prompts/templates/`.

Format:
  template: |
    Your prompt template here with {variables}
  variables:
    - var1
    - var2
"""

from pathlib import Path

import yaml

# Templates are stored with the agent domain code.
_TEMPLATES_DIR = Path(__file__).parent.parent / "agents" / "prompts" / "templates"

_cache: dict[str, dict] | None = None


def _load() -> dict[str, dict]:
    """Load all prompt templates from individual YAML files."""
    global _cache
    if _cache is None:
        _cache = {}
        for yaml_file in _TEMPLATES_DIR.glob("*.yaml"):
            name = yaml_file.stem  # e.g. "triage_system"
            with yaml_file.open(encoding="utf-8") as f:
                _cache[name] = yaml.safe_load(f)
    return _cache


def get_prompt(agent: str, role: str) -> str:
    """Get a prompt template by agent name and role (system/user).

    Example: get_prompt("supervisor_triage", "system") loads the triage system prompt.
    """
    prompts = _load()
    key = f"{agent}_{role}"
    if key not in prompts:
        raise ValueError(f"Prompt template not found: {key}")
    entry = prompts[key]
    template = entry.get("template", "")
    if not isinstance(template, str):
        raise ValueError(f"Prompt {key} template is not a string")
    return template


def get_prompt_variables(agent: str, role: str) -> list[str]:
    """Get the list of declared variables for a prompt template.

    Example: get_prompt_variables("supervisor_triage", "user") returns declared variables.
    """
    prompts = _load()
    key = f"{agent}_{role}"
    if key not in prompts:
        raise ValueError(f"Prompt template not found: {key}")
    return prompts[key].get("variables", [])


def render_prompt(agent: str, role: str, **kwargs: str) -> str:
    """Get a prompt template and render it with variables.

    Validates that all declared variables are provided.

    Example: render_prompt("triage", "user", from_name="Alice", body="Hello", ...)
    """
    template = get_prompt(agent, role)
    declared_vars = get_prompt_variables(agent, role)

    # Validate: all declared variables must be provided
    missing = set(declared_vars) - set(kwargs.keys())
    if missing:
        raise ValueError(
            f"Prompt {agent}.{role} is missing required variables: {missing}"
        )

    return template.format(**kwargs)
