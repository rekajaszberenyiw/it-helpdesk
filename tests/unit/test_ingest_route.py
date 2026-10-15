"""Tests for knowledge-base statistics exposed by the ingestion API."""

from io import BytesIO
from types import SimpleNamespace

import chromadb
from chromadb.config import Settings as ChromaSettings
from fastapi import UploadFile

from src.api.routes import ingest


def test_knowledge_base_stats_returns_zero_without_store(tmp_path, monkeypatch):
    persist_dir = tmp_path / "missing-chroma"
    monkeypatch.setattr(
        ingest,
        "get_settings",
        lambda: SimpleNamespace(chroma_persist_dir=str(persist_dir)),
    )

    assert ingest.get_knowledge_base_stats() == {"chunks": 0}
    assert not persist_dir.exists()


def test_knowledge_base_stats_counts_indexed_chunks(tmp_path, monkeypatch):
    persist_dir = tmp_path / "chroma"
    client = chromadb.PersistentClient(
        path=str(persist_dir),
        settings=ChromaSettings(anonymized_telemetry=False),
    )
    collection = client.get_or_create_collection("knowledge_base")
    collection.add(
        ids=["chunk-1"],
        documents=["VPN policy"],
        embeddings=[[0.1, 0.2, 0.3]],
    )
    monkeypatch.setattr(
        ingest,
        "get_settings",
        lambda: SimpleNamespace(chroma_persist_dir=str(persist_dir)),
    )

    assert ingest.get_knowledge_base_stats() == {"chunks": 1}


async def test_ingest_document_serializes_empty_headings_metadata(tmp_path, monkeypatch):
    captured = {}

    class FakeIngestor:
        def process_directory(self, _directory):
            return [
                {
                    "chunk_id": "chunk-1",
                    "content": "PDF content",
                    "source": "policy.pdf",
                    "title": "policy",
                    "section": "policy",
                    "headings": [],
                }
            ]

    class FakeCollection:
        def upsert(self, ids, documents, metadatas):
            captured["ids"] = ids
            captured["documents"] = documents
            captured["metadatas"] = metadatas

    class FakeClient:
        def get_or_create_collection(self, **_kwargs):
            return FakeCollection()

    monkeypatch.setattr(ingest, "PolicyDocumentIngestor", FakeIngestor)
    monkeypatch.setattr(
        ingest,
        "get_settings",
        lambda: SimpleNamespace(chroma_persist_dir=str(tmp_path / "chroma")),
    )
    monkeypatch.setattr(chromadb, "PersistentClient", lambda **_kwargs: FakeClient())

    result = await ingest.ingest_document(
        UploadFile(filename="policy.pdf", file=BytesIO(b"pdf bytes"))
    )

    assert result["status"] == "success"
    assert result["chunks"] == 1
    assert captured["metadatas"][0]["headings"] == ""
