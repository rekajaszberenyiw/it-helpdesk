"""Unit tests for agent node utilities and JSON parsing."""

import pytest

from src.agents.utils import parse_json_from_llm


class TestParseJsonFromLlm:
    """Test robust JSON parsing from LLM responses."""

    def test_plain_json(self):
        """Parse plain JSON."""
        content = '{"key": "value", "number": 42}'
        result = parse_json_from_llm(content)
        assert result == {"key": "value", "number": 42}

    def test_json_in_code_block(self):
        """Parse JSON wrapped in ```json ... ```."""
        content = "```json\n{\"key\": \"value\"}\n```"
        result = parse_json_from_llm(content)
        assert result == {"key": "value"}

    def test_json_in_code_block_without_lang(self):
        """Parse JSON wrapped in ``` ... ``` (no language tag)."""
        content = "```\n{\"key\": \"value\"}\n```"
        result = parse_json_from_llm(content)
        assert result == {"key": "value"}

    def test_json_with_surrounding_text(self):
        """Parse JSON with text before and after."""
        content = "Here is the result:\n{\"key\": \"value\"}\nHope this helps!"
        result = parse_json_from_llm(content)
        assert result == {"key": "value"}

    def test_json_with_trailing_comma(self):
        """Parse JSON with trailing commas (common LLM mistake)."""
        content = '{"key": "value", "list": [1, 2, 3,]}'
        result = parse_json_from_llm(content)
        assert result == {"key": "value", "list": [1, 2, 3]}

    def test_nested_json(self):
        """Parse nested JSON structures."""
        content = '{"outer": {"inner": {"deep": [1, 2, 3]}}}'
        result = parse_json_from_llm(content)
        assert result == {"outer": {"inner": {"deep": [1, 2, 3]}}}

    def test_empty_string_raises(self):
        """Empty content should raise ValueError."""
        with pytest.raises(ValueError, match="Empty or invalid content"):
            parse_json_from_llm("")

    def test_none_raises(self):
        """None content should raise ValueError."""
        with pytest.raises(ValueError, match="Empty or invalid content"):
            parse_json_from_llm(None)

    def test_invalid_json_raises(self):
        """Completely invalid JSON should raise ValueError."""
        content = "this is not json at all"
        with pytest.raises(ValueError, match="Failed to parse JSON"):
            parse_json_from_llm(content)

    def test_llm_typical_response(self):
        """Parse a typical LLM response with explanation and JSON."""
        content = (
            "Based on my analysis, here's the classification:\n\n"
            "```json\n"
            "{\n"
            '  "assigned_priority": "high",\n'
            '  "assigned_labels": ["action_required", "follow_up"],\n'
            '  "suggested_action": "Review and respond",\n'
            '  "reasoning": "Contains deadline and requires action"\n'
            "}\n"
            "```"
        )
        result = parse_json_from_llm(content)
        assert result["assigned_priority"] == "high"
        assert result["assigned_labels"] == ["action_required", "follow_up"]
        assert result["suggested_action"] == "Review and respond"
