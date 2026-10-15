"""RAG subgraph prompts — loaded from YAML templates.

IT RAG subgraph prompt definitions for query rewriting, multi-query generation,
and answer synthesis.
"""

from src.agents.prompts.loader import get_prompt

# Query Rewriter
RAG_QUERY_REWRITER_SYSTEM_PROMPT = get_prompt("rag_query_rewriter", "system")
RAG_QUERY_REWRITER_USER_PROMPT = get_prompt("rag_query_rewriter", "user")

# Multi-Query Generation
RAG_MULTI_QUERY_SYSTEM_PROMPT = get_prompt("rag_multi_query", "system")
RAG_MULTI_QUERY_USER_PROMPT = get_prompt("rag_multi_query", "user")

# Answer Synthesizer
RAG_SYNTHESIZE_SYSTEM_PROMPT = get_prompt("rag_synthesize", "system")
RAG_SYNTHESIZE_USER_PROMPT = get_prompt("rag_synthesize", "user")

__all__ = [
    "RAG_QUERY_REWRITER_SYSTEM_PROMPT",
    "RAG_QUERY_REWRITER_USER_PROMPT",
    "RAG_MULTI_QUERY_SYSTEM_PROMPT",
    "RAG_MULTI_QUERY_USER_PROMPT",
    "RAG_SYNTHESIZE_SYSTEM_PROMPT",
    "RAG_SYNTHESIZE_USER_PROMPT",
]