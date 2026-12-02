"""Aggregate durable run events into run metrics."""
from __future__ import annotations

from collections import Counter
from typing import Any, Dict

from vira.agent_runtime import run_store


def summarize(run_id: str, limit: int = 2000) -> Dict[str, Any]:
    events = run_store.list_events(run_id, 0, limit)
    counts = Counter(str(event.get("event_type") or "") for event in events)
    tool_ms = 0
    steps = 0
    completion_tokens = 0
    total_tokens = 0
    ttft_values = []
    tps_values = []
    for event in events:
        data = event.get("data") or {}
        if not isinstance(data, dict):
            continue
        event_type = event.get("event_type")
        if event_type == "tool_end":
            try:
                tool_ms += int(data.get("ms") or 0)
            except (TypeError, ValueError):
                pass
        elif event_type == "status":
            try:
                steps = max(steps, int(data.get("step") or 0))
            except (TypeError, ValueError):
                pass
        elif event_type == "metrics":
            try:
                completion_tokens += int(data.get("completion_tokens") or 0)
                total_tokens += int(data.get("total_tokens") or 0)
            except (TypeError, ValueError):
                pass
            if data.get("ttft_ms") is not None:
                ttft_values.append(int(data["ttft_ms"]))
            if data.get("tokens_per_second") is not None:
                tps_values.append(float(data["tokens_per_second"]))
    engine = "native" if (counts["assistant_delta"] or counts["metrics"]) else "text"
    return {
        "run_id": run_id,
        "engine": engine,
        "steps": steps,
        "tool_calls": counts["tool_end"],
        "tool_ms": tool_ms,
        "approvals": counts["approval_required"],
        "subagents": counts["subagent_started"],
        "compactions": counts["compaction"],
        "questions": counts["question"],
        "ttft_ms": min(ttft_values) if ttft_values else None,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "tokens_per_second": (round(sum(tps_values) / len(tps_values), 1)
                              if tps_values else 0),
        "events": len(events),
    }
