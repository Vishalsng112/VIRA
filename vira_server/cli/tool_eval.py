"""CLI for model tool-selection evaluation."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from vira_server.integrations.contracts import (
    LLMMessage,
    LLMRequest,
    LLMRole,
    LLMToolSpec,
)
from vira_server.integrations.providers import build_provider_registry
from vira_server.knowledge.golden import ToolDataset, load_tool_dataset
from vira_server.platform.settings import ServerSettings, load_settings
from vira_server.tools.packs import dev


def _specs() -> list[LLMToolSpec]:
    specs = []
    for tool_type in (dev.ExecTool, dev.ReadTool, dev.WriteTool, dev.ListTool,
                      dev.SnapshotTool, dev.RestoreTool, dev.ResetTool):
        specs.append(LLMToolSpec(
            name=tool_type.metadata.name,
            description=tool_type.metadata.description,
            parameters=tool_type.input_model.model_json_schema(),
        ))
    return specs


async def _run(settings: ServerSettings, dataset: ToolDataset) -> dict:
    registry = build_provider_registry(settings)
    specs = _specs()
    details = []
    correct = 0
    for case in dataset.cases:
        response = await registry.chat(LLMRequest(
            model=registry.default_model(),
            messages=[
                LLMMessage(
                    role=LLMRole.SYSTEM,
                    content=(
                        "You are VIRA. Choose exactly one development tool for "
                        "the user's request. Do not answer directly."
                    ),
                ),
                LLMMessage(role=LLMRole.USER, content=case.text),
            ],
            tools=specs,
            temperature=0.0,
            max_tokens=256,
        ), provider_name=registry.default_name())
        chosen = [
            str(call.get("name") or "")
            for call in response.tool_calls
        ]
        hit = bool(set(chosen) & set(case.expected))
        correct += 1 if hit else 0
        details.append({
            "id": case.id,
            "text": case.text,
            "expected": case.expected,
            "chosen": chosen,
            "passed": hit,
        })
    return {
        "dataset": dataset.name,
        "version": dataset.version,
        "cases": len(dataset.cases),
        "accuracy": round(correct / len(dataset.cases), 4) if dataset.cases else 0.0,
        "model": registry.default_model(),
        "details": details,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vira-server tool-eval")
    parser.add_argument("--config", default=None)
    parser.add_argument(
        "--dataset",
        default=str(
            Path(__file__).parent.parent / "knowledge" / "data" / "tool_queries.json"
        ),
    )
    parser.add_argument("--min-accuracy", type=float, default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    dataset = load_tool_dataset(args.dataset)
    metrics = asyncio.run(_run(load_settings(args.config), dataset))
    if args.json:
        print(json.dumps(metrics, indent=2, sort_keys=True))
    else:
        print(
            f"{metrics['dataset']} v{metrics['version']} "
            f"accuracy={metrics['accuracy']} model={metrics['model']}"
        )
        for item in metrics["details"]:
            print(
                f"{'PASS' if item['passed'] else 'FAIL'} {item['id']}: "
                f"expected {item['expected']} got {item['chosen']}"
            )
    if args.min_accuracy is not None and metrics["accuracy"] < args.min_accuracy:
        return 1
    return 0
