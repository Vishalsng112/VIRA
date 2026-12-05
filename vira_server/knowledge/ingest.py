"""File content extraction for document ingestion."""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

_TEXT_SUFFIXES = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".jsonl", ".log",
    ".html", ".htm", ".xml", ".yaml", ".yml", ".rst", ".ini", ".cfg",
}


class IngestionError(ValueError):
    """The uploaded file cannot be converted to text."""


@dataclass(frozen=True)
class ExtractedDocument:
    text: str
    pages: list[str]


def extract_document(filename: str, data: bytes) -> ExtractedDocument:
    suffix = Path(filename or "").suffix.lower()
    if suffix == ".pdf":
        pages = _extract_pdf_pages(data)
        return ExtractedDocument(
            text="\n".join(pages).strip(),
            pages=pages,
        )
    if suffix in _TEXT_SUFFIXES or suffix == "":
        text = _decode_text(data)
        return ExtractedDocument(text=text, pages=[text])
    try:
        text = _decode_text(data)
    except IngestionError as exc:
        raise IngestionError(f"unsupported file type: {suffix}") from exc
    return ExtractedDocument(text=text, pages=[text])


def extract_text(filename: str, data: bytes) -> str:
    return extract_document(filename, data).text


def _decode_text(data: bytes) -> str:
    if not data:
        raise IngestionError("file content is empty")
    if b"\x00" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise IngestionError("file content contains binary data")
    text = ""
    for encoding in ("utf-8-sig", "utf-16"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        raise IngestionError("file content is not valid text")
    control = sum(
        1 for char in text
        if ord(char) < 32 and char not in {"\n", "\r", "\t"}
    )
    if control > max(4, len(text) * 0.02):
        raise IngestionError("file content is not valid text")
    return text


def _extract_pdf_pages(data: bytes) -> list[str]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise IngestionError("PDF support requires pypdf") from exc
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as exc:
        raise IngestionError("PDF content could not be read") from exc
    if any(page.strip() for page in pages):
        return pages
    return _ocr_pdf(data)


def _ocr_pdf(data: bytes) -> list[str]:
    try:
        from pdf2image import convert_from_bytes
        import pytesseract
    except ImportError as exc:
        raise IngestionError(
            "PDF contains no extractable text; OCR requires pdf2image and pytesseract"
        ) from exc
    try:
        images = convert_from_bytes(data)
        pages = [pytesseract.image_to_string(image) for image in images]
    except Exception as exc:
        raise IngestionError("PDF OCR could not be completed") from exc
    text = "\n".join(pages).strip()
    if not text:
        raise IngestionError("PDF contains no extractable text")
    return pages
