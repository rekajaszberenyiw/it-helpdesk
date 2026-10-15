"""Ingest IT policy documents into ChromaDB.

Reads documents from data/sample_rag_docs/, processes them through the
PolicyDocumentIngestor, and stores the resulting chunks in ChromaDB.

Usage:
    python -m scripts.ingest_policies              # default directory
    python -m scripts.ingest_policies ./my_docs/    # custom directory
"""

import asyncio
import sys
from pathlib import Path

import chromadb
from chromadb.config import Settings as ChromaSettings

from src.core.observability.logging import get_logger, setup_logging
from src.ingestion.policy_loader import PolicyDocumentIngestor

logger = get_logger(__name__)

# Add project root to path
_project_root = Path(__file__).resolve().parent.parent

DEFAULT_DOCS_DIR = _project_root / "rag-docs"
DEFAULT_PERSIST_DIR = _project_root / "data" / "chroma"
COLLECTION_NAME = "knowledge_base"


async def ingest(docs_dir: str | None = None) -> None:
    """Run the ingestion pipeline."""
    setup_logging()

    docs_path = Path(docs_dir) if docs_dir else DEFAULT_DOCS_DIR

    if not docs_path.exists():
        logger.error("docs_directory_not_found", path=str(docs_path))
        print(f"ERROR: Directory not found: {docs_path}")
        sys.exit(1)

    # Step 1: Process documents
    print(f"📂 Processing documents from: {docs_path}")
    ingestor = PolicyDocumentIngestor()
    chunks = ingestor.process_directory(str(docs_path))

    if not chunks:
        print("⚠️  No chunks produced. Check that the directory contains .pdf, .md, or .txt files.")
        sys.exit(0)

    print(f"✅ Processed {len(chunks)} chunks from documents")

    # Step 2: Store in ChromaDB
    print(f"🗄️  Storing chunks in ChromaDB (collection: {COLLECTION_NAME})...")
    persist_dir = DEFAULT_PERSIST_DIR
    persist_dir.mkdir(parents=True, exist_ok=True)

    client = chromadb.PersistentClient(
        path=str(persist_dir),
        settings=ChromaSettings(anonymized_telemetry=False),
    )
    collection = client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )

    # Prepare data for ChromaDB
    ids = [c["chunk_id"] for c in chunks]
    # Enriched embedding input: section + content for better retrieval quality
    documents = [f"{c['section']}: {c['content']}" for c in chunks]
    metadatas = [
        {
            "source": c["source"],
            "title": c["title"],
            "section": c["section"],
            "page": c.get("page", 0),
            "doc_type": "policy",
            "headings": " > ".join(c.get("headings", [])),  # Heading breadcrumb
            "sequence": c.get("sequence", 0),  # Document order
        }
        for c in chunks
    ]

    # Upsert (avoids duplicates on re-run)
    collection.upsert(ids=ids, documents=documents, metadatas=metadatas)

    print(f"✅ Successfully ingested {len(chunks)} chunks into ChromaDB")
    print(f"   Collection '{COLLECTION_NAME}' now has {collection.count()} total chunks")


def main():
    docs_dir = sys.argv[1] if len(sys.argv) > 1 else None
    asyncio.run(ingest(docs_dir))


if __name__ == "__main__":
    main()