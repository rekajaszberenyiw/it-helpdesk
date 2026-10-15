"""Policy document ingestor - parses IT policy documents into searchable chunks.

Supports text-based PDF, Markdown, and text files using pypdf and recursive chunking.

Uses langchain-text-splitters for professional recursive chunking with proper
boundary detection (paragraph → sentence → word → character fallback).

Features:
- Enriched embedding input: section + content for better retrieval quality
- Heading breadcrumbs: hierarchical section path for better context
- Sequence numbers: preserves document order
- Small chunk merging: merges adjacent chunks under same heading

Produces structured chunks with metadata (source, title, section, chunk_id)
suitable for ingestion into ChromaDB.
"""

import hashlib
import re
from pathlib import Path
from typing import Any

from langchain_text_splitters import RecursiveCharacterTextSplitter

from src.core.observability.logging import get_logger

logger = get_logger(__name__)

# Chunking parameters (tuned for IT policy documents)
DEFAULT_CHUNK_SIZE = 500
DEFAULT_CHUNK_OVERLAP = 50
MIN_CHUNK_CHARS = 100  # Merge chunks smaller than this


class PolicyDocumentIngestor:
    """Ingest IT policy documents (PDF, MD, TXT) into searchable chunks.

    Chunking strategy:
    1. Split document into sections by Markdown headers (#, ##, ###)
    2. Within each section, use RecursiveCharacterTextSplitter for intelligent
       boundary detection (paragraph → sentence → word → character)
    3. Enrich each chunk with metadata (source, title, section, chunk_id)
    """

    def __init__(
        self,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
    ):
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        # Initialize text splitter (professional recursive chunking)
        self._splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            # Split on paragraph boundaries first, then sentences, then words
            separators=["\n\n", "\n", ". ", " ", ""],
            keep_separator=True,
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def process_directory(self, directory_path: str) -> list[dict[str, Any]]:
        """Process all supported files in a directory.

        Args:
            directory_path: Path to the directory containing policy documents.

        Returns:
            List of chunk dicts with keys: content, source, title, section,
            chunk_id, page (optional).
        """
        dir_path = Path(directory_path)
        if not dir_path.exists():
            logger.warning("ingest_directory_not_found", path=directory_path)
            return []

        all_chunks: list[dict[str, Any]] = []
        supported_extensions = {".pdf", ".md", ".txt", ".markdown"}

        files = [
            f for f in dir_path.iterdir()
            if f.is_file() and f.suffix.lower() in supported_extensions
        ]

        logger.info("ingest_start", directory=directory_path, file_count=len(files))

        for file_path in sorted(files):
            try:
                chunks = self._process_file(file_path)
                all_chunks.extend(chunks)
                logger.info(
                    "ingest_file_done",
                    file=file_path.name,
                    chunks=len(chunks),
                )
            except Exception as e:
                logger.error("ingest_file_failed", file=file_path.name, error=str(e))

        logger.info(
            "ingest_complete",
            total_files=len(files),
            total_chunks=len(all_chunks),
        )
        return all_chunks

    # ------------------------------------------------------------------
    # File Processing
    # ------------------------------------------------------------------

    def _process_file(self, file_path: Path) -> list[dict[str, Any]]:
        """Process a single file and return chunks."""
        suffix = file_path.suffix.lower()

        if suffix == ".pdf":
            return self._process_pdf(file_path)
        elif suffix in (".md", ".markdown"):
            return self._process_markdown(file_path)
        elif suffix == ".txt":
            return self._process_text(file_path)
        else:
            logger.warning("ingest_unsupported_format", file=file_path.name)
            return []

    def _process_pdf(self, file_path: Path) -> list[dict[str, Any]]:
        """Extract and chunk text-based PDFs with pypdf, preserving page numbers."""
        logger.info("ingest_pdf_using_pypdf", file=file_path.name)
        return self._process_pdf_with_pypdf(file_path)

    def _process_pdf_with_pypdf(self, file_path: Path) -> list[dict[str, Any]]:
        """Extract text from a PDF without OCR and pass it through normal chunking."""
        try:
            from pypdf import PdfReader

            reader = PdfReader(str(file_path))
            chunks: list[dict[str, Any]] = []
            for page_number, page in enumerate(reader.pages, start=1):
                text = page.extract_text() or ""
                if not text.strip():
                    continue

                for chunk in self._chunk_markdown_text(
                    text, file_path.name, file_path.stem
                ):
                    sequence = len(chunks)
                    chunk["chunk_id"] = self._make_chunk_id(file_path.name, sequence)
                    chunk["sequence"] = sequence
                    chunk["page"] = page_number
                    chunks.append(chunk)

            if not chunks:
                logger.warning(
                    "ingest_pdf_no_extractable_text",
                    file=file_path.name,
                    page_count=len(reader.pages),
                )
                return []

            logger.info(
                "ingest_pdf_pypdf_complete",
                file=file_path.name,
                page_count=len(reader.pages),
                extracted_characters=sum(len(chunk["content"]) for chunk in chunks),
                chunks=len(chunks),
            )
            return chunks
        except Exception as e:
            logger.error("pypdf_extraction_failed", file=file_path.name, error=str(e))
            return []

    def _process_markdown(self, file_path: Path) -> list[dict[str, Any]]:
        """Process a Markdown file, preserving section headers."""
        text = file_path.read_text(encoding="utf-8")
        title = file_path.stem
        return self._chunk_markdown_text(text, file_path.name, title)

    def _process_text(self, file_path: Path) -> list[dict[str, Any]]:
        """Process a plain text file."""
        text = file_path.read_text(encoding="utf-8")
        title = file_path.stem
        return self._chunk_text(text, file_path.name, title)

    # ------------------------------------------------------------------
    # Chunking
    # ------------------------------------------------------------------

    def _chunk_markdown_text(
        self, text: str, source: str, title: str
    ) -> list[dict[str, Any]]:
        """Chunk Markdown text, respecting section headers.

        Strategy:
        1. Split by headers (#, ##, ###) to get sections with heading breadcrumbs
        2. Within each section, use RecursiveCharacterTextSplitter
        3. Merge small adjacent chunks under the same heading
        4. Enrich each chunk with section metadata and sequence numbers
        """
        # Split by headers (#, ##, ###, etc.)
        header_pattern = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)
        matches = list(header_pattern.finditer(text))

        if not matches:
            # No headers found, treat as plain text
            return self._chunk_text(text, source, title)

        sections: list[tuple[str, str, int]] = []
        for i, match in enumerate(matches):
            header_level = len(match.group(1))
            header_text = match.group(2).strip()
            start = match.start()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            section_content = text[start:end].strip()
            sections.append((header_text, section_content, header_level))

        chunks: list[dict[str, Any]] = []
        chunk_idx = 0
        heading_by_level: dict[int, str] = {}

        for section_title, section_content, header_level in sections:
            heading_by_level = {
                level: heading
                for level, heading in heading_by_level.items()
                if level < header_level
            }
            heading_by_level[header_level] = section_title

            # Extract the actual text body (remove header line)
            lines = section_content.split("\n")
            text_lines = [line for line in lines if not line.strip().startswith("#")]
            body = "\n".join(text_lines).strip()

            if not body:
                continue

            headings = [heading_by_level[level] for level in sorted(heading_by_level)]

            # Use RecursiveCharacterTextSplitter for intelligent chunking
            sub_chunks = self._splitter.split_text(body)

            # Merge small chunks (rag-api improvement)
            merged_chunks = self._merge_small_chunks(sub_chunks)

            for sub in merged_chunks:
                chunk_id = self._make_chunk_id(source, chunk_idx)
                chunks.append({
                    "content": sub.strip(),
                    "source": source,
                    "title": title,
                    "section": section_title,
                    "headings": headings,  # Heading breadcrumb for context
                    "chunk_id": chunk_id,
                    "sequence": chunk_idx,  # Document order preservation
                })
                chunk_idx += 1

        return chunks

    def _chunk_text(
        self, text: str, source: str, title: str
    ) -> list[dict[str, Any]]:
        """Chunk plain text using RecursiveCharacterTextSplitter."""
        chunks: list[dict[str, Any]] = []
        segments = self._splitter.split_text(text)
        for i, segment in enumerate(segments):
            chunk_id = self._make_chunk_id(source, i)
            chunks.append({
                "content": segment.strip(),
                "source": source,
                "title": title,
                "section": title,  # No section info for plain text
                "chunk_id": chunk_id,
                "sequence": i,
            })
        return chunks

    @staticmethod
    def _make_chunk_id(source: str, index: int) -> str:
        """Generate a unique chunk ID."""
        raw = f"{source}:{index}"
        return hashlib.sha256(raw.encode()).hexdigest()[:12]

    def _merge_small_chunks(self, chunks: list[str]) -> list[str]:
        """Merge adjacent small chunks that are under the minimum size threshold.

        Merges chunks < MIN_CHUNK_CHARS to avoid fragmented, low-quality embeddings.
        """
        if not chunks:
            return []

        merged: list[str] = []
        current = chunks[0]

        for chunk in chunks[1:]:
            # If current chunk is still small, merge with next
            if len(current) < MIN_CHUNK_CHARS:
                current = current + "\n" + chunk
            else:
                merged.append(current)
                current = chunk

        # Don't forget the last chunk
        merged.append(current)
        return merged