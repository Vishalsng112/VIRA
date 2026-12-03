"""MCP stdio entrypoint for the knowledge domain."""
from vira.tools.mcp.server import run_stdio
from vira.tools.packs.knowledge import MANIFEST, TOOLS


def main() -> None:
    run_stdio(MANIFEST, TOOLS)


if __name__ == "__main__":
    main()
