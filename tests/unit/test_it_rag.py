"""Unit tests for the IT RAG subgraph and KnowledgeBaseRetriever.

Tests cover:
- KnowledgeBaseRetriever empty-collection and error behaviour
- KnowledgeBaseDocument serialization and citation
- RAG subgraph state
- Query rewriter node (with and without LLM)
- Retriever node (injected retriever)
- Synthesize answer node (with and without LLM)
- Full subgraph invocation
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from langgraph.graph import StateGraph

from src.agents.subgraphs.it_rag import (
    RAGState,
    _build_citation,
    _calculate_confidence,
    build_it_rag_subgraph,
    it_rag_subgraph,
    query_rewriter_node,
    retriever_node,
    synthesize_answer_node,
)
from src.agents.subgraphs.knowledge_base import (
    KnowledgeBaseDocument,
    KnowledgeBaseRetriever,
)

# ---------------------------------------------------------------------------
# KnowledgeBaseDocument Tests
# ---------------------------------------------------------------------------

class TestKnowledgeBaseDocument:
    """Tests for KnowledgeBaseDocument serialization and citation."""

    def test_to_dict(self):
        doc = KnowledgeBaseDocument(
            content="Test content",
            source="Test.pdf",
            title="Test Title",
            page=5,
            section="Test Section",
            score=0.95,
            doc_id="doc-123",
        )
        d = doc.to_dict()
        assert d["content"] == "Test content"
        assert d["source"] == "Test.pdf"
        assert d["title"] == "Test Title"
        assert d["page"] == 5
        assert d["section"] == "Test Section"
        assert d["score"] == 0.95
        assert d["doc_id"] == "doc-123"

    def test_citation_with_all_fields(self):
        doc = KnowledgeBaseDocument(
            content="...",
            source="Szabalyzat.pdf",
            title="IT Szabályzat",
            page=12,
            section="Jelszó Szabályok",
            score=0.9,
        )
        citation = doc.citation()
        assert citation == "[IT Szabályzat - Jelszó Szabályok - 12. oldal]"

    def test_citation_with_title_only(self):
        doc = KnowledgeBaseDocument(
            content="...",
            source="Szabalyzat.pdf",
            title="IT Szabályzat",
            score=0.9,
        )
        citation = doc.citation()
        assert citation == "[IT Szabályzat]"

    def test_citation_fallback_to_source(self):
        doc = KnowledgeBaseDocument(
            content="...",
            source="Szabalyzat.pdf",
            score=0.9,
        )
        citation = doc.citation()
        assert citation == "[Szabalyzat.pdf]"


# ---------------------------------------------------------------------------
# KnowledgeBaseRetriever Tests
# ---------------------------------------------------------------------------

class TestKnowledgeBaseRetriever:
    """Tests for KnowledgeBaseRetriever.search without a real ChromaDB."""

    @pytest.mark.asyncio
    async def test_empty_collection_returns_no_results(self):
        retriever = KnowledgeBaseRetriever()
        collection = MagicMock()
        collection.count.return_value = 0
        retriever._ensure_collection = MagicMock(return_value=collection)

        results = await retriever.search("password reset", top_k=3)

        assert results == []
        collection.query.assert_not_called()

    @pytest.mark.asyncio
    async def test_search_error_is_reraised(self):
        retriever = KnowledgeBaseRetriever()
        retriever._ensure_collection = MagicMock(side_effect=RuntimeError("chroma down"))

        with pytest.raises(RuntimeError, match="chroma down"):
            await retriever.search("password reset", top_k=3)


# ---------------------------------------------------------------------------
# RAGState Tests
# ---------------------------------------------------------------------------

class TestRAGState:
    """Tests for RAGState defaults and structure."""

    def test_default_state(self):
        # LangGraph compiled graphs use dict-based state, so we test the class fields directly
        assert hasattr(RAGState, "user_query")
        assert hasattr(RAGState, "rewritten_query")
        assert hasattr(RAGState, "rag_context")
        assert hasattr(RAGState, "rag_answer")
        assert hasattr(RAGState, "confidence_score")

    def test_state_with_values(self):
        # Test that RAGState has all expected fields with correct defaults
        # LangGraph uses dict-based state, so we verify the class schema
        
        # Check all expected fields exist
        expected_fields = {
            "user_query", "rewritten_query", "rag_context", 
            "rag_answer", "confidence_score"
        }
        # Get fields from the class (LangGraph StateGraph uses TypedDict or Pydantic)
        if hasattr(RAGState, "__annotations__"):
            actual_fields = set(RAGState.__annotations__.keys())
        elif hasattr(RAGState, "model_fields"):
            actual_fields = set(RAGState.model_fields.keys())
        else:
            # For LangGraph MessagesState subclasses, check __required_keys__ or similar
            actual_fields = set(dir(RAGState)) - set(dir(object))
        
        assert expected_fields.issubset(actual_fields), \
            f"Missing fields: {expected_fields - actual_fields}"


# ---------------------------------------------------------------------------
# Query Rewriter Node Tests
# ---------------------------------------------------------------------------

class TestQueryRewriterNode:
    """Tests for query_rewriter_node."""

    @pytest.mark.asyncio
    async def test_without_llm_fallback(self):
        """Without LLM, should return original query."""
        state = RAGState(messages=[], user_query="Nem megy a VPN")
        config = {"configurable": {}}  # No LLM
        result = await query_rewriter_node(state, config)
        assert result["rewritten_query"] == "Nem megy a VPN"

    @pytest.mark.asyncio
    async def test_with_mock_llm(self):
        """With mock LLM, should return rewritten query."""
        mock_result = MagicMock()
        mock_result.rewritten_query = "VPN connectivity troubleshooting"
        mock_result.language = "hu"

        mock_structured = MagicMock()
        mock_structured.ainvoke = AsyncMock(return_value=mock_result)
        mock_llm = MagicMock()
        mock_llm.with_structured_output = MagicMock(return_value=mock_structured)

        state = {"user_query": "Nem megy a VPN", "messages": []}
        config = {"configurable": {"llm": mock_llm}}
        result = await query_rewriter_node(state, config)
        assert result["rewritten_query"] == "VPN connectivity troubleshooting"

    @pytest.mark.asyncio
    async def test_llm_timeout_falls_back(self, monkeypatch):
        """A stalled LLM call is capped and the original query is used."""
        import src.agents.subgraphs.it_rag as it_rag_module

        monkeypatch.setattr(
            it_rag_module, "get_settings", lambda: MagicMock(llm_timeout_seconds=0.01)
        )

        async def _stalled(_messages):
            await asyncio.sleep(10)

        mock_structured = MagicMock()
        mock_structured.ainvoke = _stalled
        mock_llm = MagicMock()
        mock_llm.with_structured_output = MagicMock(return_value=mock_structured)

        state = {"user_query": "Nem megy a VPN", "messages": []}
        config = {"configurable": {"llm": mock_llm}}
        result = await query_rewriter_node(state, config)
        assert result["rewritten_query"] == "Nem megy a VPN"

    @pytest.mark.asyncio
    async def test_llm_failure_fallback(self):
        """If LLM fails, should fall back to original query."""
        mock_structured = MagicMock()
        mock_structured.ainvoke = AsyncMock(side_effect=Exception("LLM error"))
        mock_llm = MagicMock()
        mock_llm.with_structured_output = MagicMock(return_value=mock_structured)

        state = {"user_query": "Nem megy a VPN", "messages": []}
        config = {"configurable": {"llm": mock_llm}}
        result = await query_rewriter_node(state, config)
        assert result["rewritten_query"] == "Nem megy a VPN"


# ---------------------------------------------------------------------------
# Retriever Node Tests
# ---------------------------------------------------------------------------

class TestRetrieverNode:
    """Tests for retriever_node."""

    @pytest.mark.asyncio
    async def test_empty_retrieval_gives_empty_context(self):
        """An empty knowledge base must not fabricate context."""
        mock_retriever = MagicMock()
        mock_retriever.search = AsyncMock(return_value=[])
        state = RAGState(messages=[], rewritten_query="password reset Active Directory")
        config = {"configurable": {"kb_retriever": mock_retriever}}
        result = await retriever_node(state, config)
        assert result["rag_context"] == []

    @pytest.mark.asyncio
    async def test_search_error_gives_empty_context(self):
        """A failing search is logged and yields no context instead of a mock answer."""
        mock_retriever = MagicMock()
        mock_retriever.search = AsyncMock(side_effect=RuntimeError("chroma down"))
        state = RAGState(messages=[], rewritten_query="password reset Active Directory")
        config = {"configurable": {"kb_retriever": mock_retriever}}
        result = await retriever_node(state, config)
        assert result["rag_context"] == []

    @pytest.mark.asyncio
    async def test_with_custom_retriever(self):
        """With custom retriever from config, should use it."""
        mock_retriever = MagicMock()
        mock_doc = KnowledgeBaseDocument(
            content="Custom doc content",
            source="Custom.pdf",
            title="Custom Title",
            page=1,
            score=0.99,
        )
        mock_retriever.search = AsyncMock(return_value=[mock_doc])

        state = RAGState(
            messages=[],
            rewritten_query="test query",
        )
        config = {"configurable": {"kb_retriever": mock_retriever}}
        result = await retriever_node(state, config)
        assert len(result["rag_context"]) == 1
        assert result["rag_context"][0]["content"] == "Custom doc content"
        assert result["rag_context"][0]["score"] == 0.99

    @pytest.mark.asyncio
    async def test_empty_query_returns_empty_context(self):
        """Empty query should return empty context."""
        state = RAGState(
            messages=[],
            rewritten_query="",
        )
        config = {"configurable": {}}
        result = await retriever_node(state, config)
        assert result["rag_context"] == []


# ---------------------------------------------------------------------------
# Synthesize Answer Node Tests
# ---------------------------------------------------------------------------

class TestSynthesizeAnswerNode:
    """Tests for synthesize_answer_node."""

    @pytest.mark.asyncio
    async def test_no_context_returns_fallback_message(self):
        """Without context, should return a fallback message."""
        state = RAGState(
            messages=[],
            user_query="Nem megy a VPN",
            rag_context=[],
        )
        config = {"configurable": {}}
        result = await synthesize_answer_node(state, config)
        assert "rag_answer" in result
        assert result["confidence_score"] == 0.0
        # Should mention Service Desk or knowledge base
        assert (
            "Service Desk" in result["rag_answer"]
            or "tudásbázis" in result["rag_answer"].lower()
        )

    @pytest.mark.asyncio
    async def test_with_context_no_llm(self):
        """With context but no LLM, should concatenate with citations."""
        state = RAGState(
            messages=[],
            user_query="Nem megy a VPN",
            rag_context=[
                {
                    "source": "VPN_Guide.pdf",
                    "title": "VPN Útmutató",
                    "section": "Kapcsolati problémák",
                    "page": 8,
                    "content": "Ellenőrizze a Split Tunneling beállítást.",
                    "score": 0.9,
                }
            ],
        )
        config = {"configurable": {}}  # No LLM
        result = await synthesize_answer_node(state, config)
        assert "rag_answer" in result
        assert "VPN Útmutató" in result["rag_answer"]
        assert "Split Tunneling" in result["rag_answer"]
        assert result["confidence_score"] > 0.0

    @pytest.mark.asyncio
    async def test_with_mock_llm_structured_output(self):
        """With mock LLM, should use structured output."""
        mock_result = MagicMock()
        mock_result.answer = (
            "A VPN kapcsolathoz ellenőrizze a Split Tunneling beállítást "
            "[VPN Útmutató - Kapcsolati problémák - 8. oldal]."
        )
        mock_result.confidence = 0.92
        mock_result.has_sufficient_context = True

        mock_structured = MagicMock()
        mock_structured.ainvoke = AsyncMock(return_value=mock_result)
        mock_llm = MagicMock()
        mock_llm.with_structured_output = MagicMock(return_value=mock_structured)

        state = {
            "user_query": "Nem megy a VPN",
            "messages": [],
            "rag_context": [
                {
                    "source": "VPN_Guide.pdf",
                    "title": "VPN Útmutató",
                    "section": "Kapcsolati problémák",
                    "page": 8,
                    "content": "Ellenőrizze a Split Tunneling beállítást.",
                    "score": 0.9,
                }
            ],
        }
        config = {"configurable": {"llm": mock_llm}}
        result = await synthesize_answer_node(state, config)
        assert "rag_answer" in result
        assert result["confidence_score"] == 0.92


# ---------------------------------------------------------------------------
# Helper Function Tests
# ---------------------------------------------------------------------------

class TestHelperFunctions:
    """Tests for _build_citation and _calculate_confidence."""

    def test_build_citation_full(self):
        doc = {
            "title": "IT Szabályzat",
            "section": "Jelszó",
            "page": 12,
            "source": "IT.pdf",
        }
        citation = _build_citation(doc)
        assert citation == "IT Szabályzat - Jelszó - 12. oldal"

    def test_build_citation_title_only(self):
        doc = {"title": "IT Szabályzat", "source": "IT.pdf"}
        citation = _build_citation(doc)
        assert citation == "IT Szabályzat"

    def test_build_citation_source_fallback(self):
        doc = {"source": "IT.pdf"}
        citation = _build_citation(doc)
        assert citation == "IT.pdf"

    def test_build_citation_unknown_source(self):
        doc = {}
        citation = _build_citation(doc)
        assert citation == "Ismeretlen forrás"

    def test_calculate_confidence_average(self):
        context = [
            {"score": 0.9},
            {"score": 0.8},
            {"score": 0.7},
        ]
        confidence = _calculate_confidence(context)
        assert confidence == pytest.approx(0.8, abs=0.01)

    def test_calculate_confidence_empty(self):
        confidence = _calculate_confidence([])
        assert confidence == 0.0

    def test_calculate_confidence_single(self):
        context = [{"score": 0.95}]
        confidence = _calculate_confidence(context)
        assert confidence == 0.95


# ---------------------------------------------------------------------------
# Full Subgraph Tests
# ---------------------------------------------------------------------------

class TestBuildITRAGSubgraph:
    """Tests for the subgraph builder and compiled graph."""

    def test_build_returns_state_graph(self):
        graph = build_it_rag_subgraph()
        assert isinstance(graph, StateGraph)

    def test_compiled_graph_exists(self):
        assert it_rag_subgraph is not None

    @pytest.mark.asyncio
    async def test_full_subgraph_invocation_no_llm(self):
        """Full subgraph runs without an LLM when the retriever returns documents."""
        doc = KnowledgeBaseDocument(
            content="Jelszó-visszaállítás: a mycompany.com/password-reset oldalon.",
            source="IT_Szabalyzat.pdf",
            title="Jelszó Szabályzat",
            score=0.9,
        )
        fake_retriever = MagicMock()
        fake_retriever.search = AsyncMock(return_value=[doc])
        input_state = {
            "messages": [],
            "user_query": "Nem tudok belépni a gépembe",
        }
        config = {"configurable": {"kb_retriever": fake_retriever}}
        result = await it_rag_subgraph.ainvoke(input_state, config=config)
        assert "rewritten_query" in result
        assert "rag_context" in result
        assert "rag_answer" in result
        assert "confidence_score" in result
        assert len(result["rag_context"]) > 0
        assert result["rag_answer"] is not None
        assert len(result["rag_answer"]) > 0

    @pytest.mark.asyncio
    async def test_full_subgraph_empty_query(self):
        """Test subgraph with empty query."""
        input_state = {
            "messages": [],
            "user_query": "",
        }
        result = await it_rag_subgraph.ainvoke(input_state)
        assert result["rewritten_query"] == ""
        # Empty query should yield no results
        assert result["rag_context"] == []
        # Should return fallback message
        assert result["rag_answer"] is not None