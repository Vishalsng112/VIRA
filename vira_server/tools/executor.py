"""Policy-aware tool execution and audit."""

from __future__ import annotations

import asyncio
import time

from vira_server.core.contracts import Decision
from vira_server.security.contracts import PolicyRequest
from vira_server.security.service import SecurityService
from vira_server.platform.metrics import MetricsService
from vira_server.core.redaction import redact, redact_value
from vira_server.tools.contracts import (
    ToolBatchResult,
    ToolCall,
    ToolContext,
    ToolEnvelope,
    ToolError,
    ToolResult,
)
from vira_server.tools.registry import ToolRegistryError, ToolRegistryImpl
from vira_server.tools.store import ToolCallStore


class ToolExecutor:
    def __init__(
        self,
        registry: ToolRegistryImpl,
        security: SecurityService,
        audit: ToolCallStore | None = None,
        metrics: MetricsService | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.registry = registry
        self.security = security
        self.audit = audit
        self.metrics = metrics
        self.timeout_seconds = timeout_seconds

    async def execute(self, call: ToolCall, context: ToolContext) -> ToolResult:
        if context.principal is None:
            return self._fail(call, context, "auth.required", "principal is required")
        try:
            tool = self.registry.require(call.name)
        except ToolRegistryError:
            return self._fail(call, context, "tool.unknown", f"unknown tool: {call.name}")

        capability = tool.metadata.capabilities[0] if tool.metadata.capabilities else "tool.execute"
        request = PolicyRequest(
            principal=context.principal,
            action="execute",
            capability=capability,
            resource=call.name,
            context={"tool": call.name},
        )
        decision = self.security.authorize(request)
        if decision.decision is Decision.DENY:
            return self._fail(
                call,
                context,
                "tool.denied",
                decision.reason,
                status="denied",
            )
        if decision.decision is Decision.ASK:
            if context.approval_id:
                if not self.security.consume_approval(context.approval_id, request):
                    return self._fail(
                        call,
                        context,
                        "tool.approval_invalid",
                        "approval is invalid, expired or already consumed",
                        status="approval_invalid",
                    )
            else:
                approval = self.security.request_approval(request)
                return self._fail(
                    call,
                    context,
                    "tool.approval_required",
                    decision.reason,
                    status="approval_required",
                    details={"approval_id": approval.approval_id},
                )

        started = time.monotonic()
        try:
            envelope = await asyncio.wait_for(
                tool.invoke(call.arguments, context),
                timeout=self.timeout_seconds,
            )
        except asyncio.TimeoutError:
            duration = (time.monotonic() - started) * 1000
            return self._fail(
                call,
                context,
                "tool.timeout",
                f"tool exceeded the {self.timeout_seconds:g}s timeout",
                duration_ms=duration,
            )
        except asyncio.CancelledError:
            duration = (time.monotonic() - started) * 1000
            cancelled = ToolEnvelope(
                ok=False,
                error=ToolError(code="tool.cancelled", message="tool call was cancelled"),
            )
            self._record(call, context, "cancelled", cancelled, duration)
            self._metric(call.name, False)
            raise
        duration = (time.monotonic() - started) * 1000
        envelope = envelope.model_copy(update={
            "data": redact_value(envelope.data),
            "error": envelope.error.model_copy(update={
                "message": redact(envelope.error.message),
                "details": redact_value(envelope.error.details),
            }) if envelope.error else None,
        })
        status = "ok" if envelope.ok else "failed"
        self._record(call, context, status, envelope, duration)
        self._metric(call.name, envelope.ok)
        return ToolResult(call_id=call.call_id, envelope=envelope)

    async def execute_many(
        self,
        calls: list[ToolCall],
        context: ToolContext,
        parallel: bool = True,
    ) -> ToolBatchResult:
        results: list[ToolResult | None] = [None] * len(calls)
        duplicates: set[str] = set()
        seen: set[str] = set()
        runnable: list[tuple[int, ToolCall]] = []
        for index, call in enumerate(calls):
            if call.call_id in seen:
                duplicates.add(call.call_id)
                audit_call = call.model_copy(update={
                    "call_id": f"{call.call_id}#duplicate-{index}",
                })
                duplicate = self._fail(
                    audit_call,
                    context,
                    "tool.duplicate_call",
                    f"duplicate call id: {call.call_id}",
                )
                results[index] = duplicate.model_copy(update={"call_id": call.call_id})
                continue
            seen.add(call.call_id)
            runnable.append((index, call))
        sequential: list[tuple[int, ToolCall]] = []
        concurrent: list[tuple[int, ToolCall]] = []
        for index, call in runnable:
            tool = self.registry.resolve(call.name)
            if not parallel or (tool is not None and not tool.metadata.parallel_safe):
                sequential.append((index, call))
            else:
                concurrent.append((index, call))
        for index, call in sequential:
            results[index] = await self.execute(call, context)
        if concurrent:
            completed = await asyncio.gather(*(
                self.execute(call, context) for _, call in concurrent
            ))
            for (index, _), result in zip(concurrent, completed):
                results[index] = result
        return ToolBatchResult(results=[item for item in results if item is not None])

    def _fail(
        self,
        call: ToolCall,
        context: ToolContext,
        code: str,
        message: str,
        *,
        status: str = "failed",
        details: dict | None = None,
        duration_ms: float = 0.0,
    ) -> ToolResult:
        envelope = ToolEnvelope(
            ok=False,
            error=ToolError(code=code, message=message, details=details or {}),
        )
        self._record(call, context, status, envelope, duration_ms)
        self._metric(call.name, False)
        return ToolResult(call_id=call.call_id, envelope=envelope)

    def _metric(self, name: str, ok: bool) -> None:
        if self.metrics is not None:
            self.metrics.record_tool(name, ok)

    def _record(
        self,
        call: ToolCall,
        context: ToolContext,
        status: str,
        envelope: ToolEnvelope,
        duration_ms: float = 0.0,
    ) -> None:
        if self.audit is None:
            return
        result = envelope.data if envelope.data is not None else {}
        error = envelope.error.message if envelope.error else ""
        self.audit.record(
            call.call_id,
            call.name,
            context.user_id,
            status,
            redact_value(call.arguments) if isinstance(call.arguments, dict) else {},
            redact_value(result) if isinstance(result, dict) else {},
            redact(error),
            duration_ms,
        )
