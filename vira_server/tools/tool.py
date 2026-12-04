"""Pydantic-first base tool contract."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Generic, TypeVar

from pydantic import ValidationError

from vira_server.core.contracts import StrictModel
from vira_server.tools.contracts import (
    ToolContext,
    ToolDescriptor,
    ToolEffect,
    ToolEnvelope,
    ToolError,
    ToolMetadata,
)

InputT = TypeVar("InputT", bound=StrictModel)
OutputT = TypeVar("OutputT", bound=StrictModel)


class BaseTool(ABC, Generic[InputT, OutputT]):
    metadata: ToolMetadata
    input_model: type[InputT]
    output_model: type[OutputT]

    @abstractmethod
    async def execute(self, value: InputT, context: ToolContext) -> OutputT:
        raise NotImplementedError

    @property
    def effectful(self) -> bool:
        return any(action != "read" for action in self.metadata.actions)

    def effect_target(self, arguments: dict, context: ToolContext) -> str:
        return ""

    def effect_snapshot(self, arguments: dict, context: ToolContext) -> dict:
        return {}

    def effect_undo(self, effect: ToolEffect, context: ToolContext) -> bool:
        return False

    @classmethod
    def input_schema(cls) -> dict:
        return _strict_schema(cls.input_model.model_json_schema())

    @classmethod
    def output_schema(cls) -> dict:
        return _strict_schema(cls.output_model.model_json_schema())

    @classmethod
    def describe(cls) -> ToolDescriptor:
        return ToolDescriptor(
            metadata=cls.metadata,
            input_schema=cls.input_schema(),
            output_schema=cls.output_schema(),
        )

    async def invoke(self, arguments: dict, context: ToolContext) -> ToolEnvelope:
        try:
            value = self.input_model.model_validate(arguments)
        except ValidationError as exc:
            return ToolEnvelope(
                ok=False,
                error=ToolError(
                    code="tool.invalid_arguments",
                    message="tool arguments are invalid",
                    details={"errors": exc.errors(include_url=False)},
                ),
            )
        try:
            output = await self.execute(value, context)
        except Exception as exc:
            return ToolEnvelope(
                ok=False,
                error=ToolError(
                    code="tool.failed",
                    message=str(exc) or type(exc).__name__,
                ),
            )
        return ToolEnvelope(ok=True, data=output.model_dump(mode="json"))


def _strict_schema(schema: dict) -> dict:
    result = dict(schema)
    result.pop("title", None)
    if result.get("type") == "object":
        result["additionalProperties"] = False
    return result
