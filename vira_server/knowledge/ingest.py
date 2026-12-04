"""File content extraction for document ingestion."""

from __future__ import annotations

import io
from pathlib import Path

_TEXT_SUFFIXES = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".jsonl", ".log",
    ".html", ".htm", ".xml", ".yaml", ".yml", ".rst", ".ini", ".cfg",
}


class IngestionError(ValueError):
    """The uploaded file cannot be converted to text."""


def extract_text(filename: str, data: bytes) -> str:
    suffix = Path(filename or "").suffix.lower()
    if suffix == ".pdf":
        return _extract_pdf(data)
    if suffix in _TEXT_SUFFIXES or suffix == "":
        return _decode_text(data)
    try:
        return _decode_text(data)
    except IngestionError as exc:
        raise IngestionError(f"unsupported file type: {suffix}") from exc


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8", "utf-16", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise IngestionError("file content is not valid text")


def _extract_pdf(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise IngestionError("PDF support requires pypdf") from exc
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as exc:
        raise IngestionError("PDF content could not be read") from exc
    text = "\n".join(pages).strip()
    if not text:
        raise IngestionError("PDF contains no extractable text")
    return text
