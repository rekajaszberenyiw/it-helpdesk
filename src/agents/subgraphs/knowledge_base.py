"""Knowledge Base Retriever - ChromaDB-backed IT knowledge-base access layer.

Provides semantic search over IT policy documents, KB articles, and procedural
guides that have been chunked and embedded into a ChromaDB collection.

This is the data-access layer used by the RAG subgraph's retriever_node.
It is intentionally decoupled from the graph so it can be unit-tested in
isolation and swapped out for a different vector store later.
"""

import asyncio
import hashlib
from pathlib import Path
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings

from src.core.circuit_breaker import CircuitBreaker
from src.core.observability.logging import get_logger
from src.core.observability.metrics import MEMORY_OPERATIONS

logger = get_logger(__name__)


class KnowledgeBaseDocument:
    """A single chunk retrieved from the IT knowledge base."""

    def __init__(
        self,
        content: str,
        source: str,
        title: str = "",
        page: int = 0,
        section: str = "",
        score: float = 0.0,
        doc_id: str = "",
    ):
        self.doc_id = doc_id
        self.content = content
        self.source = source       # Document name / file path
        self.title = title         # Document title
        self.page = page           # Page number within source
        self.section = section     # Section / chapter title
        self.score = score         # Similarity score from ChromaDB

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict for state passing."""
        return {
            "doc_id": self.doc_id,
            "source": self.source,
            "title": self.title,
            "page": self.page,
            "section": self.section,
            "content": self.content,
            "score": self.score,
        }

    def citation(self) -> str:
        """Return a human-readable citation string.

        Format: [Dokumentum cím - Fejezet - X. oldal]
        """
        parts = []
        if self.title:
            parts.append(self.title)
        if self.section:
            parts.append(self.section)
        if self.page:
            parts.append(f"{self.page}. oldal")
        if not parts:
            parts.append(self.source)
        return "[" + " - ".join(parts) + "]"


class KnowledgeBaseRetriever:
    """ChromaDB-backed retriever for IT knowledge-base chunks.

    Expects a ChromaDB collection named `knowledge_base` with documents
    that have the following metadata fields:
        - source: document name or file path
        - title: document title
        - page: page number (optional)
        - section: section/chapter title (optional)
        - doc_type: type of document (policy, kb_article, procedure, etc.)

    An empty collection yields no results; search errors are re-raised.
    """

    def __init__(
        self,
        persist_dir: str = "./data/chroma",
        collection_name: str = "knowledge_base",
        circuit_breaker: CircuitBreaker | None = None,
        top_k: int = 4,
    ):
        self._persist_dir = persist_dir
        self._collection_name = collection_name
        self._circuit_breaker = circuit_breaker
        self._top_k = top_k
        self._client: chromadb.PersistentClient | None = None
        self._collection: chromadb.Collection | None = None

    # ------------------------------------------------------------------
    # Initialization
    # ------------------------------------------------------------------

    def _ensure_client(self) -> chromadb.PersistentClient:
        if self._client is None:
            Path(self._persist_dir).mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(
                path=self._persist_dir,
                settings=ChromaSettings(anonymized_telemetry=False),
            )
        return self._client

    def _ensure_collection(self) -> chromadb.Collection:
        if self._collection is None:
            client = self._ensure_client()
            self._collection = client.get_or_create_collection(
                name=self._collection_name,
                metadata={"hnsw:space": "cosine"},
            )
        return self._collection

    async def _chroma_call(self, func: Any, *args: Any, **kwargs: Any) -> Any:
        """Execute a ChromaDB operation, optionally protected by a circuit breaker."""
        if self._circuit_breaker:
            return await self._circuit_breaker.call(
                asyncio.to_thread, func, *args, **kwargs
            )
        return await asyncio.to_thread(func, *args, **kwargs)

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    async def search(
        self,
        query: str,
        top_k: int | None = None,
        doc_type: str | None = None,
    ) -> list[KnowledgeBaseDocument]:
        """Search the knowledge base for chunks similar to the query.

        Args:
            query: The search query (usually rewritten by query_rewriter_node).
            top_k: Number of results to return (defaults to constructor value).
            doc_type: Optional filter on document type (policy, kb_article, etc.).

        Returns:
            List of KnowledgeBaseDocument sorted by relevance score.
        """
        k = top_k or self._top_k

        try:
            collection = self._ensure_collection()
            # Check if collection is empty
            if collection.count() == 0:
                logger.warning(
                    "knowledge_base_empty",
                    collection=self._collection_name,
                )
                return []

            where_filter: dict = {}
            if doc_type:
                where_filter = {"doc_type": doc_type}

            results = await self._chroma_call(
                collection.query,
                query_texts=[query],
                n_results=k,
                where=where_filter if where_filter else None,
            )

            documents = self._parse_results(results)
            MEMORY_OPERATIONS.labels(
                operation="search", store_type="knowledge_base"
            ).inc()
            logger.info(
                "kb_search_complete",
                query_len=len(query),
                results=len(documents),
                top_score=documents[0].score if documents else 0.0,
            )
            return documents

        except Exception as e:
            logger.error(
                "kb_search_failed",
                error=str(e),
            )
            raise

    def _parse_results(
        self, results: dict[str, Any]
    ) -> list[KnowledgeBaseDocument]:
        """Parse ChromaDB query results into KnowledgeBaseDocument objects."""
        documents = []
        ids = results.get("ids", [[]])[0] if results.get("ids") else []
        docs = results.get("documents", [[]])[0] if results.get("documents") else []
        metas = results.get("metadatas", [[]])[0] if results.get("metadatas") else []
        distances = results.get("distances", [[]])[0] if results.get("distances") else []

        for i, (doc_id, doc_text) in enumerate(zip(ids, docs, strict=False)):
            meta = metas[i] if i < len(metas) else {}
            distance = distances[i] if i < len(distances) else 0.0
            # ChromaDB returns distance (cosine); convert to similarity score
            score = max(0.0, 1.0 - distance)

            documents.append(KnowledgeBaseDocument(
                doc_id=doc_id,
                content=doc_text,
                source=meta.get("source", ""),
                title=meta.get("title", ""),
                page=meta.get("page", 0),
                section=meta.get("section", ""),
                score=round(score, 4),
            ))
        return documents

    # ------------------------------------------------------------------
    # Ingestion (for loading documents into the knowledge base)
    # ------------------------------------------------------------------

    async def add_documents(
        self,
        chunks: list[dict[str, Any]],
    ) -> list[str]:
        """Add document chunks to the knowledge base.

        Args:
            chunks: List of dicts with keys:
                - content (str): text of the chunk
                - source (str): document name
                - title (str, optional): document title
                - page (int, optional): page number
                - section (str, optional): section title
                - doc_type (str, optional): document type

        Returns:
            List of document IDs that were inserted.
        """
        collection = self._ensure_collection()

        ids = []
        documents = []
        metadatas = []

        for chunk in chunks:
            doc_id = (
                f"{chunk.get('source', '')}:{chunk.get('page', 0)}:"
                f"{hashlib.sha256(chunk['content'].encode()).hexdigest()[:12]}"
            )
            ids.append(doc_id)
            documents.append(chunk["content"])
            metadatas.append({
                "source": chunk.get("source", ""),
                "title": chunk.get("title", ""),
                "page": chunk.get("page", 0),
                "section": chunk.get("section", ""),
                "doc_type": chunk.get("doc_type", "general"),
            })

        await self._chroma_call(
            collection.upsert,
            ids=ids,
            documents=documents,
            metadatas=metadatas,
        )

        MEMORY_OPERATIONS.labels(
            operation="upsert", store_type="knowledge_base"
        ).inc()
        logger.info(
            "kb_documents_added",
            count=len(ids),
        )
        return ids
