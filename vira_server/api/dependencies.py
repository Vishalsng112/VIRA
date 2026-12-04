"""Authentication dependencies for API routes."""

from __future__ import annotations

from typing import Callable

from fastapi import Request

from vira_server.core.contracts import AuthenticationError
from vira_server.identity.contracts import UserPrincipal
from vira_server.identity.service import IdentityService

SESSION_COOKIE = "vira_session"


def current_user_dependency(identity: IdentityService) -> Callable[[Request], UserPrincipal]:
    def dependency(request: Request) -> UserPrincipal:
        token = request.cookies.get(SESSION_COOKIE)
        if not token:
            authorization = request.headers.get("authorization", "")
            if authorization.lower().startswith("bearer "):
                token = authorization[7:].strip()
        principal = identity.resolve_principal(token)
        if not isinstance(principal, UserPrincipal):
            raise AuthenticationError("authentication required")
        return principal

    return dependency
