"""Kernel control-plane API."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from vira.core import errors


def build_kernel_router(kernel: Any, admin_dep) -> APIRouter:
    router = APIRouter(prefix="/api/v1/kernel", tags=["kernel"])

    @router.get("/health")
    async def health(_=Depends(admin_dep)):
        value = getattr(kernel, "health_check", None)
        if callable(value):
            return await value()
        return {"running": bool(getattr(kernel, "is_running", lambda: False)())}

    @router.get("/components")
    async def components(_=Depends(admin_dep)):
        supervisor = getattr(kernel, "supervisor", None)
        if supervisor is None:
            return {"components": []}
        health = supervisor.health()
        items = []
        for component_id, manifest in supervisor.registry.manifests().items():
            items.append({
                "id": component_id,
                "kind": manifest.kind,
                "version": manifest.version,
                "state": supervisor.states().get(component_id, "discovered"),
                "capabilities": list(manifest.capability_names()),
                "health": health.get(component_id, {}),
            })
        return {"components": sorted(items, key=lambda item: item["id"])}

    @router.get("/components/{component_id}")
    async def component(component_id: str, _=Depends(admin_dep)):
        supervisor = getattr(kernel, "supervisor", None)
        manifest = supervisor.registry.manifest(component_id) if supervisor else None
        if manifest is None:
            raise HTTPException(status_code=404, detail="Component not found")
        return {
            "manifest": manifest.as_dict(),
            "state": supervisor.states().get(component_id, "discovered"),
            "health": supervisor.health().get(component_id, {}),
        }

    @router.get("/capabilities")
    async def capabilities(_=Depends(admin_dep)):
        supervisor = getattr(kernel, "supervisor", None)
        resolver = getattr(supervisor, "capabilities", None)
        return {"capabilities": resolver.as_dict() if resolver else {}}

    @router.get("/conformance")
    async def conformance(_=Depends(admin_dep)):
        supervisor = getattr(kernel, "supervisor", None)
        if supervisor is None:
            return {"ok": True, "findings": []}
        from vira.platform.kernel.conformance import validate_manifests
        findings = validate_manifests(supervisor.registry.manifests())
        return {
            "ok": not findings,
            "findings": [finding.as_dict() for finding in findings],
        }

    @router.get("/operations")
    async def operations(limit: int = 100, _=Depends(admin_dep)):
        controller = getattr(kernel, "controller", None)
        return {"operations": controller.audit(limit) if controller else []}

    @router.get("/operations/{operation_id}")
    async def operation(operation_id: str, _=Depends(admin_dep)):
        controller = getattr(kernel, "controller", None)
        if controller is None:
            raise HTTPException(status_code=404, detail="Operation not found")
        try:
            return controller.review(operation_id)
        except Exception as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/operations/{operation_id}/rollback")
    async def rollback(operation_id: str, _=Depends(admin_dep)):
        controller = getattr(kernel, "controller", None)
        if controller is None:
            raise errors.ServiceUnavailable("controller unavailable")
        try:
            operation = await controller.rollback(operation_id)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"operation": operation.as_dict()}

    @router.get("/events")
    async def events(_=Depends(admin_dep)):
        bus = getattr(kernel, "event_bus", None)
        if bus is None:
            return {"subscribers": 0, "pending": 0}
        return {
            "epoch": getattr(bus, "epoch", 0),
            "subscribers": getattr(bus, "subscriber_count", 0),
            "pending": bus.pending_events() if hasattr(bus, "pending_events") else 0,
            "metrics": bus.metrics() if hasattr(bus, "metrics") else {},
        }

    return router
