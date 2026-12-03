"""RAG document ingestion and retrieval.

The service module is import-safe for lower layers. The component adapter is
loaded lazily so importing ``vira.knowledge`` does not pull in the kernel.
"""
from __future__ import annotations

from . import service

__all__ = ["RagService", "rag_component", "service"]


def __getattr__(name: str):
    if name in {"RagService", "rag_component"}:
        from .component import RagService, rag_component
        return {"RagService": RagService, "rag_component": rag_component}[name]
    raise AttributeError(name)
