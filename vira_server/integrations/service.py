"""Generated artifact execution, notification delivery and update checks."""

from __future__ import annotations

from typing import Awaitable, Callable

import httpx

from vira_server.core.contracts import NotFoundError, ValidationError
from vira_server.integrations.contracts import (
    GeneratedArtifactExecuteResult,
    Notification,
    NotificationCreateRequest,
    UpdateInfo,
)
from vira_server.integrations.store import (
    GeneratedArtifactStore,
    NotificationStore,
    UpdateStore,
)
from vira_server.platform.clock import iso_now
from vira_server.platform.settings import ServerSettings
from vira_server.tools.contracts import ToolCall, ToolContext


class GeneratedArtifactService:
    def __init__(self, store: GeneratedArtifactStore, executor=None) -> None:
        self.store = store
        self.executor = executor

    async def execute(
        self,
        artifact_id: str,
        payload: dict,
        context: ToolContext,
    ) -> GeneratedArtifactExecuteResult:
        artifact = self.store.get(artifact_id)
        if artifact is None:
            raise NotFoundError("generated artifact not found")
        if artifact.status not in {"approved", "enabled"}:
            raise ValidationError("generated artifact is not approved")
        if artifact.kind in {"prompt", "agent"}:
            template = str(artifact.spec.get("template") or artifact.spec.get("prompt") or "")
            rendered = template
            for key, value in payload.items():
                rendered = rendered.replace("{{" + str(key) + "}}", str(value))
            return GeneratedArtifactExecuteResult(
                artifact_id=artifact_id,
                status=artifact.status,
                output={"text": rendered, "spec": artifact.spec},
            )
        if artifact.kind == "tool":
            if self.executor is None or context.principal is None:
                raise ValidationError("tool artifacts require a tool executor")
            tool_name = str(artifact.spec.get("tool") or "")
            if not tool_name:
                raise ValidationError("tool artifact requires a tool name")
            arguments = dict(artifact.spec.get("arguments") or {})
            arguments.update(payload)
            result = await self.executor.execute(
                ToolCall(
                    call_id=f"artifact-{artifact_id}",
                    name=tool_name,
                    arguments=arguments,
                ),
                context,
            )
            return GeneratedArtifactExecuteResult(
                artifact_id=artifact_id,
                status=artifact.status,
                output={
                    "ok": result.envelope.ok,
                    "data": result.envelope.data,
                    "error": result.envelope.error.model_dump()
                    if result.envelope.error else None,
                },
            )
        raise ValidationError(f"unsupported generated artifact kind: {artifact.kind}")


Poster = Callable[[str, dict, dict[str, str]], Awaitable[tuple[int, str]]]


class NotificationService:
    def __init__(
        self,
        store: NotificationStore,
        settings: ServerSettings,
        poster: Poster | None = None,
    ) -> None:
        self.store = store
        self.settings = settings
        self.poster = poster or self._post

    async def _post(
        self,
        url: str,
        payload: dict,
        headers: dict[str, str],
    ) -> tuple[int, str]:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(url, json=payload, headers=headers)
            return response.status_code, response.text[:500]

    async def create(self, user_id: int, request: NotificationCreateRequest) -> Notification:
        delivered = False
        detail = "local only"
        if self.settings.notification_webhook_url:
            headers = {"content-type": "application/json"}
            if self.settings.notification_webhook_token:
                headers["authorization"] = (
                    f"Bearer {self.settings.notification_webhook_token}"
                )
            try:
                status, text = await self.poster(
                    self.settings.notification_webhook_url,
                    {
                        "user_id": user_id,
                        "title": request.title,
                        "body": request.body,
                    },
                    headers,
                )
                delivered = 200 <= status < 300
                detail = f"webhook status {status}" if delivered else text
            except Exception as exc:
                detail = str(exc)
        return self.store.create(
            user_id,
            request,
            delivered=delivered,
            delivery_detail=detail,
        )


Fetcher = Callable[[str, dict[str, str]], Awaitable[tuple[int, dict]]]


class UpdateService:
    def __init__(
        self,
        store: UpdateStore,
        settings: ServerSettings,
        fetcher: Fetcher | None = None,
    ) -> None:
        self.store = store
        self.settings = settings
        self.fetcher = fetcher or self._fetch

    async def _fetch(self, url: str, headers: dict[str, str]) -> tuple[int, dict]:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(url, headers=headers)
            try:
                data = response.json()
            except Exception:
                data = {}
            return response.status_code, data

    async def check(self) -> UpdateInfo:
        current = self.settings.server_version
        latest = current
        release_url = ""
        if self.settings.update_check_url:
            status, data = await self.fetcher(
                self.settings.update_check_url,
                {"accept": "application/vnd.github+json"},
            )
            if 200 <= status < 300:
                latest = str(
                    data.get("tag_name")
                    or data.get("version")
                    or data.get("latest_version")
                    or current
                ).lstrip("v")
                release_url = str(data.get("html_url") or data.get("release_url") or "")
        info = UpdateInfo(
            current_version=current,
            latest_version=latest,
            release_url=release_url,
            update_available=_newer(latest, current),
            checked_at=iso_now(),
        )
        return self.store.save(info)

    def latest(self) -> UpdateInfo:
        stored = self.store.get()
        if stored is not None:
            return stored
        return UpdateInfo(
            current_version=self.settings.server_version,
            latest_version=self.settings.server_version,
            update_available=False,
        )


def _newer(latest: str, current: str) -> bool:
    def parts(value: str) -> tuple[int, ...]:
        return tuple(
            int(item) for item in value.replace("-", ".").split(".")
            if item.isdigit()
        )

    return parts(latest) > parts(current)
