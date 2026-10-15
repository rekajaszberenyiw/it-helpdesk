"""Tests for the chat model provider selection."""

import pytest
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI

from src.core.config import Settings
from src.core.llms import factory


def _patch_settings(monkeypatch, **overrides) -> None:
    settings = Settings(**overrides)
    monkeypatch.setattr(factory, "get_settings", lambda: settings)


def test_default_provider_is_ollama(monkeypatch):
    _patch_settings(monkeypatch, llm_provider="ollama", ollama_model="llama3.2")

    llm = factory.create_agent_llm()

    assert isinstance(llm, ChatOllama)
    assert llm.model == "llama3.2:latest"


def test_openai_compatible_requires_key_and_model(monkeypatch):
    _patch_settings(monkeypatch, llm_provider="openai_compatible", openai_compatible_api_key="")

    with pytest.raises(ValueError, match="OPENAI_COMPATIBLE_API_KEY"):
        factory.create_agent_llm()


def test_openai_compatible_builds_chat_openai(monkeypatch):
    _patch_settings(
        monkeypatch,
        llm_provider="openai_compatible",
        openai_compatible_base_url="https://example.test/v1",
        openai_compatible_api_key="test-key",
        openai_compatible_model="test-model",
    )

    llm = factory.create_agent_llm()

    assert isinstance(llm, ChatOpenAI)
    assert llm.model_name == "test-model"
    assert llm.openai_api_base == "https://example.test/v1"


def test_unknown_provider_is_rejected(monkeypatch):
    _patch_settings(monkeypatch, llm_provider="nope")

    with pytest.raises(ValueError, match="Unsupported LLM_PROVIDER"):
        factory.create_agent_llm()
