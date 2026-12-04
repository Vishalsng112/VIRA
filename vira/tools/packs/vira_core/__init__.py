from vira.tools.core.contract import ServerManifest

MANIFEST = ServerManifest(
    id="vira",
    title="VIRA core",
    description="User context, device insights, chat statistics and verification.",
    version="1.0.0",
    instructions=(
        "Use vira.context before personalisation, vira.insights for activity "
        "questions, knowledge.search for saved knowledge and documents, and "
        "vira.chat_statistics only for aggregate counts."
    ),
    category="vira",
    tags=["vira", "context", "insights", "knowledge", "chat"],
)

from vira.tools.packs.vira_core.tools import TOOLS

__all__ = ["MANIFEST", "TOOLS"]
