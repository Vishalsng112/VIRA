"""Deterministic fallback plan construction."""

from __future__ import annotations


def build_plan(message: str, tools: tuple[str, ...] = ()) -> list[str]:
    plan = ["Understand the request"]
    if tools:
        plan.append("Select relevant tools")
    plan.append("Produce and verify the answer")
    if len(message) > 400:
        plan.insert(1, "Break the request into smaller steps")
    return plan
