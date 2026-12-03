# vira/agent/runtime/runtime.py
import asyncio
import time
from dataclasses import dataclass
from typing import List, Optional, Dict, Any

from loguru import logger

from vira.agent.orchestration.messages import AgentMessage
from vira.identity.auth import database
from vira.platform.context import ContextManager
from vira.knowledge.memory.manager import MemoryManager
from vira.integrations.llm.manager import LLMManager
from vira.security import approvals, grants
from vira.tools.core import context as tool_context
from vira.tools.core.executor import ToolExecutor


@dataclass
class ApprovalOutcome:
    status: str            # approved | denied | expired | cancelled
    approval_id: str
    reason: str = ""

class AgentContext:
    """
    Immutable context snapshot provided to agent at execution time.
    Contains kernel context, session data, and runtime‑provided resources.
    """
    def __init__(self, kernel_context: Dict, session_metadata: Dict, agent_id: str):
        self.kernel_context = kernel_context  # snapshot of kernel context
        self.session_metadata = session_metadata
        self.agent_id = agent_id

class AgentRuntime:
    """
    The per‑agent runtime container.
    Agents interact with the world through this runtime.
    """

    def __init__(self, 
                 memory_manager: MemoryManager,
                 llm_manager: LLMManager,
                 tool_executor: ToolExecutor,
                 context_manager: ContextManager,
                 agent_message_bus=None,
                 agent_mailbox=None):
        self._memory = memory_manager
        self._llm = llm_manager
        self._tools = tool_executor
        self._context_manager = context_manager
        self._agent_message_bus = agent_message_bus
        self.agent_mailbox = agent_mailbox

    @property
    def tool_executor(self):
        """Expose the tool executor to agents."""
        return self._tools
    
    def _policy_gate(self, capability: str, agent_id: str, *,
                     resource_kind: str = "tool",
                     resource_value: Optional[str] = None) -> None:
        decision = self._tools.decide_internal(
            capability, agent_id=agent_id,
            user_id=tool_context.caller_user_id.get(),
            policy_name=tool_context.policy_name.get(),
            resource_kind=resource_kind, resource_value=resource_value,
        )
        if not decision.allowed:
            raise PermissionError(decision.reason)

    async def get_context(self, agent_id: str) -> AgentContext:
        """Retrieve current kernel context and session metadata."""
        kernel_ctx = await self._context_manager.get_current_context()
        # Possibly add agent‑specific session data
        session = await self._context_manager.get_context_value("_session", {})
        return AgentContext(kernel_context=kernel_ctx, session_metadata=session, agent_id=agent_id)

    async def call_llm(self, agent_id: str, prompt: str, **kwargs) -> str:
        """Invoke LLM with permission checks, usage accounting and quotas."""
        self._policy_gate("llm.call", agent_id)
        kwargs.setdefault("agent_id", agent_id)
        return await self._llm.generate(prompt, **kwargs)

    async def chat_llm(self, agent_id: str, messages: List[Dict[str, Any]],
                       tools: Optional[List[Dict[str, Any]]] = None,
                       **kwargs) -> Any:
        """Invoke a structured chat turn with native tool definitions."""
        self._policy_gate("llm.call", agent_id)
        kwargs.setdefault("agent_id", agent_id)
        return await self._llm.chat(messages, tools=tools, **kwargs)

    async def stream_chat(self, agent_id: str, messages: List[Dict[str, Any]],
                          tools: Optional[List[Dict[str, Any]]] = None,
                          **kwargs):
        """Stream a structured chat turn, including native tool calls."""
        self._policy_gate("llm.call", agent_id)
        kwargs.setdefault("agent_id", agent_id)
        async for event in self._llm.stream_chat(messages, tools=tools, **kwargs):
            yield event

    async def use_tool(self, agent_id: str, tool_name: str,
                       required_action: Optional[str] = None,
                       approval_id: Optional[str] = None,
                       grant_id: Optional[str] = None, **kwargs) -> Any:
        """Execute a tool with permission checks.

        ``required_action`` is normally resolved by the agent framework from the
        tool's declared permissions; when omitted the executor picks a valid
        action instead of assuming ``execute`` (which used to block read-only
        tools).
        """
        return await self._tools.execute(
            tool_name, agent_id=agent_id, required_action=required_action,
            approval_id=approval_id, grant_id=grant_id, **kwargs)

    # ----------------------------------------------------------- approvals
    def tool_preferred_action(self, tool_name: str,
                              arguments: Optional[Dict[str, Any]] = None
                              ) -> Optional[str]:
        """Canonical action for a call: execute, then write, then read."""
        registry = (getattr(self._tools, "_registry", None)
                    or getattr(self._tools, "registry", None))
        tool = registry.get(tool_name) if registry is not None else None
        dynamic = getattr(tool, "policy_action", None)
        if callable(dynamic):
            try:
                action = dynamic(arguments or {})
                if action:
                    return str(action)
            except Exception:
                logger.debug("dynamic action failed for {}", tool_name)
        actions = self.tool_actions(tool_name)
        for candidate in ("execute", "write", "read"):
            if candidate in actions:
                return candidate
        return actions[0] if actions else None

    def tool_policy_decision(self, tool_name: str, action: Optional[str],
                             arguments: Dict[str, Any]):
        """Single policy decision for a tool call."""
        decision = self._tools.evaluate(
            tool_name, action, arguments,
            caller_user_id=tool_context.caller_user_id.get(),
            policy_name=tool_context.policy_name.get(),
        )[0]
        config = getattr(self._tools, "_approval_config", None) or {}
        if decision.decision.value == "ask" and not config.get("enabled", True):
            from vira.security.policy import Decision, PolicyDecision
            return PolicyDecision(Decision.allow, decision.reason, decision.policy_id)
        return decision

    @staticmethod
    def _approval_arguments(arguments: Dict[str, Any]) -> Dict[str, Any]:
        reserved = {"user_id", "device_id", "tool_name", "required_action"}
        return {key: value for key, value in (arguments or {}).items()
                if key not in reserved}

    def find_run_approval(
        self,
        tool_name: str,
        action: Optional[str],
        arguments: Dict[str, Any],
        *,
        run_id: Optional[str] = None,
        user_id: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """Return an approved request reusable by this exact call in this run."""
        return approvals.find_run_approved(
            user_id, run_id, tool_name, action or "execute", arguments)

    def approval_proposal(
        self,
        tool_name: str,
        action: Optional[str],
        arguments: Dict[str, Any],
        *,
        user_id: Optional[int] = None,
        agent_id: Optional[str] = None,
        organization_id: Optional[str] = None,
        workspace_root: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Return the exact/folder resource scope proposed for this call."""
        proposal = getattr(self._tools, "approval_proposal", None)
        if not callable(proposal):
            return None
        try:
            return proposal(
                tool_name, action, arguments,
                caller_user_id=user_id,
                agent_id=agent_id,
                policy_name=tool_context.policy_name.get(),
                workspace_root=workspace_root,
            )[0]
        except Exception as exc:
            logger.debug("approval proposal failed for {}: {}", tool_name, exc)
            return None

    def find_run_grant(
        self,
        tool_name: str,
        action: Optional[str],
        arguments: Dict[str, Any],
        *,
        run_id: Optional[str] = None,
        user_id: Optional[int] = None,
        agent_id: Optional[str] = None,
        organization_id: Optional[str] = None,
        workspace_root: Optional[str] = None,
        conversation_id: Optional[str] = None,
        project_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        delegated: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Return the narrowest grant covering this exact call."""
        if user_id is None:
            return None
        proposal = self.approval_proposal(
            tool_name, action, arguments, user_id=user_id, agent_id=agent_id,
            organization_id=organization_id, workspace_root=workspace_root)
        if not proposal:
            return None
        matches = grants.applicable_grants(
            principal_id=user_id,
            organization_id=organization_id,
            agent_scope=agent_id,
            capability=proposal.get("capability", ""),
            action=action or "execute",
            resource=proposal.get("exact", ""),
            environment=proposal.get("environment", ""),
            run_id=run_id,
            conversation_id=conversation_id,
            project_id=project_id,
            workspace_id=workspace_id,
            delegated=delegated,
        )
        return matches[0] if matches else None

    def request_tool_approval(
        self,
        tool_name: str,
        action: Optional[str],
        arguments: Dict[str, Any],
        *,
        reason: str,
        run_id: Optional[str] = None,
        user_id: Optional[int] = None,
        agent_id: Optional[str] = None,
        proposal: Optional[Dict[str, Any]] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Create a pending approval without waiting (background runs)."""
        config = getattr(self._tools, "_approval_config", None) or {}
        current_context = tool_context.permission_context.get()
        approval_context = context or (
            current_context.to_dict() if current_context is not None else None)
        request = approvals.request_approval(
            tool_name, action or "execute",
            self._approval_arguments(arguments),
            user_id=user_id,
            agent_id=agent_id,
            run_id=run_id,
            reason=reason,
            ttl_minutes=config.get("ttl_minutes"),
            proposal=proposal,
            context=approval_context,
        )
        if user_id is not None and request.get("id"):
            try:
                from vira.integrations.notifications import create as create_notification
                create_notification(
                    user_id=user_id,
                    title="Approval needed for a background run",
                    body=(f"{tool_name}: {reason or 'this call needs approval'}. "
                          "Approve it in the console to allow matching calls."),
                    kind="agent_approval",
                    data={
                        "approval_id": request["id"],
                        "run_id": run_id,
                        "schedule_id": getattr(context, "schedule_id", None),
                        "workflow_id": getattr(context, "workflow_id", None),
                        "tool": tool_name,
                    },
                    dedupe_key=f"approval:{request['id']}",
                )
            except Exception as exc:
                logger.debug("background approval notification failed: {}", exc)
        return request

    async def await_tool_approval(
        self,
        tool_name: str,
        action: Optional[str],
        arguments: Dict[str, Any],
        *,
        reason: str,
        run_id: Optional[str] = None,
        user_id: Optional[int] = None,
        agent_id: Optional[str] = None,
        proposal: Optional[Dict[str, Any]] = None,
        context: Optional[Dict[str, Any]] = None,
        on_request=None,
    ) -> ApprovalOutcome:
        """Create/reuse an approval request and wait for the human decision.

        The run is marked ``awaiting_approval`` while waiting. Polling the
        database (rather than an in-process event) keeps this correct when the
        approval endpoint is served by another worker.
        """
        config = getattr(self._tools, "_approval_config", None) or {}
        clean = self._approval_arguments(arguments)
        current_context = tool_context.permission_context.get()
        approval_context = context or (
            current_context.to_dict() if current_context is not None else None)
        request = approvals.request_approval(
            tool_name, action or "execute", clean,
            user_id=user_id,
            agent_id=agent_id,
            run_id=run_id,
            reason=reason,
            ttl_minutes=config.get("ttl_minutes"),
            proposal=proposal,
            context=approval_context,
        )
        approval_id = str(request.get("id") or "")
        if not approval_id:
            return ApprovalOutcome("denied", "", "the approval request could not be created")
        if on_request is not None:
            try:
                on_request(request)
            except Exception as exc:  # progress must not break the wait
                logger.debug("approval progress callback failed: {}", exc)
        if run_id:
            database.set_run_approval(run_id, approval_id, "awaiting_approval")

        timeout = float(config.get("wait_seconds", 150) or 150)
        poll = max(0.05, float(config.get("poll_seconds", 0.25) or 0.25))
        deadline = time.monotonic() + max(0.05, timeout)
        current = request
        try:
            while time.monotonic() < deadline:
                current = approvals.get_request(approval_id) or current
                status = str(current.get("status") or "pending")
                if status in {"approved", "denied", "expired"}:
                    return ApprovalOutcome(status, approval_id,
                                           str(current.get("reason") or ""))
                await asyncio.sleep(poll)
            approvals.expire(approval_id)
            return ApprovalOutcome("expired", approval_id,
                                   "the approval request timed out")
        finally:
            if run_id:
                database.set_run_approval(run_id, None, "running")

    # ------------------------------------------------------------ tool helpers
    def list_tools(self) -> List[str]:
        executor = self._tools
        return list(executor.list_tools()) if executor is not None else []

    def tool_actions(self, tool_name: str) -> List[str]:
        """Declared permission actions for a tool (``read``/``write``/``execute``)."""
        resolver = getattr(self._tools, "tool_actions", None)
        if callable(resolver):
            return list(resolver(tool_name) or [])
        registry = (getattr(self._tools, "_registry", None)
                    or getattr(self._tools, "registry", None))
        tool = registry.get(tool_name) if registry is not None else None
        permissions = getattr(tool, "permissions", None)
        return list(getattr(permissions, "actions", []) or [])

    def tool_spec(self, tool_name: str) -> Optional[Dict[str, Any]]:
        resolver = getattr(self._tools, "tool_spec", None)
        if callable(resolver):
            spec = resolver(tool_name)
            if spec is not None:
                return spec
        registry = (getattr(self._tools, "_registry", None)
                    or getattr(self._tools, "registry", None))
        tool = registry.get(tool_name) if registry is not None else None
        if tool is None:
            return None
        return {
            "name": getattr(tool, "name", tool_name),
            "description": getattr(tool, "description", ""),
            "parameters": tool.get_schema() if hasattr(tool, "get_schema") else {},
            "actions": self.tool_actions(tool_name),
            "provider": getattr(tool, "server_name", None) or "local",
        }

    async def memory_operation(self, agent_id: str, operation: str, **kwargs) -> Any:
        """Access memory with permission checks."""
        capability = "memory.write" if operation in {"store", "delete"} else "memory.read"
        self._policy_gate(capability, agent_id)
        return await getattr(self._memory, operation)(**kwargs)

    async def knowledge_search(self, agent_id: str, query: str, *,
                               scopes=None, **kwargs) -> Any:
        """Search scoped knowledge; unauthorized scopes are filtered out."""
        from vira.knowledge import service as knowledge_service

        self._policy_gate("knowledge.read", agent_id)
        return await knowledge_service.search(query, scopes=scopes, **kwargs)

    async def knowledge_write(self, agent_id: str, content: str, **kwargs) -> Any:
        """Persist scoped knowledge; the service enforces the scope grant."""
        from vira.knowledge import service as knowledge_service

        self._policy_gate("knowledge.write", agent_id)
        return await knowledge_service.write(content, **kwargs)

    async def knowledge_list(self, agent_id: str, *, scopes=None, **kwargs) -> Any:
        """List scoped knowledge with the same authority as retrieval/write."""
        from vira.knowledge import service as knowledge_service

        self._policy_gate("knowledge.read", agent_id)
        return await knowledge_service.list_items(scopes=scopes, **kwargs)

    async def knowledge_correct(self, agent_id: str, item_id: str,
                                content: str, **kwargs) -> Any:
        """Create a superseding revision through the knowledge service."""
        from vira.knowledge import service as knowledge_service

        self._policy_gate("knowledge.write", agent_id)
        return await knowledge_service.correct(item_id, content, **kwargs)

    async def knowledge_promote(self, agent_id: str, item_id: str, *,
                                target_scope: str = "global", **kwargs) -> Any:
        """Promote knowledge, requiring an explicit promotion grant."""
        self._policy_gate(
            "knowledge.promote", agent_id,
            resource_kind="knowledge", resource_value=f"knowledge:{target_scope}")
        from vira.knowledge import service as knowledge_service

        return await knowledge_service.promote(
            item_id, target_scope=target_scope, actor=agent_id, **kwargs)


    async def send_agent_message(
        self,
        sender_agent_id: str,
        event_type: str,
        data: Any,
        target_agent_ids: Optional[List[str]] = None,
        exclude_sender: bool = True,
        *,
        correlation_id: Optional[str] = None,
        reply_to: Optional[str] = None,
        actor_user_id: Optional[int] = None,
        device_id: Optional[str] = None,
        expires_in_seconds: Optional[float] = None,
    ) -> Optional[str]:
        if self.agent_mailbox is not None:
            message = await self.agent_mailbox.send(
                sender_agent_id=sender_agent_id,
                event_type=event_type,
                data=data,
                target_agent_ids=target_agent_ids,
                exclude_sender=exclude_sender,
                correlation_id=correlation_id,
                reply_to=reply_to,
                actor_user_id=actor_user_id,
                device_id=device_id,
                expires_in_seconds=expires_in_seconds,
            )
            return message.message_id
        if self._agent_message_bus is None:
            raise RuntimeError("Agent message bus not available")
        msg = AgentMessage(
            type=event_type,
            data=data,
            sender_agent_id=sender_agent_id,
            target_agent_ids=target_agent_ids,
            exclude_sender=exclude_sender,
            correlation_id=correlation_id,
            reply_to=reply_to,
            actor_user_id=actor_user_id,
            device_id=device_id,
        )
        await self._agent_message_bus.publish(msg)
        return msg.message_id

    async def request_agent_message(
        self,
        sender_agent_id: str,
        event_type: str,
        data: Any,
        target_agent_ids: Optional[List[str]] = None,
        *,
        timeout: float = 30.0,
        correlation_id: Optional[str] = None,
        actor_user_id: Optional[int] = None,
        device_id: Optional[str] = None,
    ) -> Optional[AgentMessage]:
        if self.agent_mailbox is None:
            raise RuntimeError("Durable agent mailbox not available")
        return await self.agent_mailbox.request(
            sender_agent_id=sender_agent_id,
            event_type=event_type,
            data=data,
            target_agent_ids=target_agent_ids,
            correlation_id=correlation_id,
            timeout=timeout,
            actor_user_id=actor_user_id,
            device_id=device_id,
        )

    def agent_inbox(self, agent_id: str, *, status: Optional[str] = None,
                    limit: int = 100) -> List[AgentMessage]:
        if self.agent_mailbox is None:
            return []
        return self.agent_mailbox.inbox(agent_id, status=status, limit=limit)

    def ack_agent_message(self, message_id: str, agent_id: str) -> bool:
        if self.agent_mailbox is None:
            return False
        return self.agent_mailbox.ack(message_id, agent_id)