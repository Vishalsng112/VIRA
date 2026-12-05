"""HTTP origin and security header middleware."""

from __future__ import annotations

import ipaddress
import time
from collections import defaultdict, deque
from threading import Lock
from urllib.parse import urlparse

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from vira_server.core.contracts import error_payload
from vira_server.platform.tracing import current_correlation_id

SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "content-security-policy": (
        "default-src 'self'; img-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'; object-src 'none'; "
        "frame-ancestors 'none'"
    ),
}

def _error_response(
    status_code: int,
    code: str,
    message: str,
    *,
    retryable: bool = False,
    details: dict[str, object] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    correlation_id = current_correlation_id() or ""
    merged_headers = dict(SECURITY_HEADERS)
    merged_headers["x-correlation-id"] = correlation_id
    if headers:
        merged_headers.update(headers)
    return JSONResponse(
        status_code=status_code,
        headers=merged_headers,
        content=error_payload(
            code,
            message,
            retryable=retryable,
            details=details,
            correlation_id=correlation_id,
        ),
    )


_UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
_EXEMPT = (
    "/livez",
    "/readyz",
    "/healthz",
    "/static",
    "/app",
    "/branding",
    "/docs",
    "/openapi.json",
)


class TrustedProxyMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, trusted_proxies: tuple[str, ...]) -> None:
        super().__init__(app)
        self._networks = tuple(
            ipaddress.ip_network(item, strict=False) for item in trusted_proxies
        )

    def _is_trusted(self, host: str) -> bool:
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            return False
        return any(address in network for network in self._networks)

    async def dispatch(self, request: Request, call_next) -> Response:
        client = request.client
        if client is None or not self._is_trusted(client.host):
            return await call_next(request)
        forwarded = request.headers.get("cf-connecting-ip", "").strip()
        if not forwarded:
            x_forwarded_for = request.headers.get("x-forwarded-for", "")
            forwarded = x_forwarded_for.split(",")[0].strip() if x_forwarded_for else ""
        if forwarded:
            try:
                ipaddress.ip_address(forwarded)
            except ValueError:
                pass
            else:
                request.scope["client"] = (forwarded, client.port)
        return await call_next(request)


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, limit: int = 600, window_seconds: int = 60) -> None:
        super().__init__(app)
        self.limit = max(0, int(limit))
        self.window_seconds = max(1, int(window_seconds))
        self._hits = defaultdict(deque)
        self._lock = Lock()

    async def dispatch(self, request: Request, call_next) -> Response:
        if self.limit == 0 or request.url.path.startswith(_EXEMPT):
            return await call_next(request)
        key = request.client.host if request.client else "unknown"
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] >= self.window_seconds:
                hits.popleft()
            if len(hits) >= self.limit:
                retry = max(1, int(self.window_seconds - (now - hits[0])))
                return _error_response(
                    429,
                    "rate_limited",
                    "request rate limit exceeded",
                    retryable=True,
                    details={
                        "limit": self.limit,
                        "window_seconds": self.window_seconds,
                    },
                    headers={"retry-after": str(retry)},
                )
            hits.append(now)
        return await call_next(request)


class OriginProtectionMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, allowed_origins: tuple[str, ...] = ()) -> None:
        super().__init__(app)
        self.allowed_origins = {item.rstrip("/") for item in allowed_origins}

    async def dispatch(self, request: Request, call_next) -> Response:
        if request.method in _UNSAFE:
            origin = request.headers.get("origin")
            if origin:
                normalized = origin.rstrip("/")
                host = request.headers.get("host", "")
                same_host = urlparse(normalized).netloc == host
                if not same_host and normalized not in self.allowed_origins:
                    return _error_response(
                        403,
                        "forbidden.origin",
                        "origin is not allowed",
                    )
        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        for key, value in SECURITY_HEADERS.items():
            response.headers.setdefault(key, value)
        return response
