#!/usr/bin/env python3
"""In-memory mock of the frozen /app/v1 contract for client development."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, File, Header, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse

TOKEN = "mock-token"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def page(items: list[Any]) -> dict[str, Any]:
    return {"items": items, "next_cursor": None}


def user() -> dict[str, Any]:
    return {
        "user_id": 1,
        "public_id": "mock-user",
        "username": "mock",
        "roles": ["admin"],
        "organization_ids": [],
    }


def require_token(authorization: str) -> None:
    token = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
    if token != TOKEN:
        raise HTTPException(status_code=401, detail={
            "error": {"code": "auth.invalid", "message": "authentication required"}
        })


app = FastAPI(title="VIRA Client API Mock", version="1.0.0")
conversations: dict[str, dict[str, Any]] = {}
messages: dict[str, list[dict[str, Any]]] = {}
runs: dict[str, dict[str, Any]] = {}


@app.get("/livez")
def livez() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/app/v1/auth/login")
def login(body: dict[str, Any]) -> dict[str, Any]:
    return {
        "access_token": TOKEN,
        "token_type": "bearer",
        "expires_at": "2099-01-01T00:00:00+00:00",
        "user": user(),
    }


@app.get("/app/v1/auth/me")
def me(authorization: str = Header(default="")) -> dict[str, Any]:
    require_token(authorization)
    return user()


@app.get("/app/v1/bootstrap")
def bootstrap(authorization: str = Header(default="")) -> dict[str, Any]:
    require_token(authorization)
    return {
        "server": {"version": "mock", "protocol": "app-v1", "environment": "mock"},
        "user": user(),
        "organization": None,
        "agents": [
            {
                "name": item["name"],
                "description": item["description"],
                "prompt": item["prompt"],
                "mode": item["mode"],
                "policy": item["policy"],
                "max_steps": item["max_steps"],
                "max_tokens": item["max_tokens"],
                "model": item["model"],
                "tools": item["tools"],
                "hidden": item["hidden"],
                "strategy": item["strategy"],
                "user_id": item["user_id"],
            }
            for item in agents(authorization)["items"]
        ],
        "workspaces": workspaces(authorization)["items"],
        "models": {"default_model": "echo", "models": []},
        "capabilities": {
            "chat": True,
            "dev_environment": True,
            "knowledge": True,
            "devices": True,
            "admin": True,
            "notifications": True,
            "uploads": True,
            "approvals": True,
        },
    }


@app.get("/app/v1/agents")
def agents(authorization: str = Header(default="")) -> dict[str, Any]:
    require_token(authorization)
    return page([{
        "agent_id": "chat",
        "name": "chat",
        "description": "Mock assistant",
        "prompt": "You are a mock assistant.",
        "mode": "primary",
        "policy": "chat",
        "max_steps": 8,
        "max_tokens": 512,
        "model": "echo",
        "tools": [],
        "hidden": False,
        "strategy": "react",
        "user_id": None,
    }])


@app.get("/app/v1/conversations")
def list_conversations(authorization: str = Header(default="")) -> dict[str, Any]:
    require_token(authorization)
    return page(list(conversations.values()))


@app.post("/app/v1/conversations")
def create_conversation(body: dict[str, Any]) -> dict[str, Any]:
    conversation_id = str(uuid.uuid4())
    item = {
        "conversation_id": conversation_id,
        "agent_id": body.get("agent_id", "chat"),
        "title": body.get("title", "Mock conversation"),
        "updated_at": now(),
        "last_message_preview": "",
        "archived": False,
    }
    conversations[conversation_id] = item
    messages[conversation_id] = []
    return item


@app.get("/app/v1/conversations/{conversation_id}/messages")
def list_messages(
    conversation_id: str,
    authorization: str = Header(default=""),
) -> dict[str, Any]:
    require_token(authorization)
    return page(list(reversed(messages.get(conversation_id, []))))


@app.post("/app/v1/conversations/{conversation_id}/messages")
def send_message(
    conversation_id: str,
    body: dict[str, Any],
    authorization: str = Header(default=""),
) -> dict[str, Any]:
    require_token(authorization)
    user_message = {
        "message_id": str(uuid.uuid4()),
        "role": "user",
        "content": body["content"],
        "created_at": now(),
        "run_id": None,
        "attachments": [],
    }
    messages.setdefault(conversation_id, []).append(user_message)
    run_id = str(uuid.uuid4())
    runs[run_id] = {"conversation_id": conversation_id, "content": body["content"]}
    return {
        "message_id": user_message["message_id"],
        "run_id": run_id,
        "stream_url": f"/app/v1/runs/{run_id}/stream",
        "status": "queued",
    }


@app.get("/app/v1/runs/{run_id}/stream")
def stream_run(
    run_id: str,
    authorization: str = Header(default=""),
) -> StreamingResponse:
    require_token(authorization)
    if run_id not in runs:
        raise HTTPException(status_code=404, detail="run not found")

    def events():
        text = f"Echo: {runs[run_id]['content']}"
        messages.setdefault(runs[run_id]["conversation_id"], []).append({
            "message_id": str(uuid.uuid4()),
            "role": "assistant",
            "content": text,
            "created_at": now(),
            "run_id": run_id,
            "attachments": [],
        })
        frames = [
            (1, "run.started", {"agent": "chat", "strategy": "react"}),
            (2, "assistant.delta", {"text": text}),
            (3, "run.finished", {"text": text}),
        ]
        for sequence, event, payload in frames:
            data = {
                "sequence": sequence,
                "type": event,
                "run_id": run_id,
                "payload": payload,
            }
            yield (
                f"id: {sequence}\n"
                f"event: {event}\n"
                f"data: {json.dumps(data)}\n\n"
            )

    return StreamingResponse(events(), media_type="text/event-stream")


workspaces_store: dict[str, dict[str, Any]] = {
    "mock-workspace": {
        "workspace_id": "mock-workspace",
        "name": "Mock workspace",
        "owner_user_id": 1,
        "organization_id": None,
    }
}
workspace_files: dict[str, dict[str, str]] = {
    "mock-workspace": {
        "README.md": "# Mock workspace\n",
        "app.py": "print('hello')\n",
    }
}
workspace_snapshots: dict[str, list[dict[str, Any]]] = {"mock-workspace": []}
workspace_jobs: dict[str, dict[str, Any]] = {}
environment_states: dict[str, str] = {"mock-workspace": "stopped"}


def workspace_summary(workspace_id: str) -> dict[str, Any]:
    workspace = workspaces_store[workspace_id]
    files = workspace_files.get(workspace_id, {})
    total = sum(len(value) for value in files.values())
    return {
        **workspace,
        "usage": {
            "files": len(files),
            "bytes": total,
            "quota": 536870912,
            "percent": 0.0,
        },
        "environment": {
            "state": environment_states.get(workspace_id, "stopped"),
            "image": "python:3.12-slim",
            "network_enabled": True,
            "started_at": "",
            "last_error": "",
        },
    }


@app.get("/app/v1/workspaces")
def workspaces(authorization: str = Header(default="")) -> dict[str, Any]:
    require_token(authorization)
    return page([workspace_summary(key) for key in workspaces_store])


@app.post("/app/v1/workspaces")
def create_workspace(body: dict[str, Any]) -> dict[str, Any]:
    workspace_id = str(uuid.uuid4())
    workspaces_store[workspace_id] = {
        "workspace_id": workspace_id,
        "name": body.get("name", "Workspace"),
        "owner_user_id": 1,
        "organization_id": body.get("organization_id"),
    }
    workspace_files[workspace_id] = {}
    workspace_snapshots[workspace_id] = []
    environment_states[workspace_id] = "stopped"
    return workspace_summary(workspace_id)


@app.get("/app/v1/workspaces/{workspace_id}")
def get_workspace(workspace_id: str) -> dict[str, Any]:
    if workspace_id not in workspaces_store:
        raise HTTPException(status_code=404, detail="workspace not found")
    return workspace_summary(workspace_id)


@app.patch("/app/v1/workspaces/{workspace_id}")
def rename_workspace(workspace_id: str, body: dict[str, Any]) -> dict[str, Any]:
    if workspace_id not in workspaces_store:
        raise HTTPException(status_code=404, detail="workspace not found")
    workspaces_store[workspace_id]["name"] = body.get("name", "")
    return workspace_summary(workspace_id)


@app.delete("/app/v1/workspaces/{workspace_id}")
def delete_workspace(workspace_id: str) -> dict[str, bool]:
    workspaces_store.pop(workspace_id, None)
    workspace_files.pop(workspace_id, None)
    workspace_snapshots.pop(workspace_id, None)
    return {"deleted": True}


@app.get("/app/v1/workspaces/{workspace_id}/files")
def workspace_files_list(workspace_id: str) -> dict[str, Any]:
    files = workspace_files.get(workspace_id, {})
    return page([
        {
            "path": path,
            "name": path,
            "kind": "file",
            "size": len(content),
        }
        for path, content in files.items()
    ])


@app.get("/app/v1/workspaces/{workspace_id}/file")
def read_workspace_file(workspace_id: str, path: str = Query(...)) -> dict[str, Any]:
    content = workspace_files.get(workspace_id, {}).get(path)
    if content is None:
        raise HTTPException(status_code=404, detail="file not found")
    return {"path": path, "content": content, "size": len(content), "truncated": False}


@app.put("/app/v1/workspaces/{workspace_id}/file")
def write_workspace_file(workspace_id: str, body: dict[str, Any]) -> dict[str, Any]:
    path = body["path"]
    content = body.get("content", "")
    workspace_files.setdefault(workspace_id, {})[path] = content
    return {"path": path, "content": content, "size": len(content), "truncated": False}


@app.delete("/app/v1/workspaces/{workspace_id}/file")
def delete_workspace_file(workspace_id: str, path: str = Query(...)) -> dict[str, bool]:
    workspace_files.get(workspace_id, {}).pop(path, None)
    return {"deleted": True}


@app.get("/app/v1/workspaces/{workspace_id}/environment")
def get_environment(workspace_id: str) -> dict[str, Any]:
    return workspace_summary(workspace_id)["environment"]


@app.post("/app/v1/workspaces/{workspace_id}/environment/start")
def start_environment(workspace_id: str) -> dict[str, Any]:
    environment_states[workspace_id] = "running"
    return workspace_summary(workspace_id)["environment"]


@app.post("/app/v1/workspaces/{workspace_id}/environment/stop")
def stop_environment(workspace_id: str) -> dict[str, Any]:
    environment_states[workspace_id] = "stopped"
    return workspace_summary(workspace_id)["environment"]


@app.post("/app/v1/workspaces/{workspace_id}/environment/reset")
def reset_environment(workspace_id: str) -> dict[str, Any]:
    environment_states[workspace_id] = "running"
    return workspace_summary(workspace_id)["environment"]


@app.post("/app/v1/workspaces/{workspace_id}/environment/exec")
def exec_command(workspace_id: str, body: dict[str, Any]) -> dict[str, Any]:
    job_id = str(uuid.uuid4())
    workspace_jobs[job_id] = {
        "workspace_id": workspace_id,
        "command": body.get("command", ""),
    }
    return {"job_id": job_id, "status": "running"}


@app.get("/app/v1/workspaces/{workspace_id}/environment/jobs/{job_id}/stream")
def stream_job(workspace_id: str, job_id: str) -> StreamingResponse:
    job = workspace_jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")

    def events():
        output = f"$ {job['command']}\nhello from mock\n"
        yield f"event: stdout\ndata: {json.dumps({'text': output})}\n\n"
        done = {
            "job_id": job_id,
            "status": "succeeded",
            "exit_code": 0,
            "truncated": False,
        }
        yield f"event: done\ndata: {json.dumps(done)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


@app.post("/app/v1/workspaces/{workspace_id}/environment/jobs/{job_id}/cancel")
def cancel_job(workspace_id: str, job_id: str) -> dict[str, bool]:
    return {"cancelled": True}


@app.get("/app/v1/workspaces/{workspace_id}/environment/snapshots")
def list_snapshots(workspace_id: str) -> dict[str, Any]:
    items = [
        {key: value for key, value in item.items() if key != "files"}
        for item in workspace_snapshots.get(workspace_id, [])
    ]
    return page(items)


@app.post("/app/v1/workspaces/{workspace_id}/environment/snapshots")
def create_snapshot(workspace_id: str, body: dict[str, Any]) -> dict[str, Any]:
    snapshot = {
        "snapshot_id": str(uuid.uuid4()),
        "workspace_id": workspace_id,
        "user_id": 1,
        "label": body.get("label", ""),
        "created_at": now(),
        "files": dict(workspace_files.get(workspace_id, {})),
    }
    workspace_snapshots.setdefault(workspace_id, []).append(snapshot)
    return {key: value for key, value in snapshot.items() if key != "files"}


@app.post(
    "/app/v1/workspaces/{workspace_id}/environment/snapshots/{snapshot_id}/restore"
)
def restore_snapshot(workspace_id: str, snapshot_id: str) -> dict[str, bool]:
    for snapshot in workspace_snapshots.get(workspace_id, []):
        if snapshot["snapshot_id"] == snapshot_id:
            workspace_files[workspace_id] = dict(snapshot["files"])
            return {"restored": True}
    raise HTTPException(status_code=404, detail="snapshot not found")


@app.delete("/app/v1/workspaces/{workspace_id}/environment/snapshots/{snapshot_id}")
def delete_snapshot(workspace_id: str, snapshot_id: str) -> dict[str, bool]:
    items = workspace_snapshots.get(workspace_id, [])
    workspace_snapshots[workspace_id] = [
        item for item in items if item["snapshot_id"] != snapshot_id
    ]
    return {"deleted": True}


knowledge_items_store: list[dict[str, Any]] = [
    {
        "item_id": "item-1",
        "title": "Refund policy",
        "excerpt": "Refunds within thirty days.",
        "scope": "personal",
        "kind": "fact",
        "status": "verified",
        "updated_at": now(),
    },
    {
        "item_id": "item-2",
        "title": "Deploy steps",
        "excerpt": "Build then deploy.",
        "scope": "agent",
        "kind": "procedure",
        "status": "verified",
        "updated_at": now(),
    },
]
knowledge_documents_store: list[dict[str, Any]] = [
    {
        "document_id": "doc-1",
        "title": "Mock handbook",
        "source": "upload",
        "version": 1,
        "chunk_count": 4,
        "organization_id": None,
    }
]
device_store: list[dict[str, Any]] = [
    {
        "device_id": "device-1",
        "user_id": 1,
        "name": "Mock laptop",
        "platform": "linux",
        "app_version": "0.8.0",
        "status": "active",
        "capabilities": ["device_status", "screen_session"],
        "visibility": "private",
        "last_seen_at": now(),
    }
]
device_consent: dict[str, dict[str, bool]] = {
    "device-1": {"app_usage": True, "screen_session": False}
}
pairing_store: dict[str, dict[str, Any]] = {}
command_store: list[dict[str, Any]] = []


@app.get("/app/v1/knowledge/search")
def knowledge_search(
    q: str = Query(...),
    scopes: str = Query(default=""),
    kinds: str = Query(default=""),
    authorization: str = Header(default=""),
) -> dict[str, Any]:
    require_token(authorization)
    selected = [
        item for item in knowledge_items_store
        if q.lower() in item["title"].lower()
        or q.lower() in item["excerpt"].lower()
    ]
    if not selected:
        selected = knowledge_items_store[:1]
    return page([
        {**item, "score": 0.75, "origin": "knowledge"}
        for item in selected
    ])


@app.get("/app/v1/knowledge/items")
def knowledge_items(authorization: str = Header(default="")) -> dict[str, Any]:
    require_token(authorization)
    return page(list(knowledge_items_store))


@app.post("/app/v1/knowledge/items")
def create_knowledge(body: dict[str, Any]) -> dict[str, Any]:
    item = {
        "item_id": str(uuid.uuid4()),
        "title": body.get("title") or body.get("content", "")[:60],
        "excerpt": body.get("content", ""),
        "scope": body.get("scope", "personal"),
        "kind": body.get("kind", "note"),
        "status": "proposed",
        "updated_at": now(),
    }
    knowledge_items_store.append(item)
    return item


@app.patch("/app/v1/knowledge/items/{item_id}")
def update_knowledge(item_id: str, body: dict[str, Any]) -> dict[str, Any]:
    for item in knowledge_items_store:
        if item["item_id"] == item_id:
            item["excerpt"] = body.get("content", item["excerpt"])
            item["status"] = "verified"
            item["updated_at"] = now()
            return item
    raise HTTPException(status_code=404, detail="item not found")


@app.delete("/app/v1/knowledge/items/{item_id}")
def deprecate_knowledge(item_id: str) -> dict[str, bool]:
    knowledge_items_store[:] = [
        item for item in knowledge_items_store if item["item_id"] != item_id
    ]
    return {"deprecated": True}


@app.get("/app/v1/knowledge/items/{item_id}/revisions")
def knowledge_revisions(item_id: str) -> dict[str, Any]:
    return page([])


@app.post("/app/v1/knowledge/items/{item_id}/rollback/{version}")
def knowledge_rollback(item_id: str, version: int) -> dict[str, Any]:
    for item in knowledge_items_store:
        if item["item_id"] == item_id:
            return item
    raise HTTPException(status_code=404, detail="item not found")


@app.post("/app/v1/knowledge/items/{item_id}/feedback")
def knowledge_feedback(item_id: str, body: dict[str, Any]) -> dict[str, bool]:
    return {"recorded": True}


@app.post("/app/v1/knowledge/items/{item_id}/promote")
def knowledge_promote(item_id: str, body: dict[str, Any]) -> dict[str, bool]:
    return {"promoted": True}


@app.get("/app/v1/knowledge/documents")
def knowledge_documents(authorization: str = Header(default="")) -> dict[str, Any]:
    require_token(authorization)
    return page(list(knowledge_documents_store))


@app.post("/app/v1/knowledge/documents/upload")
async def upload_document(
    file: UploadFile = File(...),
    title: str = Query(default=""),
    source: str = Query(default=""),
    organization_id: str = Query(default=""),
) -> dict[str, Any]:
    contents = await file.read()
    document = {
        "document_id": str(uuid.uuid4()),
        "title": title or file.filename or "upload",
        "source": source or "upload",
        "version": 1,
        "chunk_count": max(1, len(contents) // 512),
        "organization_id": organization_id or None,
    }
    knowledge_documents_store.append(document)
    return document


@app.delete("/app/v1/knowledge/documents/{document_id}")
def delete_document(document_id: str) -> dict[str, bool]:
    knowledge_documents_store[:] = [
        item for item in knowledge_documents_store
        if item["document_id"] != document_id
    ]
    return {"deleted": True}


@app.get("/app/v1/devices")
def devices(authorization: str = Header(default="")) -> dict[str, Any]:
    require_token(authorization)
    return page(list(device_store))


@app.post("/app/v1/devices/pairing")
def create_pairing(body: dict[str, Any]) -> dict[str, Any]:
    pairing_id = str(uuid.uuid4())
    session = {
        "pairing_id": pairing_id,
        "user_id": 1,
        "code": uuid.uuid4().hex[:6].upper(),
        "expires_at": "2099-01-01T00:00:00+00:00",
        "status": "pending",
        "qr_payload": f"vira://pair?code={pairing_id}",
    }
    pairing_store[pairing_id] = session
    return session


@app.post("/app/v1/devices/pairing/claim")
def claim_pairing(body: dict[str, Any]) -> dict[str, Any]:
    device_id = str(uuid.uuid4())
    device = {
        "device_id": device_id,
        "user_id": 1,
        "name": body.get("name", "Device"),
        "platform": body.get("platform", "unknown"),
        "app_version": body.get("app_version", ""),
        "status": "active",
        "capabilities": body.get("capabilities", []),
        "visibility": "private",
        "last_seen_at": now(),
    }
    device_store.append(device)
    device_consent[device_id] = {}
    return {"device": device, "credential": f"credential-{device_id}"}


@app.get("/app/v1/devices/pairing/{pairing_id}")
def get_pairing(pairing_id: str) -> dict[str, Any]:
    if pairing_id not in pairing_store:
        raise HTTPException(status_code=404, detail="pairing not found")
    return pairing_store[pairing_id]


@app.delete("/app/v1/devices/pairing/{pairing_id}")
def cancel_pairing(pairing_id: str) -> dict[str, bool]:
    pairing_store.pop(pairing_id, None)
    return {"cancelled": True}


@app.get("/app/v1/devices/{device_id}")
def get_device(device_id: str) -> dict[str, Any]:
    for device in device_store:
        if device["device_id"] == device_id:
            return device
    raise HTTPException(status_code=404, detail="device not found")


@app.patch("/app/v1/devices/{device_id}")
def update_device(device_id: str, body: dict[str, Any]) -> dict[str, Any]:
    device = get_device(device_id)
    device["name"] = body.get("name") or device["name"]
    device["visibility"] = body.get("visibility") or device["visibility"]
    return device


@app.delete("/app/v1/devices/{device_id}")
def revoke_device(device_id: str) -> dict[str, bool]:
    device_store[:] = [
        device for device in device_store if device["device_id"] != device_id
    ]
    return {"revoked": True}


@app.get("/app/v1/devices/{device_id}/insights")
def device_insights(device_id: str, days: int = Query(default=30)) -> dict[str, Any]:
    return page([
        {
            "device_id": device_id,
            "day": "2026-12-05",
            "focus_minutes": 90,
            "screen_minutes": 120,
            "event_count": 12,
            "summary": "Focused morning",
            "top_event_types": ["app_usage"],
        }
    ])


@app.get("/app/v1/devices/{device_id}/trend")
def device_trend(device_id: str, days: int = Query(default=30)) -> dict[str, Any]:
    return page([
        {
            "day": "2026-12-05",
            "focus_minutes": 90,
            "screen_minutes": 120,
            "event_count": 12,
        }
    ])


@app.get("/app/v1/devices/{device_id}/consent")
def device_consent_list(device_id: str) -> dict[str, Any]:
    return page([
        {
            "device_id": device_id,
            "event_type": event_type,
            "granted": granted,
            "updated_at": now(),
        }
        for event_type, granted in device_consent.get(device_id, {}).items()
    ])


@app.post("/app/v1/devices/{device_id}/consent")
def device_consent_set(device_id: str, body: dict[str, Any]) -> dict[str, Any]:
    event_type = body["event_type"]
    granted = bool(body.get("granted"))
    device_consent.setdefault(device_id, {})[event_type] = granted
    return {
        "device_id": device_id,
        "event_type": event_type,
        "granted": granted,
        "updated_at": now(),
    }


@app.get("/app/v1/devices/{device_id}/commands")
def device_commands(device_id: str) -> dict[str, Any]:
    return page([
        command for command in command_store if command["device_id"] == device_id
    ])


@app.post("/app/v1/devices/{device_id}/commands")
def create_device_command(device_id: str, body: dict[str, Any]) -> dict[str, Any]:
    command = {
        "command_id": str(uuid.uuid4()),
        "device_id": device_id,
        "command_type": body.get("command_type", ""),
        "payload": body.get("payload", {}),
        "status": "queued",
        "result": "",
        "created_at": now(),
        "acknowledged_at": "",
    }
    command_store.append(command)
    return command


notification_store: list[dict[str, Any]] = [
    {
        "notification_id": "notif-1",
        "user_id": 1,
        "title": "Run finished",
        "body": "Open vira://device/device-1 for details.",
        "read": False,
        "delivered": True,
        "delivery_detail": "",
    }
]


@app.get("/app/v1/notifications")
def notifications(authorization: str = Header(default="")) -> dict[str, Any]:
    require_token(authorization)
    return page(list(notification_store))


@app.post("/app/v1/notifications/{notification_id}/read")
def mark_notification_read(notification_id: str) -> dict[str, bool]:
    for item in notification_store:
        if item["notification_id"] == notification_id:
            item["read"] = True
    return {"read": True}


@app.get("/app/v1/inbox")
def inbox(authorization: str = Header(default="")) -> dict[str, Any]:
    require_token(authorization)
    return page([{
        "message_id": "inbox-1",
        "sender_id": "agent",
        "recipient_id": "1",
        "content": "Daily summary ready.",
        "created_at": now(),
    }])


@app.get("/app/v1/account")
def account(authorization: str = Header(default="")) -> dict[str, Any]:
    require_token(authorization)
    return {"user": user(), "server_version": "mock"}


@app.post("/app/v1/account/password")
def change_password(body: dict[str, Any]) -> dict[str, bool]:
    return {"changed": True}


@app.post("/app/v1/account/sessions/revoke-all")
def revoke_all_sessions(body: dict[str, Any]) -> dict[str, int]:
    return {"revoked": 1}


@app.get("/app/v1/account/export")
def export_account(authorization: str = Header(default="")) -> dict[str, Any]:
    require_token(authorization)
    return {"identity": {"username": "mock"}}


@app.delete("/app/v1/account")
def delete_account() -> dict[str, int]:
    return {"accounts": 1}


@app.get("/admin/v1/users")
def admin_users(authorization: str = Header(default="")) -> dict[str, Any]:
    require_token(authorization)
    return page([{
        "user_id": 1,
        "public_id": "mock-user",
        "username": "mock",
        "role": "admin",
        "status": "active",
    }])


@app.post("/admin/v1/users")
def admin_create_user(body: dict[str, Any]) -> dict[str, Any]:
    return {
        "user_id": 2,
        "public_id": str(uuid.uuid4()),
        "username": body.get("username", "user"),
        "role": body.get("role", "user"),
        "status": "active",
    }


@app.patch("/admin/v1/users/{public_id}")
def admin_update_user(public_id: str, body: dict[str, Any]) -> dict[str, Any]:
    return {
        "user_id": 2,
        "public_id": public_id,
        "username": "user",
        "role": body.get("role") or "user",
        "status": body.get("status") or "active",
    }


@app.delete("/admin/v1/users/{public_id}")
def admin_delete_user(public_id: str) -> dict[str, bool]:
    return {"deleted": True}


@app.get("/admin/v1/organizations")
def admin_organizations() -> dict[str, Any]:
    return page([])


@app.get("/admin/v1/audit")
def admin_audit() -> dict[str, Any]:
    return page([])


@app.get("/admin/v1/operations/health")
def admin_operations_health() -> dict[str, Any]:
    return {"state": "healthy"}


@app.get("/admin/v1/operations/jobs")
def admin_jobs() -> dict[str, Any]:
    return page([])


@app.get("/admin/v1/knowledge/health")
def admin_knowledge_health() -> dict[str, Any]:
    return {"items": len(knowledge_items_store)}


@app.get("/admin/v1/knowledge/evaluations")
def admin_knowledge_evaluations() -> list[dict[str, Any]]:
    return []


@app.post("/admin/v1/knowledge/reindex")
def admin_knowledge_reindex(body: dict[str, Any]) -> dict[str, Any]:
    return {"documents": len(knowledge_documents_store)}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8090)
