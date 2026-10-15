"""Tests for policy document parsing and chunking."""

import sys
from types import SimpleNamespace

from langchain_text_splitters import RecursiveCharacterTextSplitter

from src.ingestion.policy_loader import PolicyDocumentIngestor


def test_pdf_uses_pypdf_and_preserves_page_metadata(tmp_path, monkeypatch):
    class FakePage:
        def __init__(self, text):
            self.text = text

        def extract_text(self):
            return self.text

    class FakePdfReader:
        def __init__(self, _path):
            self.pages = [
                FakePage("VPN access policy permits secure remote access."),
                FakePage("Reset the client before reconnecting."),
            ]

    monkeypatch.setitem(
        sys.modules,
        "pypdf",
        SimpleNamespace(PdfReader=FakePdfReader),
    )

    ingestor = PolicyDocumentIngestor.__new__(PolicyDocumentIngestor)
    ingestor._splitter = RecursiveCharacterTextSplitter(
        chunk_size=500,
        chunk_overlap=50,
        separators=["\n\n", "\n", ". ", " ", ""],
        keep_separator=True,
    )

    chunks = ingestor._process_pdf(tmp_path / "Tajekoztato.pdf")

    assert len(chunks) == 2
    assert "VPN access policy" in chunks[0]["content"]
    assert chunks[0]["sequence"] == 0
    assert chunks[0]["page"] == 1
    assert chunks[1]["sequence"] == 1
    assert chunks[1]["page"] == 2


def test_markdown_breadcrumb_drops_previous_sibling_headings():
    ingestor = PolicyDocumentIngestor.__new__(PolicyDocumentIngestor)
    ingestor._splitter = RecursiveCharacterTextSplitter(
        chunk_size=500,
        chunk_overlap=50,
        separators=["\n\n", "\n", ". ", " ", ""],
        keep_separator=True,
    )

    chunks = ingestor._chunk_markdown_text(
        "# Policy\n\n## Troubleshooting\n\n### VPN\n\nVPN steps."
        "\n\n### Email\n\nEmail steps.",
        "policy.md",
        "policy",
    )

    email_chunk = next(chunk for chunk in chunks if "Email steps" in chunk["content"])
    assert email_chunk["headings"] == ["Policy", "Troubleshooting", "Email"]
