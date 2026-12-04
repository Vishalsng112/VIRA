"""Container MCP client and sample server round-trip test."""

from __future__ import annotations

import asyncio
import os
import unittest

from vira_server.tools.mcp.connection import MCPServerConnection


def _image() -> str:
    return os.environ.get("VIRA_TEST_CONTAINER_IMAGE", "")


@unittest.skipUnless(_image(), "set VIRA_TEST_CONTAINER_IMAGE to run container tests")
class MCPContainerTests(unittest.TestCase):
    def test_sample_server_round_trip(self):
        async def flow():
            connection = MCPServerConnection.stdio(
                "container-core",
                "docker",
                [
                    "run", "--rm", "-i", _image(),
                    "python", "-m", "vira_server.tools.mcp.servers.core",
                ],
                connect_timeout=30,
                operation_timeout=30,
            )
            try:
                await connection.connect()
                listing = await connection.list_tools()
                names = {tool.name for tool in listing.tools}
                self.assertIn("core.echo", names)
                result = await connection.call_tool(
                    "core.echo",
                    {"text": "container-mcp"},
                )
                self.assertFalse(result.is_error)
                self.assertEqual(
                    result.structured_content["data"]["text"],
                    "container-mcp",
                )
            finally:
                await connection.close()

        asyncio.run(flow())


if __name__ == "__main__":
    unittest.main()
