"""HTTP origin and security header middleware."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from threading import Lock
from urllib.parse import urlparse

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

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
                return JSONResponse(
                    status_code=429,
                    headers={"retry-after": str(retry)},
                    content={"error": {
                        "code": "rate_limited",
                        "message": "request rate limit exceeded",
                    }},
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
                    return JSONResponse(
                        status_code=403,
                        content={"error": {"code": "forbidden.origin", "message": "origin is not allowed"}},
                    )
        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers.setdefault("x-content-type-options", "nosniff")
        response.headers.setdefault("x-frame-options", "DENY")
        response.headers.setdefault("referrer-policy", "no-referrer")
        response.headers.setdefault(
            "content-security-policy",
            "default-src 'self'; img-src 'self' data:; "
            "style-src 'self' 'unsafe-inline'; object-src 'none'; "
            "frame-ancestors 'none'",
        )
        return response
