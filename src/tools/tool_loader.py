"""Worker-scoped tools for the IT Helpdesk workflow."""

import json
from typing import Any

from langchain_core.tools import tool

from src.core.observability.logging import get_logger

logger = get_logger(__name__)

WORKER_TOOL_MAP = {
    "triage": [],
    "it_rag": ["search_it_policies"],
    "action_composer": [],
    "execute": [
        "create_it_service_ticket",
        "send_security_alert_email",
    ],
}


def create_rag_tool(llm, kb_retriever):
    """Wrap the dedicated RAG subgraph as the RAG worker's tool."""

    @tool
    async def search_it_policies(query: str) -> str:
        """Search indexed IT policies and return cited results."""
        from src.agents.subgraphs.it_rag import it_rag_subgraph

        result = await it_rag_subgraph.ainvoke(
            {"messages": [], "user_query": query},
            {"configurable": {"llm": llm, "kb_retriever": kb_retriever}},
        )
        return json.dumps(
            {
                "rag_answer": result.get("rag_answer"),
                "rag_context": result.get("rag_context", []),
                "confidence_score": result.get("confidence_score", 0.0),
            },
            ensure_ascii=False,
        )

    return search_it_policies


def get_tools_for_worker(
    worker_type: str,
    mcp_tools: list,
    rag_tool: Any | None = None,
) -> list:
    """Return only the tools explicitly assigned to a workflow worker."""
    allowed_names = set(WORKER_TOOL_MAP.get(worker_type, []))
    available_tools = list(mcp_tools)
    if rag_tool is not None:
        available_tools.append(rag_tool)

    tools = [tool for tool in available_tools if tool.name in allowed_names]
    logger.info(
        "worker_tools_assembled",
        worker=worker_type,
        tool_names=[tool.name for tool in tools],
    )
    return tools
