"""Document ingestion routes for RAG knowledge base."""

import tempfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, UploadFile

from src.core.config import get_settings
from src.core.observability.logging import get_logger
from src.ingestion.policy_loader import PolicyDocumentIngestor

logger = get_logger(__name__)

router = APIRouter(prefix="/ingest", tags=["ingest"])


@router.get("/stats")
def get_knowledge_base_stats() -> dict[str, int]:
    """Return the number of indexed knowledge-base chunks."""
    import chromadb
    from chromadb.config import Settings as ChromaSettings

    persist_dir = Path(get_settings().chroma_persist_dir)
    if not persist_dir.exists():
        return {"chunks": 0}

    client = chromadb.PersistentClient(
        path=str(persist_dir),
        settings=ChromaSettings(anonymized_telemetry=False),
    )
    collection_names = {collection.name for collection in client.list_collections()}
    if "knowledge_base" not in collection_names:
        return {"chunks": 0}
    return {"chunks": client.get_collection("knowledge_base").count()}


@router.post("/document")
async def ingest_document(file: UploadFile):
    """Upload and ingest a document (PDF/MD/TXT) into the ChromaDB knowledge base.

    The file is parsed, chunked, and stored in ChromaDB with enriched metadata.
    """
    # Validate file type
    allowed_extensions = {".pdf", ".md", ".txt", ".markdown"}
    suffix = Path(file.filename).suffix.lower()
    if suffix not in allowed_extensions:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type: {suffix}. Allowed: {allowed_extensions}",
        )

    # Save uploaded file to temp directory
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir) / file.filename
        content = await file.read()
        tmp_path.write_bytes(content)

        try:
            ingestor = PolicyDocumentIngestor()
            chunks = ingestor.process_directory(tmpdir)

            if not chunks:
                return {
                    "status": "warning",
                    "chunks": 0,
                    "message": (
                        "No text chunks could be created. If this is a scanned PDF, "
                        "OCR is required."
                    ),
                }

            # Store in ChromaDB
            import chromadb
            from chromadb.config import Settings as ChromaSettings

            persist_dir = Path(get_settings().chroma_persist_dir)
            persist_dir.mkdir(parents=True, exist_ok=True)

            client = chromadb.PersistentClient(
                path=str(persist_dir),
                settings=ChromaSettings(anonymized_telemetry=False),
            )
            collection = client.get_or_create_collection(
                name="knowledge_base",
                metadata={"hnsw:space": "cosine"},
            )

            ids = [c["chunk_id"] for c in chunks]
            documents = [f"{c['section']}: {c['content']}" for c in chunks]
            metadatas = [
                {
                    "source": c["source"],
                    "title": c["title"],
                    "section": c["section"],
                    "page": c.get("page", 0),
                    "doc_type": "policy",
                    "headings": " > ".join(c.get("headings", [])),
                    "sequence": c.get("sequence", 0),
                }
                for c in chunks
            ]

            collection.upsert(ids=ids, documents=documents, metadatas=metadatas)

            logger.info(
                "document_ingested",
                filename=file.filename,
                chunks=len(chunks),
            )

            return {
                "status": "success",
                "chunks": len(chunks),
                "filename": file.filename,
            }

        except Exception as e:
            logger.error("ingestion_failed", filename=file.filename, error=str(e))
            raise HTTPException(status_code=500, detail=f"Ingestion failed: {e}") from e
