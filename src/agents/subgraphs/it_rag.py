"""Modular IT RAG (Retrieval-Augmented Generation) Subgraph.

A standalone, isolated StateGraph that is invoked from the main workflow
but does NOT count toward the 3-5 node limit of the parent graph.

Flow:
    [Input: user_query from main graph]
              │
              ▼
    ┌──────────────────────────┐
    │ 1. query_rewriter_node   │ ──> Reformulates IT question into technical keywords
    └──────────────────────────┘
              │
              ▼
    ┌──────────────────────────┐
    │ 2. retriever_node        │ ──> Semantic search in ChromaDB policy chunks
    └──────────────────────────┘
              │
              ▼
    ┌──────────────────────────┐
    │ 3. synthesize_answer_node│ ──> Generates cited answers from retrieved policy chunks
    └──────────────────────────┘
              │
              ▼
    [Output: rag_answer + rag_context returned to main graph]

Design principles:
- Fully modular: testable in isolation (pytest tests/unit/test_it_rag.py)
- Uses KnowledgeBaseRetriever for ChromaDB access
- Strict citation guardrails: every claim must have a source
- Confidence scoring: self-evaluates how relevant the retrieved material was
"""

import asyncio
import json
import time
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, MessagesState, StateGraph
from pydantic import BaseModel, Field

from src.agents.prompts.loader import render_prompt
from src.agents.subgraphs.knowledge_base import KnowledgeBaseDocument, KnowledgeBaseRetriever
from src.agents.subgraphs.prompts import (
    RAG_MULTI_QUERY_SYSTEM_PROMPT,
    RAG_QUERY_REWRITER_SYSTEM_PROMPT,
    RAG_SYNTHESIZE_SYSTEM_PROMPT,
)
from src.core.config import get_settings
from src.core.observability.logging import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# RAG Subgraph State
# ---------------------------------------------------------------------------

class RAGState(MessagesState):
    """Minimal, self-contained state for the IT RAG subgraph.

    This state is isolated from the main ITHelpdeskState — only the
    relevant fields are passed in and out.
    """

    # --- Input from parent graph ---
    user_query: str = ""

    # --- Intermediate ---
    rewritten_query: str = ""

    # --- Retrieved context ---
    rag_context: list[dict[str, Any]] = Field(default_factory=list)

    # --- Output ---
    rag_answer: str | None = None

    # --- Quality metric ---
    confidence_score: float = 0.0


# ---------------------------------------------------------------------------
# Structured output models
# ---------------------------------------------------------------------------

class QueryRewriteResult(BaseModel):
    """Structured output from the query rewriter LLM."""
    rewritten_query: str = Field(
        description="Concise, keyword-rich search query using IT technical terminology"
    )
    language: str = Field(
        description="Detected language of the original query (hu, en, etc.)"
    )


class SynthesisResult(BaseModel):
    """Structured output from the synthesizer LLM."""
    answer: str = Field(
        description="The final answer with inline citations"
    )
    confidence: float = Field(
        ge=0.0, le=1.0,
        description="How confident the answer is based on the retrieved context (0.0-1.0)"
    )
    has_sufficient_context: bool = Field(
        description="Whether the retrieved documents contain enough information to answer"
    )


# ---------------------------------------------------------------------------
# Node 1: Query Rewriter
# ---------------------------------------------------------------------------

async def query_rewriter_node(state: RAGState, config: RunnableConfig) -> dict:
    """Reformulate the user's IT question into an optimized search query.

    Why: Users often ask in casual/everyday language ("nem tudok belépni",
    "elromlott a gépem"). This node translates to IT technical keywords
    suitable for vector search (e.g., "Active Directory Account Lockout
    Password Reset").

    Fallback: If the LLM is unavailable, keeps the original query.
    """
    llm = config["configurable"].get("llm")
    query = state.get("user_query", "")
    logger.info("rag_query_rewrite_started", original_query=query)

    if llm is not None:
        structured_llm = llm.with_structured_output(QueryRewriteResult)
        try:
            user_prompt = render_prompt(
                "rag_query_rewriter", "user", user_query=query
            )
            result = await _invoke_logged("query_rewrite", structured_llm, [
                SystemMessage(content=RAG_QUERY_REWRITER_SYSTEM_PROMPT),
                HumanMessage(content=user_prompt),
            ])
            rewritten = result.rewritten_query
            logger.info(
                "query_rewritten",
                original_query=query,
                rewritten_query=rewritten,
                language=result.language,
            )
        except Exception as e:
            logger.warning("query_rewrite_failed_using_original", error=str(e))
            rewritten = query
    else:
        # Fallback: use original query
        rewritten = query
        logger.info("rag_query_rewrite_skipped", reason="LLM unavailable", query=query)

    return {"rewritten_query": rewritten}


