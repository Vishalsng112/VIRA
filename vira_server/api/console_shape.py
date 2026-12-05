"""Server-side response shaping for the bundled web console."""

from __future__ import annotations

import json
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

_LIST_FIELDS = {
    "/api/v1/agents": "agents",
    "/api/v1/approvals": "approvals",
    "/api/v1/runs": "runs",
    "/api/v1/conversations": "conversations",
    "/api/v1/devices": "devices",
    "/api/v1/knowledge/items": "items",
    "/api/v1/knowledge/search": "results",
    "/api/v1/rag/documents": "documents",
    "/api/v1/memories": "memories",
    "/api/v1/tools/calls": "tool_calls",
    "/api/v1/workflows": "workflows",
    "/api/v1/agent-schedules": "schedules",
    "/api/v1/workspaces": "workspaces",
    "/api/v1/admin/audit": "audit",
    "/api/v1/storage/objects": "objects",
}


def shape_payload(path: str, data: Any) -> Any:
    if isinstance(data, list):
        if path.endswith("/messages"):
            return {"messages": data}
        if path.endswith("/revisions"):
            return {"revisions": data}
        field = _LIST_FIELDS.get(path)
        if field is not None:
            if path == "/api/v1/devices":
                return {"devices": [_device(item) for item in data]}
            if path == "/api/v1/knowledge/items":
                return {"items": [_knowledge(item) for item in data]}
            if path == "/api/v1/knowledge/search":
                return {"results": [_search_result(item) for item in data]}
            if path == "/api/v1/rag/documents":
                return {"documents": [_document(item) for item in data]}
            if path == "/api/v1/memories":
                return {"memories": [_memory(item) for item in data]}
            if path == "/api/v1/approvals":
                return {"approvals": [_approval(item) for item in data]}
            return {field: data}
        if path == "/api/v1/models":
            active = next((item for item in data if item.get("default")), None)
            return {
                "models": data,
                "default_model": (active or (data[0] if data else {})).get("name", ""),
            }
    return data


def _approval(item: dict) -> dict:
    approval_id = item.get("approval_id") or item.get("id", "")
    resource = item.get("resource", "")
    return {
        **item,
        "id": approval_id,
        "tool_name": item.get("tool_name") or resource,
        "action": item.get("action", "execute"),
        "reason": item.get("reason") or f"Approval required for {resource}",
        "arguments": item.get("arguments", {}),
    }


def _knowledge(item: dict) -> dict:
    return {
        **item,
        "id": item.get("item_id") or item.get("id", ""),
        "created_at": item.get("created_at", ""),
        "updated_at": item.get("updated_at", ""),
    }


def _search_result(result: dict) -> dict:
    item = result.get("item") or {}
    return {**_knowledge(item), "score": result.get("score", 0), "origin": result.get("origin", "")}


def _document(item: dict) -> dict:
    return {
        **item,
        "id": item.get("document_id") or item.get("id", ""),
        "chunks": item.get("chunks", 0),
        "created_at": item.get("created_at", ""),
    }


def _memory(item: dict) -> dict:
    return {
        **item,
        "id": item.get("memory_id") or item.get("id", ""),
        "importance": item.get("importance", 0),
        "created_at": item.get("created_at", ""),
    }


def _device(device: dict) -> dict:
    return {
        **device,
        "display_name": device.get("name") or device.get("display_name", ""),
        "device_type": device.get("platform") or device.get("device_type", ""),
        "client_version": device.get("app_version") or device.get("client_version", ""),
        "os_version": device.get("os_version", ""),
        "access_role": device.get("access_role", "owner"),
    }


class WebConsoleShapeMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        if request.headers.get("x-vira-console") != "1":
            return response
        content_type = response.headers.get("content-type", "")
        if "application/json" not in content_type:
            return response
        body = b"".join([chunk async for chunk in response.body_iterator])
        headers = {
            key: value for key, value in response.headers.items()
            if key.lower() not in {"content-length", "content-type"}
        }
        try:
            data = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return Response(
                content=body,
                status_code=response.status_code,
                headers=headers,
                media_type=content_type,
            )
        shaped = shape_payload(request.url.path, data)
        if shaped is data:
            return Response(
                content=body,
                status_code=response.status_code,
                headers=headers,
                media_type=content_type,
            )
        return JSONResponse(
            shaped,
            status_code=response.status_code,
            headers=headers,
        )
