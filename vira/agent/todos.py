"""Run-scoped todo list for long agent tasks."""
from __future__ import annotations

import json
from typing import Any, Dict, List

from vira.agent.run_events import emit_run_event
from vira.identity.auth import database
from vira.tools.core import context as tool_context

MAX_ITEMS = 20
_STATUSES = {"pending", "in_progress", "done", "cancelled"}


def todo_spec() -> Dict[str, Any]:
    return {
        "name": "todo",
        "description": (
            "Track the current task as a short checklist. Use action=write to "
            "replace the list (at most 20 items, status pending/in_progress/"
            "done/cancelled), action=read to see it."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["read", "write"]},
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "content": {"type": "string"},
                            "status": {"type": "string"},
                        },
                        "required": ["content"],
                    },
                },
            },
            "required": ["action"],
        },
        "actions": ["read", "write"],
        "side_effects": "write",
    }


def _normalise(items: Any) -> List[Dict[str, str]]:
    if not isinstance(items, list):
        return []
    normalised = []
    for item in items[:MAX_ITEMS]:
        if isinstance(item, str):
            content, status = item, "pending"
        elif isinstance(item, dict):
            content = str(item.get("content") or "").strip()
            status = str(item.get("status") or "pending").strip().lower()
        else:
            continue
        if not content:
            continue
        normalised.append({
            "content": content[:500],
            "status": status if status in _STATUSES else "pending",
        })
    return normalised


def make_todo_tool():
    async def run_todo(params: Dict[str, Any]) -> str:
        run_id = tool_context.run_id.get()
        user_id = tool_context.caller_user_id.get()
        if not run_id:
            return "ERROR: todos need an active run"
        action = str(params.get("action") or "read").strip().lower()
        if action == "write":
            items = _normalise(params.get("items"))
            todos = database.replace_run_todos(run_id, user_id, items)
            emit_run_event(run_id, "todo", {"items": todos})
            return json.dumps({"items": todos}, ensure_ascii=False)
        if action == "read":
            todos = database.list_run_todos(run_id, user_id)
            return json.dumps({"items": todos}, ensure_ascii=False)
        return f"ERROR: unknown todo action '{action}'"
    return run_todo
