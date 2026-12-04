"""Knowledge domain tool pack."""
from vira.tools.core.contract import ServerManifest

MANIFEST = ServerManifest(
    id="knowledge",
    title="Knowledge and documents",
    description=(
        "Search saved knowledge, uploaded documents and episodic memory, and "
        "persist durable facts or decisions."
    ),
    version="1.0.0",
    instructions=(
        "Use knowledge.search for saved notes, prior decisions, documents and "
        "remembered facts. It returns one ranked list with an origin field. "
        "Use knowledge.write only when the user asks to remember something or a "
        "durable decision should be available later."
    ),
    category="knowledge",
    tags=["knowledge", "rag", "documents", "notes", "memory"],
)

from vira.tools.packs.knowledge.tools import TOOLS

__all__ = ["MANIFEST", "TOOLS"]
