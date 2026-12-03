import time
from typing import List, Optional

from loguru import logger
from mcp.types import CallToolResult, TextContent

from vira.identity.auth import database
from vira.tools.core.contract import BaseTool, ToolContext, text_result
from vira.tools.core.registry import ToolRegistry
from vira.tools.core import context as tool_context
from vira.security.redaction import redact
from vira.security.policy import (
    AgentRef,
    Decision,
    PolicyRequest,
    Principal,
    Resource,
    ToolRef,
    build_request,
    load_policy,
)
from vira import security
from vira.security import grants
from vira.security.policy.facts import (
    approval_proposal as build_approval_proposal,
    capability_for_action,
)


class ToolExecutor:
    """Resolve, authorize, execute, and durably record tool calls."""

    def __init__(self, registry: ToolRegistry,
                 approval_config: Optional[dict] = None,
                 policy_config: Optional[dict] = None):
        self._registry = registry
        self._approval_config = approval_config or {}
        self._policy = load_policy(policy_config or {})

    @staticmethod
    def _serialize(result):
        return result.model_dump() if hasattr(result, "model_dump") else str(result)

    @property
    def version(self) -> int:
        return int(getattr(self._registry, "version", 0))

    def tool_actions(self, name: str) -> List[str]:
        tool = self._registry.get(name)
        permissions = getattr(tool, "permissions", None)
        return list(getattr(permissions, "actions", []) or [])

    def tool_spec(self, name: str) -> Optional[dict]:
        """Canonical metadata for the catalog and tool-search ports."""
        tool = self._registry.get(name)
        if tool is None:
            return None
        side_effects = getattr(tool, "side_effects", None)
        return {
            "name": name,
            "title": getattr(tool, "title", name),
            "description": getattr(tool, "description", "No description"),
            "when_to_use": getattr(tool, "when_to_use", ""),
            "when_not_to_use": getattr(tool, "when_not_to_use", ""),
            "parameters": (tool.get_schema()
                           if hasattr(tool, "get_schema") else {}),
            "provider": getattr(tool, "server_name", None) or "local",
            "category": "mcp" if "." in name else "local",
            "tags": [str(item) for item in (getattr(tool, "tags", ()) or ())],
            "aliases": [str(item) for item in
                        (getattr(tool, "aliases", ()) or ())],
            "side_effects": str(getattr(side_effects, "value",
                                        side_effects or "write")),
            "capabilities": [str(item) for item in
                             (getattr(tool, "capabilities", ()) or ())],
            "environment": str(getattr(tool, "environment", "host") or "host"),
            "resource_kind": str(getattr(tool, "resource_kind", "none") or "none"),
            "risk": str(getattr(tool, "risk", "low") or "low"),
            "actions": self.tool_actions(name),
            "idempotent": bool(getattr(tool, "idempotent", True)),
        }

    def _record(
        self,
        tool_name: str,
        request: dict,
        result,
        status: str,
        allowed: bool,
        action: str,
        started: float,
        error: Optional[str] = None,
        correlation_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        user_id: Optional[int] = None,
        run_id: Optional[str] = None,
        approval_id: Optional[str] = None,
        grant_id: Optional[str] = None,
        permission_scope: Optional[dict] = None,
    ) -> None:
        serialized = self._serialize(result) if result is not None else None
        context = tool_context.permission_context.get()
        if permission_scope is None and context is not None:
            permission_scope = context.to_dict()
        database.record_tool_call(
            tool_name,
            redact(request or {}),
            redact(serialized) if serialized is not None else None,
            status,
            allowed,
            action,
            time.perf_counter() - started,
            error=error,
            correlation_id=correlation_id,
            agent_id=agent_id,
            user_id=user_id if user_id is not None else tool_context.caller_user_id.get(),
            run_id=run_id if run_id is not None else tool_context.run_id.get(),
            approval_id=approval_id,
            grant_id=grant_id,
            permission_scope=permission_scope,
        )

    def _canonical_name(self, requested: str, tool) -> str:
        """Record the registered qualified name even when called by a short alias."""
        if requested in self._registry._tools:
            return requested
        for key, candidate in self._registry._tools.items():
            if candidate is tool:
                return key
        if isinstance(tool, BaseTool):
            return type(tool).qualified_name()
        return requested

    def evaluate(self, tool_name: str, action: Optional[str],
                 arguments: dict, *, caller_user_id: Optional[int] = None,
                 agent_id: Optional[str] = None,
                 policy_name: Optional[str] = None,
                 workspace_root: Optional[str] = None):
        """Return the policy decision and request for one tool call."""
        tool = self._registry.get(tool_name)
        if tool is None:
            candidates = [
                candidate for key, candidate in self._registry._tools.items()
                if getattr(candidate, "name", None) == tool_name
            ]
            if len(candidates) == 1:
                tool = candidates[0]
        record_name = self._canonical_name(tool_name, tool) if tool else tool_name
        roles = ()
        if caller_user_id is not None:
            user = database.get_user_by_id(int(caller_user_id))
            if user and user.get("role"):
                roles = (str(user["role"]),)
        request = build_request(
            name=record_name,
            tool=tool,
            action=action or "read",
            arguments=arguments or {},
            user_id=caller_user_id,
            roles=roles,
            agent_id=agent_id,
            policy=policy_name or self._policy.default_policy,
            workspace_root=workspace_root or tool_context.workspace.get(),
            run_id=tool_context.run_id.get(),
        )
        server_name = getattr(tool, "server_name", None) if tool is not None else None
        if server_name:
            from vira.tools.mcp import policy as mcp_policy
            from vira.tools.mcp import store as mcp_store
            record = mcp_store.get_server_by_name(server_name)
            if record is not None and not mcp_policy.is_allowed(
                    record, getattr(tool, "name", record_name),
                    user_id=caller_user_id, roles=roles,
                    organization_id=tool_context.organization_id.get()):
                from vira.security.policy import Decision, PolicyDecision
                return PolicyDecision(
                    Decision.deny,
                    f"MCP server policy denies '{record_name}'.",
                    "mcp/policy",
                ), request
        return self._policy.decide(request), request

    def approval_proposal(self, tool_name: str, action: Optional[str],
                          arguments: dict, *, caller_user_id: Optional[int] = None,
                          agent_id: Optional[str] = None,
                          policy_name: Optional[str] = None,
                          workspace_root: Optional[str] = None):
        """Return the resource scope proposal and policy request for a call."""
        _decision, request = self.evaluate(
            tool_name, action, arguments,
            caller_user_id=caller_user_id, agent_id=agent_id,
            policy_name=policy_name, workspace_root=workspace_root,
        )
        return build_approval_proposal(request), request

    def decide_internal(self, capability: str, *, agent_id: Optional[str] = None,
                        user_id: Optional[int] = None,
                        policy_name: Optional[str] = None,
                        resource_kind: str = "tool",
                        resource_value: Optional[str] = None) -> Decision:
        roles = ()
        if user_id is not None:
            user = database.get_user_by_id(int(user_id))
            if user and user.get("role"):
                roles = (str(user["role"]),)
        request = PolicyRequest(
            principal=Principal(user_id=user_id, roles=roles),
            agent=AgentRef(agent_id=agent_id,
                           policy=policy_name or self._policy.default_policy),
            tool=ToolRef(
                name=capability, capabilities=(capability,),
                actions=("execute",), environment="internal",
                resource_kind="none", risk="low",
            ),
            action="execute",
            resource=Resource(resource_kind,
                              resource_value or f"tool:{capability}"),
        )
        return self._policy.decide(request)

    async def execute(
        self,
        tool_name: str,
        required_action: Optional[str] = None,
        agent_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        caller_user_id: Optional[int] = None,
        organization_id: Optional[str] = None,
        approval_id: Optional[str] = None,
        grant_id: Optional[str] = None,
        **kwargs,
    ) -> CallToolResult:
        started = time.perf_counter()
        if caller_user_id is None:
            caller_user_id = tool_context.caller_user_id.get()
        if organization_id is None:
            organization_id = tool_context.organization_id.get()
        permission_allowed = False
        logger.debug("Executing tool {}", tool_name)
        tool = self._registry.get(tool_name)

        if tool is None:
            candidates = [
                (key, candidate)
                for key, candidate in self._registry._tools.items()
                if candidate.name == tool_name
            ]
            if len(candidates) == 1:
                tool = candidates[0][1]
            elif len(candidates) > 1:
                result = text_result(
                    f"Ambiguous tool name '{tool_name}': "
                    f"{[candidate[0] for candidate in candidates]}",
                    is_error=True,
                )
                self._record(tool_name, kwargs, result, "ambiguous", False, required_action,
                             started, correlation_id=correlation_id, agent_id=agent_id,
                             user_id=caller_user_id)
                return result

        if tool is None:
            result = text_result(
                f"Tool '{tool_name}' not found. Available tools: {self.list_tools()}",
                is_error=True,
            )
            self._record(tool_name, kwargs, result, "not_found", False, required_action,
                         started, correlation_id=correlation_id, agent_id=agent_id,
                             user_id=caller_user_id)
            return result

        record_name = self._canonical_name(tool_name, tool)
        dynamic_action = getattr(tool, "policy_action", None)
        if callable(dynamic_action):
            try:
                policy_args = {
                    key: value for key, value in kwargs.items()
                    if key not in {"user_id", "device_id", "tool_name",
                                   "required_action"}
                }
                required_action = (
                    dynamic_action(policy_args) or required_action)
            except Exception:
                logger.debug("dynamic policy action failed for {}", record_name)
        if required_action is None:
            actions = list(getattr(tool.permissions, "actions", []) or [])
            required_action = next(
                (action for action in ("execute", "write", "read")
                 if action in actions),
                actions[0] if actions else "execute",
            )
        if required_action not in tool.permissions.actions:
            result = text_result(
                f"Permission denied: '{tool_name}' does not allow '{required_action}'",
                is_error=True,
            )
            self._record(record_name, kwargs, result, "denied", False, required_action,
                         started, correlation_id=correlation_id, agent_id=agent_id,
                             user_id=caller_user_id)
            return result

        permission_allowed = True
        clean_args = {
            key: value for key, value in kwargs.items()
            if key not in {"user_id", "device_id", "tool_name", "required_action"}
        }

        # Policy is the single decision point. Approval and grants are only
        # obligations attached to an `ask` decision.
        decision, policy_request = self.evaluate(
            record_name, required_action, clean_args,
            caller_user_id=caller_user_id, agent_id=agent_id,
            policy_name=tool_context.policy_name.get(),
        )
        if decision.denied:
            result = text_result(
                f"POLICY_DENIED: {decision.reason} ({decision.policy_id})",
                is_error=True,
            )
            self._record(record_name, kwargs, result, "policy_denied", False,
                         required_action, started, correlation_id=correlation_id,
                         agent_id=agent_id, user_id=caller_user_id)
            return result
        if decision.needs_approval and self._approval_config.get("enabled", True):
            if approval_id:
                approved = security.consume(
                    approval_id, caller_user_id, record_name, required_action,
                    clean_args, run_id=tool_context.run_id.get())
                if not approved:
                    result = text_result(
                        "APPROVAL_INVALID: the approval is missing, expired, already "
                        "used, or does not match this exact call.",
                        is_error=True,
                    )
                    self._record(record_name, kwargs, result, "approval_invalid", False,
                                 required_action, started, correlation_id=correlation_id,
                                 agent_id=agent_id, user_id=caller_user_id,
                                 approval_id=approval_id)
                    return result
                logger.info("Consumed approval {} for {}", approval_id, record_name)
            elif grant_id:
                capability = capability_for_action(
                    policy_request.tool.capabilities, required_action)
                permission = tool_context.permission_context.get()
                grant = grants.consume_grant(
                    grant_id,
                    principal_id=caller_user_id,
                    organization_id=organization_id,
                    capability=capability,
                    action=required_action,
                    resource=policy_request.resource.value,
                    environment=policy_request.tool.environment,
                    agent_scope=agent_id,
                    run_id=tool_context.run_id.get(),
                    conversation_id=getattr(permission, "conversation_id", None),
                    project_id=getattr(permission, "project_id", None),
                    workspace_id=getattr(permission, "workspace_id", None),
                    delegated=bool(getattr(permission, "delegated", False)),
                )
                if not grant:
                    result = text_result(
                        "GRANT_INVALID: the permission grant is missing, expired, "
                        "revoked, outside this run, or does not match this call.",
                        is_error=True,
                    )
                    self._record(record_name, kwargs, result, "grant_invalid", False,
                                 required_action, started, correlation_id=correlation_id,
                                 agent_id=agent_id, user_id=caller_user_id,
                                 grant_id=grant_id)
                    return result
                logger.info("Consumed grant {} for {}", grant_id, record_name)
            else:
                approved = security.find_approved(
                    caller_user_id, record_name, required_action, clean_args,
                    run_id=tool_context.run_id.get())
                if approved:
                    approval_id = approved.get("id")
                else:
                    proposal, _ = self.approval_proposal(
                        record_name, required_action, clean_args,
                        caller_user_id=caller_user_id, agent_id=agent_id,
                        policy_name=tool_context.policy_name.get(),
                    )
                    permission = tool_context.permission_context.get()
                    matches = grants.applicable_grants(
                        principal_id=caller_user_id,
                        organization_id=organization_id,
                        agent_scope=agent_id,
                        capability=proposal.get("capability", ""),
                        action=required_action,
                        resource=proposal.get("exact", ""),
                        environment=proposal.get("environment", ""),
                        run_id=tool_context.run_id.get(),
                        conversation_id=getattr(permission, "conversation_id", None),
                        project_id=getattr(permission, "project_id", None),
                        workspace_id=getattr(permission, "workspace_id", None),
                        delegated=bool(getattr(permission, "delegated", False)),
                    )
                    if matches:
                        grant_id = matches[0]["id"]
                        grants.mark_used(grant_id)
                        logger.info("Consumed grant {} for {}", grant_id, record_name)
                    else:
                        request = security.request_approval(
                            record_name, required_action, clean_args,
                            user_id=caller_user_id,
                            agent_id=agent_id,
                            run_id=tool_context.run_id.get(),
                            reason=decision.reason,
                            ttl_minutes=self._approval_config.get("ttl_minutes"),
                            proposal=proposal,
                            context=(permission.to_dict() if permission else None),
                        )
                        result = text_result(
                            f"APPROVAL_REQUIRED: '{tool_name}' needs explicit approval "
                            f"({decision.reason}). Ask the user to approve it in VIRA, "
                            f"then call the same tool again. "
                            f"approval_id={request.get('id')}",
                            is_error=True,
                        )
                        self._record(record_name, kwargs, result, "approval_required", False,
                                     required_action, started, correlation_id=correlation_id,
                                     agent_id=agent_id, user_id=caller_user_id,
                                     approval_id=request.get("id"))
                        logger.info("Approval required for {} ({}): {}",
                                    tool_name, caller_user_id, request.get("id"))
                        return result

        try:
            # Base tools receive identity through ToolContext, never kwargs.
            tool_kwargs = dict(kwargs)
            if isinstance(tool, BaseTool):
                context = ToolContext(
                    user_id=caller_user_id,
                    agent_id=agent_id,
                    organization_id=organization_id,
                    run_id=tool_context.run_id.get(),
                    workspace_root=tool_context.workspace.get(),
                    permission_context=tool_context.permission_context.get(),
                )
                envelope = await tool.invoke(tool_kwargs, context)
                result = CallToolResult(
                    content=[TextContent(type="text", text=envelope.model_dump_json())],
                    structured_content=envelope.model_dump(mode="json"),
                    is_error=not envelope.ok,
                )
            else:
                result = await tool.execute(**tool_kwargs)
            status = "failed" if getattr(result, "is_error", False) else "succeeded"
            self._record(record_name, kwargs, result, status, permission_allowed, required_action,
                         started, correlation_id=correlation_id, agent_id=agent_id,
                             user_id=caller_user_id, approval_id=approval_id,
                             grant_id=grant_id)
            return result
        except Exception as exc:
            self._record(record_name, kwargs, None, "failed", permission_allowed, required_action,
                         started, error=str(exc), correlation_id=correlation_id, agent_id=agent_id,
                             user_id=caller_user_id, approval_id=approval_id,
                             grant_id=grant_id)
            raise

    def list_tools(self) -> List[str]:
        return self._registry.list()
