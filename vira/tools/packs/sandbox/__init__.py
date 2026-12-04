"""Sandbox domain tool pack."""
from vira.tools.core.contract import ServerManifest

MANIFEST = ServerManifest(
    id="sandbox",
    title="Sandbox files",
    description=(
        "Read, write, list, search and manage files inside an isolated sandbox "
        "workspace."
    ),
    version="1.0.0",
    instructions=(
        "All paths are relative to the sandbox workspace. Use shell.run with "
        "environment=sandbox for commands. Use the sandbox.* file tools for "
        "sandbox content; use workspace.* for host workspace content."
    ),
    category="sandbox",
    tags=["sandbox", "files", "workspace", "isolated"],
)

from vira.tools.packs.sandbox.tools import TOOLS

__all__ = ["MANIFEST", "TOOLS"]
