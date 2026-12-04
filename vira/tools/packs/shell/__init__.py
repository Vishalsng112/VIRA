"""Shell domain tool pack."""
from vira.tools.core.contract import ServerManifest

MANIFEST = ServerManifest(
    id="shell",
    title="Shell execution",
    description=(
        "Run one command in an explicit host, project or sandbox environment."
    ),
    version="1.0.0",
    instructions=(
        "Choose the environment explicitly: host for the host user, project "
        "for host project toolchains, sandbox for the isolated workspace. Use "
        "workdir instead of cd. Use background=true for long-running jobs and "
        "shell.job to read status or logs."
    ),
    category="shell",
    tags=["shell", "command", "execute", "host", "project", "sandbox"],
)

from vira.tools.packs.shell.tools import ShellJobTool, ShellRunTool, TOOLS

__all__ = [
    "MANIFEST",
    "TOOLS",
    "ShellJobTool",
    "ShellRunTool",
]
