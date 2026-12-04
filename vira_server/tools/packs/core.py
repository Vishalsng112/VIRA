"""Core connectivity tools."""

from __future__ import annotations

from datetime import datetime, timezone

from vira_server.core.contracts import StrictModel
from vira_server.tools.contracts import ToolContext, ToolMetadata, ToolPackManifest
from vira_server.tools.tool import BaseTool


class EchoInput(StrictModel):
    text: str


class EchoOutput(StrictModel):
    text: str


class EchoTool(BaseTool[EchoInput, EchoOutput]):
    metadata = ToolMetadata(
        name="core.echo",
        title="Echo",
        description="Return the provided text unchanged.",
        when_to_use="Use for connectivity checks and simple tool-call tests.",
        capabilities=("tool.execute",),
    )
    input_model = EchoInput
    output_model = EchoOutput

    async def execute(self, value: EchoInput, context: ToolContext) -> EchoOutput:
        return EchoOutput(text=value.text)


class NowInput(StrictModel):
    pass


class NowOutput(StrictModel):
    timestamp: str


class NowTool(BaseTool[NowInput, NowOutput]):
    metadata = ToolMetadata(
        name="core.now",
        title="Current time",
        description="Return the current UTC timestamp.",
        when_to_use="Use when a request needs the current time.",
        capabilities=("tool.execute",),
    )
    input_model = NowInput
    output_model = NowOutput

    async def execute(self, value: NowInput, context: ToolContext) -> NowOutput:
        return NowOutput(timestamp=datetime.now(timezone.utc).isoformat())


TOOLS = (EchoTool, NowTool)
MANIFEST = ToolPackManifest(
    pack_id="core",
    title="Core",
    description="Connectivity and clock tools.",
    tools=("core.echo", "core.now"),
)