# ---------------------------------------------------------------------------
# Node 2: Retriever (ChromaDB)
# ---------------------------------------------------------------------------

async def retriever_node(state: RAGState, config: RunnableConfig) -> dict:
    """Retrieve relevant document chunks from the IT knowledge base.

    Uses multi-query retrieval: generates 2 alternative phrasings of the
    rewritten query, searches ChromaDB for each, and merges deduplicates
    the results. This significantly improves recall for IT queries where
    the user's wording may differ from the policy document terminology.

    Metadata extracted per chunk:
        - source: document name
        - title: section/chapter title
        - page: page number
        - score: similarity score
    """
    rewritten = state.get("rewritten_query", "")

    # Empty query guard
    if not rewritten or not rewritten.strip():
        return {"rag_context": []}

    llm = config["configurable"].get("llm")

    # Generate alternative queries if LLM is available
    queries = [rewritten]
    if llm is not None:
        try:
            alt_prompt = render_prompt(
                "rag_multi_query", "user", rewritten_query=rewritten
            )
            alt_response = await _invoke_logged("multi_query", llm, [
                SystemMessage(content=RAG_MULTI_QUERY_SYSTEM_PROMPT),
                HumanMessage(content=alt_prompt),
            ])
            alt_text = alt_response.content.strip()
            if alt_text.startswith("["):
                alt_queries = json.loads(alt_text)
                if isinstance(alt_queries, list):
                    queries.extend([q for q in alt_queries[:2] if isinstance(q, str)])
        except Exception as e:
            logger.warning("rag_multi_query_generation_failed", error=str(e))

    logger.info(
        "rag_search_queries_ready",
        rewritten_query=rewritten,
        queries=queries,
    )

    # Get retriever from config, or create a default one
    retriever: KnowledgeBaseRetriever | None = config["configurable"].get(
        "kb_retriever"
    )

    if retriever is None:
        retriever = KnowledgeBaseRetriever()

    # Search for each query and merge results
    all_documents: list[KnowledgeBaseDocument] = []
    seen_ids: set[str] = set()

    for i, query in enumerate(queries):
        try:
            logger.info("rag_search_started", query_index=i, query=query, top_k=4)
            search_started = time.perf_counter()
            docs = await retriever.search(query=query, top_k=4)
            logger.info(
                "rag_search_results",
                query_index=i,
                query=query,
                result_count=len(docs),
                duration_ms=_elapsed_ms(search_started),
                results=[doc.to_dict() for doc in docs],
            )
            for doc in docs:
                if doc.doc_id not in seen_ids:
                    seen_ids.add(doc.doc_id)
                    all_documents.append(doc)
        except Exception:
            logger.exception(
                "rag_search_failed",
                query_index=i,
                query=query,
            )

    # Sort by score descending
    all_documents.sort(key=lambda d: d.score, reverse=True)

    # Convert to dicts for state (keep top 8 after dedup)
    rag_context = [doc.to_dict() for doc in all_documents[:8]]

    logger.info(
        "retriever_done",
        queries_used=len(queries),
        docs_found=len(rag_context),
        top_score=rag_context[0]["score"] if rag_context else 0.0,
        documents=rag_context,
    )

    return {"rag_context": rag_context}


# ---------------------------------------------------------------------------
# Node 3: Synthesizer (Answer Generation with Citations)
# ---------------------------------------------------------------------------

