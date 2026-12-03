"""Guided setup self-test API."""
import asyncio

from fastapi import APIRouter, Depends

from vira.core import errors
from vira.identity.ports import UserPrincipal
from vira.cli.setup_check import run_self_test


def build_setup_router(kernel, user_dep) -> APIRouter:
    router = APIRouter(prefix="/api/v1/setup")

    @router.get("/self-test")
    async def self_test(user: UserPrincipal = Depends(user_dep)):
        if not user.is_admin:
            raise errors.Forbidden("Administrator role required", code="admin_required")
        return await asyncio.to_thread(run_self_test, user.user_id, kernel)

    return router
