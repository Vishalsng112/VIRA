"""FCM and push-relay delivery providers."""

from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from vira_server.platform.settings import ServerSettings

_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
_TOKEN_URI = "https://oauth2.googleapis.com/token"


@dataclass(frozen=True)
class PushOutcome:
    provider: str
    sent: int = 0
    failed: int = 0
    detail: str = ""


@runtime_checkable
class PushSender(Protocol):
    provider: str

    def send(
        self,
        tokens: list[str],
        title: str,
        body: str,
        data: dict[str, str],
    ) -> PushOutcome: ...


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _post(
    url: str,
    payload: bytes,
    headers: dict[str, str],
    timeout: float,
) -> tuple[bytes | None, str]:
    request = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=max(1, timeout)) as response:
            return response.read(), ""
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as exc:
        return None, str(exc)


class FcmSender:
    provider = "fcm"

    def __init__(
        self,
        service_account_file: str,
        project_id: str = "",
        timeout: float = 10,
    ) -> None:
        with open(service_account_file, encoding="utf-8") as handle:
            self.account = json.load(handle)
        self.project_id = (project_id or self.account.get("project_id") or "").strip()
        if not self.project_id:
            raise ValueError("FCM project id is required")
        self.client_email = self.account["client_email"]
        self.token_uri = self.account.get("token_uri") or _TOKEN_URI
        self.private_key = serialization.load_pem_private_key(
            self.account["private_key"].encode("utf-8"), password=None
        )
        self.timeout = timeout
        self._token = ""
        self._expires_at = 0.0

    def _access_token(self) -> str:
        now = int(time.time())
        if self._token and now < self._expires_at - 60:
            return self._token
        header = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
        claims = _b64(json.dumps({
            "iss": self.client_email,
            "scope": _SCOPE,
            "aud": self.token_uri,
            "iat": now,
            "exp": now + 3600,
        }).encode())
        signing_input = f"{header}.{claims}".encode("ascii")
        signature = self.private_key.sign(
            signing_input, padding.PKCS1v15(), hashes.SHA256()
        )
        assertion = f"{header}.{claims}.{_b64(signature)}"
        body = urllib.parse.urlencode({
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": assertion,
        }).encode("utf-8")
        raw, _ = _post(
            self.token_uri,
            body,
            {"Content-Type": "application/x-www-form-urlencoded"},
            self.timeout,
        )
        if raw is None:
            return ""
        try:
            data = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return ""
        self._token = str(data.get("access_token") or "")
        self._expires_at = now + int(data.get("expires_in", 3600))
        return self._token

    def send(
        self,
        tokens: list[str],
        title: str,
        body: str,
        data: dict[str, str],
    ) -> PushOutcome:
        access = self._access_token()
        if not access:
            return PushOutcome(self.provider, failed=len(tokens), detail="token request failed")
        url = (
            "https://fcm.googleapis.com/v1/projects/"
            f"{urllib.parse.quote(self.project_id)}/messages:send"
        )
        sent = 0
        failed = 0
        detail = ""
        for token in tokens:
            payload = json.dumps({"message": {
                "token": token,
                "notification": {"title": title[:200], "body": body[:4000]},
                "data": {str(key): str(value) for key, value in data.items()},
            }}).encode("utf-8")
            raw, error = _post(
                url,
                payload,
                {"Authorization": f"Bearer {access}", "Content-Type": "application/json"},
                self.timeout,
            )
            if raw is not None:
                sent += 1
            else:
                failed += 1
                detail = error
        return PushOutcome(self.provider, sent=sent, failed=failed, detail=detail)


class RelaySender:
    provider = "relay"

    def __init__(self, url: str, token: str = "", timeout: float = 10) -> None:
        self.url = url
        self.token = token
        self.timeout = timeout

    def send(
        self,
        tokens: list[str],
        title: str,
        body: str,
        data: dict[str, str],
    ) -> PushOutcome:
        payload = json.dumps({
            "tokens": tokens,
            "title": title,
            "body": body,
            "data": data,
        }).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        raw, error = _post(self.url, payload, headers, self.timeout)
        if raw is not None:
            return PushOutcome(self.provider, sent=len(tokens))
        return PushOutcome(self.provider, failed=len(tokens), detail=error)


def build_push_sender(settings: ServerSettings) -> PushSender | None:
    if settings.push_relay_url:
        return RelaySender(settings.push_relay_url, settings.push_relay_token)
    if settings.fcm_service_account_file:
        return FcmSender(
            settings.fcm_service_account_file,
            settings.fcm_project_id,
        )
    return None