async def synthesize_answer_node(state: RAGState, config: RunnableConfig) -> dict:
    """Synthesize a cited answer from the retrieved documents.

    Why: Generates the final user-facing answer with exact source citations.

    Strict Prompt Guardrail:
        "Answer ONLY from the provided IT context! Append the source
         [Document Title - Section - Page] after every claim.
         If the context does not contain the answer, explicitly state:
         'The provided IT policy does not contain information about this.'"
    """
    llm = config["configurable"].get("llm")
    context = state.get("rag_context", [])
    query = state.get("user_query", "")

    logger.info("rag_synthesis_started", query=query, documents=context)

    # --- No context found ---
    if not context:
        logger.warning("rag_synthesis_no_context", query=query)
        return {
            "rag_answer": (
                "A tudásbázisban nem találtam releváns információt ehhez a kérdéshez. "
                "Kérlek, fordulj a Service Deskhöz a 4356-os belső számon."
            ),
            "confidence_score": 0.0,
        }

    # Build context string with citations
    context_parts = []
    for i, doc in enumerate(context, 1):
        citation = _build_citation(doc)
        context_parts.append(
            f"[D{i}] {citation}:\n{doc['content']}"
        )
    context_text = "\n\n".join(context_parts)

    if llm is not None:
        structured_llm = llm.with_structured_output(SynthesisResult)
        try:
            synth_prompt = render_prompt(
                "rag_synthesize", "user",
                context_text=context_text,
                user_query=query,
            )
            result = await _invoke_logged("synthesis", structured_llm, [
                SystemMessage(content=RAG_SYNTHESIZE_SYSTEM_PROMPT),
                HumanMessage(content=synth_prompt),
            ])
            answer = result.answer
            confidence = result.confidence
            logger.info(
                "rag_structured_synthesis_response",
                answer=answer,
                confidence=confidence,
                has_sufficient_context=result.has_sufficient_context,
            )
        except Exception as e:
            logger.warning("synthesize_structured_failed", error=str(e))
            # Fallback to simple LLM call
            response = await _invoke_logged("synthesis_fallback", llm, [
                SystemMessage(content=RAG_SYNTHESIZE_SYSTEM_PROMPT),
                HumanMessage(content=synth_prompt),
            ])
            answer = response.content.strip()
            confidence = _calculate_confidence(context)
    else:
        # No LLM: simple concatenation with citations
        snippets = []
        for i, doc in enumerate(context, 1):
            citation = _build_citation(doc)
            snippets.append(f"[D{i}] {citation}:\n{doc['content']}")
        answer = "A tudásbázis alapján:\n\n" + "\n\n---\n\n".join(snippets)
        confidence = _calculate_confidence(context)

    logger.info(
        "synthesize_done",
        answer=answer,
        confidence=confidence,
        docs_used=len(context),
    )

    return {
        "rag_answer": answer,
        "confidence_score": confidence,
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


async def _invoke_logged(stage: str, runnable: Any, messages: list) -> Any:
    """Invoke an LLM call with a time cap and log its start and outcome.

    The cap is enforced here, not only by the client, so a stalled call
    ends with a logged failure and the caller's fallback runs.
    """
    started = time.perf_counter()
    timeout = get_settings().llm_timeout_seconds
    logger.info("rag_llm_call_started", stage=stage, timeout_seconds=timeout)
    try:
        result = await asyncio.wait_for(runnable.ainvoke(messages), timeout=timeout)
    except Exception as e:
        logger.warning(
            "rag_llm_call_failed",
            stage=stage,
            error=str(e) or type(e).__name__,
            duration_ms=_elapsed_ms(started),
        )
        raise
    logger.info("rag_llm_call_completed", stage=stage, duration_ms=_elapsed_ms(started))
    return result


def _build_citation(doc: dict[str, Any]) -> str:
    """Build a human-readable citation string from a document dict.

    Format: [Dokumentum cím - Fejezet - X. oldal]
    """
    parts = []
    if doc.get("title"):
        parts.append(doc["title"])
    if doc.get("section"):
        parts.append(doc["section"])
    if doc.get("page"):
        parts.append(f"{doc['page']}. oldal")
    if not parts:
        parts.append(doc.get("source", "Ismeretlen forrás"))
    return " - ".join(parts)


def _calculate_confidence(context: list[dict[str, Any]]) -> float:
    """Calculate average confidence from document scores."""
    if not context:
        return 0.0
    scores = [doc.get("score", 0.0) for doc in context]
    return round(sum(scores) / len(scores), 4)


# ---------------------------------------------------------------------------
# Build & Compile
# ---------------------------------------------------------------------------

def build_it_rag_subgraph() -> StateGraph:
    """Build the modular IT RAG subgraph.

    Creates a standalone StateGraph with 3 nodes:
        query_rewriter → retriever → synthesize_answer → END

    This graph is completely independent of the main workflow and can be
    tested, profiled, and deployed separately.
    """
    builder = StateGraph(RAGState)

    # Add nodes
    builder.add_node("query_rewriter", query_rewriter_node)
    builder.add_node("retriever", retriever_node)
    builder.add_node("synthesize_answer", synthesize_answer_node)

    # Linear flow: rewrite → retrieve → synthesize → END
    builder.set_entry_point("query_rewriter")
    builder.add_edge("query_rewriter", "retriever")
    builder.add_edge("retriever", "synthesize_answer")
    builder.add_edge("synthesize_answer", END)

    return builder


# Pre-compiled graph (compiled once at import time)
it_rag_subgraph = build_it_rag_subgraph().compile()