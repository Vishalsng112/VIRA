"""Built-in tool packs and registry composition."""

from __future__ import annotations

from vira_server.tools.contracts import ToolPackManifest
from vira_server.tools.packs import (
    core,
    database,
    knowledge,
    sandbox,
    shell,
    vira,
    web,
    workspace,
)
from vira_server.tools.packs.context import PackServices
from vira_server.tools.packs.core import (
    EchoInput,
    EchoOutput,
    EchoTool,
    NowInput,
    NowOutput,
    NowTool,
)
from vira_server.tools.registry import ToolCatalog, ToolRegistryImpl

__all__ = [
    "EchoInput",
    "EchoOutput",
    "EchoTool",
    "NowInput",
    "NowOutput",
    "NowTool",
    "PackServices",
    "build_builtin_catalog",
    "build_builtin_registry",
    "build_pack_manifests",
]


def _pack_tools(services: PackServices):
    for factory in (
        lambda: web.tools(services.web),
        lambda: workspace.tools(services),
        lambda: shell.tools(services),
        lambda: sandbox.tools(services),
        lambda: database.tools(database.service(services.settings)),
        lambda: knowledge.tools(services),
        lambda: vira.tools(services),
    ):
        yield from factory()


def build_builtin_registry(services: PackServices | None = None) -> ToolRegistryImpl:
    registry = ToolRegistryImpl()
    for tool_type in core.TOOLS:
        registry.register(tool_type())
    if services is not None:
        for tool in _pack_tools(services):
            registry.register(tool)
    return registry


def build_builtin_catalog(registry: ToolRegistryImpl) -> ToolCatalog:
    return ToolCatalog(registry)


def build_pack_manifests() -> list[ToolPackManifest]:
    return [
        core.MANIFEST,
        web.MANIFEST,
        workspace.MANIFEST,
        shell.MANIFEST,
        sandbox.MANIFEST,
        database.MANIFEST,
        knowledge.MANIFEST,
        vira.MANIFEST,
    ]
