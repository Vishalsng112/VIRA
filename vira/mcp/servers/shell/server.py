"""MCP stdio entrypoint for the shell domain."""
from vira.tooling.mcp import run_stdio
from vira.tooling.servers.shell import MANIFEST, TOOLS


def main() -> None:
    run_stdio(MANIFEST, TOOLS)


if __name__ == "__main__":
    main()
