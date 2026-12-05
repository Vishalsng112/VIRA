"""Public authentication routes for the client application."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from vira_server.api.dependencies import SESSION_COOKIE, current_user_dependency
from vira_server.client_api.contracts import (
    AppUser,
    LoginRequest,
    LoginResponse,
    RefreshRequest,
)
from vira_server.client_api.mapping import app_user
from vira_server.identity.contracts import AuthenticateRequest, UserPrincipal
from vira_server.identity.service import IdentityService


def build_auth_router(identity: IdentityService) -> APIRouter:
    router = APIRouter(prefix="/app/v1/auth")
    current_user = current_user_dependency(identity)

    @router.post("/login", response_model=LoginResponse)
    def login(body: LoginRequest, response: Response) -> LoginResponse:
        result = identity.authenticate(AuthenticateRequest(
            username=body.username,
            password=body.password,
        ))
        response.set_cookie(
            SESSION_COOKIE,
            result.session_id,
            httponly=True,
            secure=identity.cookie_secure,
            samesite=identity.cookie_samesite,
            max_age=identity.session_ttl_seconds,
        )
        principal = result.user
        return LoginResponse(
            access_token=result.session_id,
            expires_at=identity.session_expiry(result.session_id),
            user=app_user(
                principal,
                sorted(identity.organization_ids(principal)),
            ),
        )

    @router.post("/refresh", response_model=LoginResponse)
    def refresh(
        body: RefreshRequest,
        request: Request,
        user: UserPrincipal = Depends(current_user),
    ) -> LoginResponse:
        token = body.access_token or user.session_id
        return LoginResponse(
            access_token=token,
            expires_at=identity.session_expiry(token),
            user=app_user(user, sorted(identity.organization_ids(user))),
        )

    @router.post("/logout")
    def logout(
        request: Request,
        response: Response,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        token = request.cookies.get(SESSION_COOKIE) or user.session_id
        response.delete_cookie(SESSION_COOKIE)
        return {"revoked": identity.revoke_session(token) if token else False}

    @router.get("/me", response_model=AppUser)
    def me(user: UserPrincipal = Depends(current_user)) -> AppUser:
        return app_user(user, sorted(identity.organization_ids(user)))

    return router
