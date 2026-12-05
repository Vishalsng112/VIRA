"""Golden-query dataset loading and isolated evaluation."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import Field

from vira_server.core.contracts import StrictModel


class GoldenItem(StrictModel):
    key: str
    title: str
    content: str
    kind: str = "fact"


class GoldenQuery(StrictModel):
    id: str
    text: str
    expected: list[str] = Field(default_factory=list)


class GoldenDataset(StrictModel):
    version: int = 1
    name: str = "golden"
    items: list[GoldenItem]
    queries: list[GoldenQuery]


class ToolCase(StrictModel):
    id: str
    text: str
    expected: list[str] = Field(default_factory=list)


class ToolDataset(StrictModel):
    version: int = 1
    name: str = "tool-selection"
    cases: list[ToolCase]


def load_dataset(path: str | Path) -> GoldenDataset:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    dataset = GoldenDataset(**data)
    keys = [item.key for item in dataset.items]
    if len(keys) != len(set(keys)):
        raise ValueError("golden dataset item keys must be unique")
    known = set(keys)
    for query in dataset.queries:
        missing = set(query.expected) - known
        if missing:
            raise ValueError(
                f"query {query.id} references unknown items: {sorted(missing)}"
            )
    return dataset


def load_tool_dataset(path: str | Path) -> ToolDataset:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    dataset = ToolDataset(**data)
    for case in dataset.cases:
        if not case.expected:
            raise ValueError(f"tool case {case.id} has no expected tools")
    return dataset
