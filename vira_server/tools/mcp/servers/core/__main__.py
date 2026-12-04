"""Run the core tool registry as an MCP stdio server."""

from vira_server.tools.mcp.server import run_stdio
from vira_server.tools.packs import build_builtin_registry


def main() -> None:
    run_stdio("vira-core", build_builtin_registry())


if __name__ == "__main__":
    main()
