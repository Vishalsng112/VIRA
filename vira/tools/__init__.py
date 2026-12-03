"""Pydantic-first domain tool framework."""
from vira.tools.core.catalog import CatalogEntry, ToolCatalog
from vira.tools.core.contract import (
    BaseTool,
    EchoInput,
    EchoOutput,
    EchoTool,
    StrictModel,
    ToolContext,
    ToolEnvelope,
    ToolError,
    ToolExample,
    ToolFailure,
    ToolMetadata,
    ToolPermission,
    ToolSideEffects,
    text_result,
)
from vira.tools.core.manifest import ServerManifest
from vira.tools.mcp.server import build_server, run_stdio, serve_stdio
from vira.tools.core.policy import ToolPolicy
from vira.tools.core.registry import ToolRegistry
from vira.tools.core.toolbox import (
    Toolbox,
    ToolDescribeTool,
    ToolSearchTool,
)

__all__ = [
    "BaseTool",
    "CatalogEntry",
    "EchoInput",
    "EchoOutput",
    "EchoTool",
    "ServerManifest",
    "StrictModel",
    "Toolbox",
    "ToolCatalog",
    "ToolContext",
    "ToolDescribeTool",
    "ToolEnvelope",
    "ToolError",
    "ToolExample",
    "ToolFailure",
    "ToolMetadata",
    "ToolPermission",
    "ToolPolicy",
    "ToolRegistry",
    "ToolSearchTool",
    "ToolSideEffects",
    "text_result",
    "build_server",
    "run_stdio",
    "serve_stdio",
]
