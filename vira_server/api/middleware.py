"""HTTP origin and security header middleware."""

from __future__ import annotations

from urllib.parse import urlparse

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

_UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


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
