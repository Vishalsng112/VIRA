"""Identity and session HTTP routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from vira_server.api.dependencies import SESSION_COOKIE, current_user_dependency
from vira_server.identity.contracts import (
    AuthenticateRequest,
    AuthenticateResponse,
    ChangePasswordRequest,
    PasswordResetRequest,
    SetupRequest,
    User,
    UserPrincipal,
)
from vira_server.identity.service import IdentityService


def build_identity_router(identity: IdentityService) -> APIRouter:
    router = APIRouter(prefix="/api/v1/auth")
    current_user = current_user_dependency(identity)

    @router.post("/setup", response_model=User)
    def setup(body: SetupRequest) -> User:
        return identity.create_first_admin(body.username, body.password)

    @router.post("/login", response_model=AuthenticateResponse)
    def login(body: AuthenticateRequest, response: Response) -> AuthenticateResponse:
        result = identity.authenticate(body)
        response.set_cookie(
            SESSION_COOKIE,
            result.session_id,
            httponly=True,
            secure=identity.cookie_secure,
            samesite=identity.cookie_samesite,
            max_age=identity.session_ttl_seconds,
        )
        return result

    @router.post("/logout")
    def logout(request: Request, response: Response) -> dict[str, bool]:
        token = request.cookies.get(SESSION_COOKIE)
        revoked = identity.revoke_session(token) if token else False
        response.delete_cookie(SESSION_COOKIE)
        return {"revoked": revoked}

    @router.get("/me", response_model=UserPrincipal)
    def me(user: UserPrincipal = Depends(current_user)) -> UserPrincipal:
        return user

    @router.post("/password/reset")
    def reset_password(body: PasswordResetRequest) -> dict[str, bool]:
        return {"reset": identity.reset_password(
            body.username, body.recovery_code, body.new_password
        )}

    @router.post("/sessions/revoke-all")
    def revoke_all(user: UserPrincipal = Depends(current_user)) -> dict[str, int]:
        return {"revoked": identity.revoke_all_sessions(user)}

    @router.post("/password/change")
    def change_password(
        body: ChangePasswordRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        identity.change_password(user, body.current_password, body.new_password)
        return {"changed": True}

    return router
