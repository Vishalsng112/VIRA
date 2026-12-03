"""Interactive questions that pause one run for a human answer."""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Dict, List

from vira.agent.run_events import emit_run_event
from vira.identity.auth import database
from vira.tools.core import context as tool_context

MAX_TIMEOUT = 900


def question_spec() -> Dict[str, Any]:
    return {
        "name": "question",
        "description": (
            "Ask the user one clarifying question and wait for the answer. "
            "Use options for a small choice list; the user can always type a "
            "free-form answer. Returns the answer, or an error on timeout."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "header": {"type": "string"},
                "prompt": {"type": "string"},
                "options": {
                    "type": "array",
                    "items": {
                        "anyOf": [
                            {"type": "string"},
                            {"type": "object", "properties": {
                                "label": {"type": "string"},
                                "description": {"type": "string"},
                            }, "required": ["label"]},
                        ]
                    },
                },
                "multiple": {"type": "boolean"},
                "timeout": {"type": "number"},
            },
            "required": ["prompt"],
        },
        "actions": ["read"],
        "side_effects": "read",
    }


def _options(raw: Any) -> List[Dict[str, str]]:
    result: List[Dict[str, str]] = []
    for item in (raw or [])[:8]:
        if isinstance(item, str):
            label = item.strip()
            description = ""
        elif isinstance(item, dict):
            label = str(item.get("label") or item.get("value") or "").strip()
            description = str(item.get("description") or "").strip()
        else:
            continue
        if label:
            result.append({"label": label[:120], "description": description[:300]})
    return result


def make_question_tool(default_timeout: float = 300.0,
                       poll_seconds: float = 0.25):
    async def run_question(params: Dict[str, Any]) -> str:
        run_id = tool_context.run_id.get()
        user_id = tool_context.caller_user_id.get()
        if not run_id:
            return "ERROR: questions need an active run"
        prompt = str(params.get("prompt") or "").strip()
        if not prompt:
            return "ERROR: 'prompt' is required"
        try:
            timeout = float(params.get("timeout") or default_timeout)
        except (TypeError, ValueError):
            timeout = default_timeout
        timeout = min(max(1.0, timeout), MAX_TIMEOUT)
        question = database.create_question(
            run_id, user_id, str(params.get("header") or ""), prompt,
            _options(params.get("options")), bool(params.get("multiple")),
            ttl_seconds=int(timeout),
        )
        question_id = str(question.get("id") or "")
        emit_run_event(run_id, "question", {
            "question_id": question_id,
            "header": question.get("header"),
            "prompt": question.get("prompt"),
            "options": question.get("options") or [],
            "multiple": question.get("multiple", False),
            "expires_at": question.get("expires_at"),
        })
        deadline = time.monotonic() + timeout
        poll = max(0.05, float(poll_seconds))
        try:
            while time.monotonic() < deadline:
                current = database.get_question(question_id)
                if current is None:
                    return "ERROR: question disappeared"
                if current.get("status") == "answered":
                    emit_run_event(run_id, "question_answered", {
                        "question_id": question_id,
                        "answer": current.get("answer"),
                    })
                    return json.dumps({
                        "status": "answered",
                        "answer": current.get("answer"),
                    }, ensure_ascii=False)
                if current.get("status") != "pending":
                    return "ERROR: question was cancelled or expired"
                await asyncio.sleep(poll)
            database.close_question(question_id, "expired")
            emit_run_event(run_id, "question_expired", {"question_id": question_id})
            return "ERROR: the user did not answer before the timeout"
        except asyncio.CancelledError:
            database.close_question(question_id, "cancelled")
            emit_run_event(run_id, "question_cancelled", {"question_id": question_id})
            raise
    return run_question
