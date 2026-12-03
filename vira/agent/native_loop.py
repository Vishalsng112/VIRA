"""Native tool-calling agent loop.

This is the OpenCode-style engine: the conversation is a structured message
list, tools are sent as native function definitions, and each assistant turn
can request several calls at once. The model therefore never has to serialise
tool calls as JSON prose, and independent read-only calls can run concurrently.

Small local models still get guard rails: duplicate-call detection, errors fed
back as tool results, a hard step budget, a forced final answer, and context
compaction for 8k windows. If the provider or model cannot accept native tools,
:class:`~vira.integrations.llm.contracts.NativeToolsUnavailable` is raised for the caller to
surface.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

from loguru import logger

from vira.security.context import PermissionContext
from vira.security.policy import Decision
from vira.agent.loop_result import LoopResult, Step, tool_result_text
from vira.agent.compaction import (
    TOOL_CALL_COMPACTED,
    apply_plan,
    compact_tool_call_arguments,
    estimate_tokens,
    is_summary,
    merge_summary,
    plan_compaction,
    summarize,
    total_chars,
)
from vira.agent.tooling.toolcalls import clip, split_reasoning
from vira.agent.untrusted import looks_injecting, wrap
from vira.agent.verification import (
    evaluate as evaluate_verification,
    evidence_for,
    is_mutation,
)
from vira.integrations.llm.contracts import ChatResponse, NativeToolsUnavailable, ToolCall
from vira.tools.core import context as tool_context
from vira.agent.runtime import cancellation

ExtraTool = Callable[[Dict[str, Any]], Awaitable[str]]
ProgressCallback = Callable[[Dict[str, Any]], None]

_SAFE_EFFECTS = {"none", "read", "network"}


@dataclass
class NativeLoopConfig:
    max_steps: int = 8
    max_output_continuations: int = 2
    verification: str = "none"
    verification_retries: int = 1
    max_repeat_streak: int = 2
    max_prompt_chars: int = 16000
    max_tool_chars: int = 6000
    old_tool_chars: int = 600
    keep_recent_tools: int = 2
    max_total_tool_chars: int = 40000
    max_seconds: float = 240.0
    tool_timeout: float = 90.0
    tool_timeouts: Dict[str, float] = field(default_factory=dict)
    llm_timeout: float = 300.0
    max_parallel: int = 4
    history_limit: int = 20
    streaming: bool = True
    compaction: bool = True
    compaction_threshold: float = 0.7
    keep_recent_tokens: int = 1200
    max_summary_tokens: int = 512
    compaction_model: Optional[str] = None


class ToolNameMap:
    """Map qualified VIRA names (``web.search``) to provider-safe names.

    OpenAI function names only allow ``[a-zA-Z0-9_-]``; qualified VIRA and MCP
    names contain dots. The wire form is reversible and only used on the
    provider boundary, so logs and progress events keep the real name.
    """

    def __init__(self, names: List[str]):
        self._to_wire: Dict[str, str] = {}
        self._to_real: Dict[str, str] = {}
        for name in names:
            base = re.sub(r"[^a-zA-Z0-9_-]", "__", name.replace(".", "__"))
            if not base:
                base = "tool"
            candidate = base
            index = 2
            while candidate in self._to_real and self._to_real[candidate] != name:
                candidate = f"{base}_{index}"
                index += 1
            self._to_wire[name] = candidate
            self._to_real[candidate] = name

    def wire(self, name: str) -> str:
        return self._to_wire.get(name, name)

    def real(self, name: str) -> str:
        return self._to_real.get(name, name)


def _function_spec(spec: Dict[str, Any], wire_name: str) -> Dict[str, Any]:
    parameters = spec.get("parameters")
    if not isinstance(parameters, dict):
        parameters = {}
    if parameters.get("type") != "object":
        parameters = {
            "type": "object",
            "properties": parameters.get("properties", {}),
            "required": parameters.get("required", []),
        }
    return {
        "type": "function",
        "function": {
            "name": wire_name,
            "description": str(spec.get("description") or spec.get("name") or ""),
            "parameters": parameters,
        },
    }


class NativeLoop:
    """One task run over a structured chat conversation."""

    def __init__(
        self,
        runtime,
        agent_id: str,
        system_prompt: str,
        tools: List[Dict[str, Any]],
        config: Optional[NativeLoopConfig] = None,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        extra_tools: Optional[Dict[str, ExtraTool]] = None,
        extra_specs: Optional[List[Dict[str, Any]]] = None,
        on_event: Optional[ProgressCallback] = None,
        source: Optional[str] = None,
        resolve_specs: Optional[List[Dict[str, Any]]] = None,
        catalog: Any = None,
    ):
        self.runtime = runtime
        self.agent_id = agent_id
        self.system_prompt = system_prompt
        self.cfg = config or NativeLoopConfig()
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.extra_tools = extra_tools or {}
        self.on_event = on_event
        self.source = source
        self._tool_seq = 0
        self._user_id = None
        self._organization_id = None
        self._run_id = None
        self._workspace = None
        self._device_id = None

        self.specs = list(tools) + list(extra_specs or [])
        self._known: Dict[str, Dict[str, Any]] = {
            spec["name"]: spec
            for spec in [*self.specs, *(resolve_specs or [])]
            if spec.get("name")
        }
        self._props: Dict[str, set] = {
            name: set((spec.get("parameters") or {}).get("properties", {}) or {})
            for name, spec in self._known.items()
        }
        self.catalog = catalog
        if catalog is not None:
            self._add_spec({
                "name": "tool_search",
                "description": (
                    "Search available tools by task, app or domain when the needed "
                    "tool is not listed. Call this, then use a returned tool."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "limit": {"type": "integer"},
                    },
                    "required": ["query"],
                },
                "side_effects": "read",
                "actions": ["read"],
            })
        self._names = ToolNameMap(list(self._known))
        self._messages: List[Dict[str, Any]] = []
        self._summary_text: str = ""

    def _add_spec(self, spec: Dict[str, Any]) -> None:
        name = spec.get("name")
        if not name:
            return
        self.specs = [item for item in self.specs if item.get("name") != name]
        self.specs.append(spec)
        self._known[name] = spec
        self._props[name] = set(
            (spec.get("parameters") or {}).get("properties", {}) or {})
        self._names = ToolNameMap(list(self._known))

    # ------------------------------------------------------------- messaging
    def _size(self) -> int:
        return sum(len(str(message.get("content") or ""))
                   + len(json.dumps(message.get("tool_calls") or [], default=str))
                   for message in self._messages)

    def _initial_messages(self, user_message: str,
                          history: Optional[List[Dict]],
                          lessons: List[str]) -> List[Dict[str, Any]]:
        system = self.system_prompt
        if lessons:
            system += "\n\nLessons from earlier runs (apply when relevant):\n" + "\n".join(
                f"- {clip(item, 300)}" for item in lessons
            )
        messages: List[Dict[str, Any]] = [{"role": "system", "content": system}]
        for entry in list(history or [])[-self.cfg.history_limit:]:
            role = str(entry.get("role") or "")
            content = str(entry.get("content") or "")
            if role in {"user", "assistant"} and content:
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": user_message})
        return messages

    def _current_turn_start(self) -> int:
        """Return the index of the latest real user instruction.

        Compaction may only rewrite history before this point.  The forced
        final-answer note is a synthetic user message, so it must not be
        mistaken for the current instruction.
        """
        final_note = getattr(self, "_final_note", None)
        for index in range(len(self._messages) - 1, 0, -1):
            message = self._messages[index]
            if final_note is not None and message is final_note:
                continue
            if (message.get("role") == "user"
                    and not message.get("tool_calls")):
                return index
        return 0

    async def _maybe_compact(self) -> None:
        """Replace old turns with a summary when the context is filling up."""
        if not self.cfg.compaction:
            return
        budget = max(1000, int(self.cfg.max_prompt_chars))
        if total_chars(self._messages) < budget * max(0.1, min(self.cfg.compaction_threshold, 0.95)):
            return
        # Summarise only completed history.  Include the current instruction
        # so the planner keeps it, but never accept a plan that compresses the
        # current turn's own tool work.
        turn_start = self._current_turn_start()
        history = self._messages[:turn_start + 1]
        plan = plan_compaction(
            history, keep_recent_chars=max(400, self.cfg.keep_recent_tokens * 4))
        if plan is None or plan.post_user:
            return
        before = estimate_tokens(self._messages)
        region = self._messages[plan.start:plan.end]
        model = self.cfg.compaction_model or self.model
        summary = await summarize(
            self.runtime, self.agent_id, region, self._summary_text,
            model=model, max_tokens=self.cfg.max_summary_tokens,
        )
        if not summary:
            self._emit("check", level="warn",
                       text="Context compaction failed; falling back to truncation.")
            return
        merged = merge_summary(
            self._summary_text, summary, max_chars=self.cfg.max_summary_tokens * 4)
        self._messages = apply_plan(self._messages, plan, merged)
        self._summary_text = merged
        after = estimate_tokens(self._messages)
        self._emit(
            "compaction",
            before_tokens=before,
            after_tokens=after,
            summary_chars=len(merged),
            messages_replaced=plan.end - plan.start,
            model=model,
        )
        logger.info("[{}] compacted {} -> {} tokens", self.agent_id, before, after)

    def _compact_call_arguments(self, message_index: int,
                                call_index: int) -> int:
        """Replace one tool call's arguments and return the bytes saved."""
        message = self._messages[message_index]
        calls = message.get("tool_calls") or []
        if call_index >= len(calls):
            return 0
        call = calls[call_index]
        function = call.get("function")
        if not isinstance(function, dict):
            return 0
        old = function.get("arguments")
        if (isinstance(old, dict)
                and old.get(TOOL_CALL_COMPACTED) == "arguments omitted"):
            return 0
        before = len(json.dumps(call, default=str))
        function["arguments"] = compact_tool_call_arguments(old)
        after = len(json.dumps(call, default=str))
        if after >= before:
            function["arguments"] = old
            return 0
        return before - after

    def _compact_tool_calls(self, skip_recent: int = 0) -> None:
        """Compact tool-call argument payloads, oldest first.

        The newest ``skip_recent`` calls keep their arguments so the model can
        still see what it recently asked a tool to do.
        """
        refs = [
            (message_index, call_index)
            for message_index, message in enumerate(self._messages)
            for call_index, _call in enumerate(message.get("tool_calls") or [])
        ]
        if skip_recent > 0:
            refs = refs[:-skip_recent] if skip_recent < len(refs) else []
        size = self._size()
        for message_index, call_index in refs:
            if size <= self.cfg.max_prompt_chars:
                return
            size -= self._compact_call_arguments(message_index, call_index)

    def _compact(self) -> None:
        """Bound the prompt while preserving the active turn.

        Reduction order, cheapest and least destructive first:
        1. old tool-result bodies,
        2. tool-call arguments outside the recent window,
        3. completed history before the current instruction,
        4. the remaining recent tool-call arguments, oldest first.
        """
        tool_indices = [i for i, message in enumerate(self._messages)
                        if message.get("role") == "tool"]
        keep = max(0, self.cfg.keep_recent_tools)
        for index in tool_indices[:-keep] if keep else tool_indices:
            content = str(self._messages[index].get("content") or "")
            if len(content) > self.cfg.old_tool_chars:
                self._messages[index]["content"] = clip(content, self.cfg.old_tool_chars)
        if self._size() <= self.cfg.max_prompt_chars:
            return

        self._compact_tool_calls(skip_recent=keep)
        if self._size() <= self.cfg.max_prompt_chars:
            return

        while self._size() > self.cfg.max_prompt_chars and len(self._messages) > 3:
            if len(self._messages) > 1 and is_summary(self._messages[1]):
                start = 2
            else:
                start = 1 if self._messages[0].get("role") == "system" else 0
            # Never delete the current instruction or anything that follows
            # it.  The final-answer note is a synthetic user message sitting
            # after the turn, so it cannot be used as a deletion boundary.
            turn_start = self._current_turn_start()
            if start >= turn_start:
                break
            next_user = next(
                (i for i in range(start + 1, turn_start + 1)
                 if self._messages[i].get("role") == "user"
                 and not self._messages[i].get("tool_calls")),
                None,
            )
            if next_user is None:
                break
            del self._messages[start:next_user]

        if self._size() <= self.cfg.max_prompt_chars:
            return
        self._compact_tool_calls(skip_recent=0)

    # -------------------------------------------------------------- progress
    def _emit(self, type_: str, **fields: Any) -> None:
        if not self.on_event:
            return
        event = {"type": type_, "ts": time.time(), **fields}
        if self.source:
            event["agent"] = self.source
        try:
            self.on_event(event)
        except Exception as exc:  # progress must never break the run
            logger.debug("progress callback failed: {}", exc)

    def _check_cancelled(self) -> None:
        if cancellation.is_cancelled(self._run_id):
            raise cancellation.RunCancelled()

    def _cancelled_result(self) -> LoopResult:
        self._emit("check", level="warn", text="Run cancelled by the user.")
        good = [step for step in self._steps
                if step.kind == "tool" and step.ok]
        text = ("Stopped at your request."
                + (f" Last result: {clip(good[-1].observation, 800)}" if good else ""))
        return LoopResult(text=text, steps=self._steps, stopped="cancelled")

    def _repeat_result(self, step: Step) -> LoopResult:
        self._emit(
            "check", level="warn",
            text="Stopping: repeated identical tool calls made no progress.")
        text = (
            "The run stopped because the same tool call was repeated without "
            f"progress. Last call: {step.tool}. Change the arguments or use a "
            "different tool.")
        return LoopResult(text=text, steps=self._steps, stopped="repeat")

    def _unverified_result(self, verification, draft: str = "") -> LoopResult:
        self._emit("check", level="warn",
                   text="Task finished without required verification evidence.")
        warning = ("Changes were made, but the required verification was not "
                   "completed. The task is incomplete.")
        if verification.reason:
            warning += f" {verification.reason}"
        draft = (draft or "").strip()
        text = f"{draft}\n\n{warning}" if draft else warning
        return LoopResult(
            text=text, steps=self._steps, stopped="unverified",
            verification=verification.to_dict(),
        )

    def _truncated_result(self) -> LoopResult:
        self._emit("check", level="warn",
                   text="Model output limit reached before completion.")
        good = [step for step in self._steps
                if step.kind == "tool" and step.ok]
        text = ("The model output limit was reached before the task finished. "
                "The partial response was discarded.")
        if good:
            text += f" Last successful tool result: {clip(good[-1].observation, 800)}"
        return LoopResult(text=text, steps=self._steps, stopped="max_tokens")

    # ------------------------------------------------------------------- llm
    async def _chat(self, tools: Optional[List[Dict[str, Any]]]) -> ChatResponse:
        await self._maybe_compact()
        self._compact()
        payload = {
            "agent_id": self.agent_id,
            "messages": self._messages,
            "tools": tools or None,
            "model": self.model,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "user_id": self._user_id,
            "organization_id": self._organization_id,
        }
        last_error: Optional[BaseException] = None
        for attempt in range(2):
            try:
                response = await asyncio.wait_for(
                    self.runtime.chat_llm(**payload),
                    timeout=max(10.0, float(self.cfg.llm_timeout)),
                )
                if response is None:
                    raise RuntimeError("the model returned no response")
                return response
            except NativeToolsUnavailable:
                raise
            except asyncio.TimeoutError as exc:
                last_error = exc
            except Exception as exc:
                last_error = exc
                if not getattr(self.runtime, "chat_llm", None):
                    raise NativeToolsUnavailable(str(exc)) from exc
            if attempt == 0:
                self._emit("check", level="warn",
                           text="The model did not answer in time; retrying once.")
        if isinstance(last_error, asyncio.TimeoutError):
            raise TimeoutError(
                f"model did not answer within {self.cfg.llm_timeout:.0f}s")
        raise RuntimeError(str(last_error or "the model returned no answer"))

    async def _stream(self, tools: Optional[List[Dict[str, Any]]]) -> ChatResponse:
        """Consume a streaming turn, falling back to the buffered call."""
        streamer = getattr(self.runtime, "stream_chat", None)
        if not self.cfg.streaming or not callable(streamer):
            return await self._chat(tools)
        await self._maybe_compact()
        self._compact()
        payload = {
            "agent_id": self.agent_id,
            "messages": self._messages,
            "tools": tools or None,
            "model": self.model,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "user_id": self._user_id,
            "organization_id": self._organization_id,
        }
        text_parts: List[str] = []
        pending: List[str] = []
        started = time.monotonic()
        first_delta: Optional[float] = None
        last_emit = started
        try:
            stream = streamer(**payload)
            while True:
                try:
                    event = await asyncio.wait_for(
                        stream.__anext__(), timeout=max(10.0, float(self.cfg.llm_timeout)))
                except StopAsyncIteration:
                    break
                event_type = event.get("type") if isinstance(event, dict) else ""
                if event_type == "text_delta":
                    chunk = str(event.get("text") or "")
                    if not chunk:
                        continue
                    text_parts.append(chunk)
                    pending.append(chunk)
                    now = time.monotonic()
                    if first_delta is None:
                        first_delta = now
                    if now - last_emit >= 0.05 or sum(map(len, pending)) >= 40:
                        self._emit("assistant_delta", text="".join(pending))
                        pending = []
                        last_emit = now
                elif event_type == "done":
                    response = event.get("response")
                    if not isinstance(response, ChatResponse):
                        continue
                    if pending:
                        self._emit("assistant_delta", text="".join(pending))
                        pending = []
                    if not response.text and text_parts:
                        response.text = "".join(text_parts)
                    usage = response.usage or {}
                    completion_tokens = int(usage.get("completion_tokens", 0) or 0)
                    elapsed = max(0.001, time.monotonic() - started)
                    self._emit(
                        "metrics",
                        ttft_ms=(int((first_delta - started) * 1000)
                                 if first_delta else None),
                        completion_tokens=completion_tokens,
                        total_tokens=int(usage.get("total_tokens", 0) or 0),
                        tokens_per_second=(round(completion_tokens / elapsed, 1)
                                           if completion_tokens else 0),
                    )
                    return response
        except NativeToolsUnavailable:
            raise
        except Exception as exc:
            if text_parts:
                logger.warning("[{}] stream interrupted: {}", self.agent_id, exc)
                self._emit("check", level="warn",
                           text="The stream was interrupted; keeping the partial answer.")
                return ChatResponse(text="".join(text_parts))
            logger.warning("[{}] streaming failed; retrying buffered: {}",
                           self.agent_id, exc)
            return await self._chat(tools)
        if text_parts:
            return ChatResponse(text="".join(text_parts))
        return await self._chat(tools)

    # ----------------------------------------------------------------- tools
    def _tool_timeout(self, name: str) -> float:
        value = self.cfg.tool_timeouts.get(name)
        if value is None:
            value = self.cfg.tool_timeouts.get(name.split(".")[-1])
        try:
            return max(1.0, float(value)) if value is not None else self.cfg.tool_timeout
        except (TypeError, ValueError):
            return self.cfg.tool_timeout

    def _safe(self, name: str) -> bool:
        if name in self.extra_tools:
            return False
        spec = self._known.get(name) or {}
        effect = str(spec.get("side_effects") or "write")
        return effect in _SAFE_EFFECTS

    def _canonical_action(self, name: str,
                          params: Optional[Dict[str, Any]] = None
                          ) -> Optional[str]:
        resolver = getattr(self.runtime, "tool_preferred_action", None)
        if callable(resolver):
            try:
                action = resolver(name, params)
                if action:
                    return str(action)
            except Exception:
                pass
        spec = self._known.get(name) or {}
        actions = [str(item) for item in (spec.get("actions") or [])]
        for candidate in ("execute", "write", "read"):
            if candidate in actions:
                return candidate
        return actions[0] if actions else None

    def _decision(self, name: str, params: Dict[str, Any]) -> tuple:
        """Return (Decision, reason, canonical action) for one call."""
        action = self._canonical_action(name, params)
        checker = getattr(self.runtime, "tool_policy_decision", None)
        if callable(checker):
            try:
                policy = checker(name, action, params)
            except Exception as exc:
                logger.debug("policy check failed for {}: {}", name, exc)
                policy = None
            if policy is not None:
                if policy.decision.value == "deny":
                    return Decision.deny, policy.reason, action
                if policy.decision.value == "ask":
                    return Decision.ask, policy.reason, action
        return Decision.allow, None, action

    async def _await_approval(self, name: str, params: Dict[str, Any],
                              action: Optional[str], reason: str,
                              proposal: Optional[Dict[str, Any]] = None):
        waiter = getattr(self.runtime, "await_tool_approval", None)
        if not callable(waiter):
            return None
        clean = {key: value for key, value in params.items()
                 if key not in {"user_id", "device_id", "tool_name", "required_action"}}

        def on_request(request: Dict[str, Any]) -> None:
            self._emit(
                "approval_required",
                approval_id=request.get("id"),
                run_id=self._run_id,
                tool=name,
                action=action,
                reason=reason,
                arguments=_preview(clean),
                proposal=request.get("proposal") or proposal,
                context=request.get("context") or (
                    self._permission_context.to_dict()
                    if self._permission_context else None),
                expires_at=request.get("expires_at"),
            )

        context = (self._permission_context.to_dict()
                   if getattr(self, "_permission_context", None) else None)
        outcome = await waiter(
            name, action, clean, reason=reason,
            run_id=self._run_id, user_id=self._user_id,
            agent_id=self.agent_id, proposal=proposal, context=context,
            on_request=on_request,
        )
        self._emit(
            "approval_resolved",
            approval_id=getattr(outcome, "approval_id", None),
            run_id=self._run_id,
            tool=name,
            status=getattr(outcome, "status", "unknown"),
        )
        return outcome

    async def _call_tool(self, name: str, params: Dict[str, Any],
                         approval_id: Optional[str] = None) -> Step:
        if cancellation.is_cancelled(self._run_id):
            return Step("cancelled", name, params,
                        "Run cancelled by the user.", ok=False)
        params = {key: value for key, value in params.items()
                  if key not in {"user_id", "tool_name", "required_action"}}
        grant_id = None
        if name not in self._known:
            return Step("tool", name, params,
                        f"ERROR: '{name}' is not an available tool. "
                        f"Valid tools: {', '.join(list(self._known)[:30])}",
                        ok=False)
        if not approval_id:
            decision, reason, action = self._decision(name, params)
            if decision is Decision.deny:
                self._emit("check", level="warn", text=f"Permission denied for {name}.")
                return Step("tool", name, params,
                            f"ERROR: permission denied for '{name}' by this agent's policy.",
                            ok=False)
            if decision is Decision.ask:
                clean = {key: value for key, value in params.items()
                         if key != "device_id"}
                context = getattr(self, "_permission_context", None)
                delegated = bool(getattr(context, "delegated", False))
                proactive = bool(getattr(context, "proactive", False))
                grant_finder = getattr(self.runtime, "find_run_grant", None)
                grant = None
                if callable(grant_finder):
                    grant = grant_finder(
                        name, action, clean,
                        run_id=self._run_id, user_id=self._user_id,
                        agent_id=self.agent_id,
                        organization_id=self._organization_id,
                        workspace_root=self._workspace,
                        conversation_id=getattr(context, "conversation_id", None),
                        project_id=getattr(context, "project_id", None),
                        workspace_id=getattr(context, "workspace_id", None),
                        delegated=delegated,
                    )
                if grant:
                    grant_id = grant.get("id")
                else:
                    finder = getattr(self.runtime, "find_run_approval", None)
                    previous = None
                    if callable(finder) and not delegated:
                        previous = finder(
                            name, action, clean,
                            run_id=self._run_id, user_id=self._user_id,
                        )
                    if previous:
                        # An identical call was already approved in this run.
                        approval_id = previous.get("id")
                    else:
                        proposer = getattr(
                            self.runtime, "approval_proposal", None)
                        proposal = None
                        if callable(proposer):
                            proposal = proposer(
                                name, action, clean,
                                user_id=self._user_id, agent_id=self.agent_id,
                                organization_id=self._organization_id,
                                workspace_root=self._workspace,
                            )
                        if proactive:
                            requester = getattr(
                                self.runtime, "request_tool_approval", None)
                            request = None
                            if callable(requester):
                                request = requester(
                                    name, action, clean, reason=reason or "",
                                    run_id=self._run_id, user_id=self._user_id,
                                    agent_id=self.agent_id, proposal=proposal,
                                    context=(context.to_dict()
                                             if context is not None else None),
                                )
                            approval = (request or {}).get("id")
                            self._emit(
                                "check", level="warn",
                                text=(f"Approval required for {name}; "
                                      "background run will not wait."))
                            return Step(
                                "tool", name, params,
                                ("APPROVAL_REQUIRED: this background run cannot "
                                 "wait for approval."
                                 + (f" approval_id={approval}" if approval else "")
                                 + " A notification was created; approving it "
                                   "allows matching future calls."),
                                ok=False)
                        outcome = await self._await_approval(
                            name, params, action, reason or "",
                            proposal=proposal)
                        if outcome is None:
                            return Step("tool", name, params,
                                        "ERROR: this call needs approval but no approval "
                                        "service is available.", ok=False)
                        if getattr(outcome, "status", "") != "approved":
                            status = getattr(outcome, "status", "denied")
                            return Step("tool", name, params,
                                        f"ERROR: approval {status}: {reason or ''}".strip(),
                                        ok=False)
                        approval_id = getattr(outcome, "approval_id", None)
        else:
            action = self._canonical_action(name, params)
        ident = {"user_id": self._user_id}
        if self._device_id:
            ident["device_id"] = self._device_id
        if name.startswith("database."):
            props = self._props.get(name) or set()
            if "vira_caller_user_id" in props:
                params = dict(params)
                params["vira_caller_user_id"] = self._user_id
        if "." in name and name not in self.extra_tools:
            props = self._props.get(name)
            if props:
                params = {key: value for key, value in params.items() if key in props}
            ident = {}
        self._tool_seq += 1
        call_id = f"{self.source or 'main'}-{self._tool_seq}"
        started = time.monotonic()
        self._emit("tool_start", id=call_id, tool=name,
                   params=_preview(params))
        user_token = tool_context.caller_user_id.set(self._user_id)
        org_token = tool_context.organization_id.set(self._organization_id)
        run_token = tool_context.run_id.set(self._run_id)
        workspace_token = tool_context.workspace.set(self._workspace)
        context_token = tool_context.permission_context.set(
            self._permission_context)
        try:
            if name == "tool_search" and self.catalog is not None:
                query = str(params.get("query", "")).strip()
                try:
                    limit = int(params.get("limit", 8))
                except (TypeError, ValueError):
                    limit = 8
                matches = self.catalog.search(query, limit=limit)
                for spec in matches:
                    self._add_spec(spec.as_dict())
                text = json.dumps([
                    {"name": spec.name, "description": spec.description,
                     "category": spec.category, "tags": spec.tags}
                    for spec in matches
                ], ensure_ascii=False)
                step = Step("tool", name, params, text, ok=True)
            else:
                if name in self.extra_tools:
                    coro = self.extra_tools[name](params)
                else:
                    call_kwargs = {**ident, **params}
                    if approval_id:
                        call_kwargs["approval_id"] = approval_id
                    if grant_id:
                        call_kwargs["grant_id"] = grant_id
                    if action:
                        call_kwargs["required_action"] = action
                    coro = self.runtime.use_tool(self.agent_id, name, **call_kwargs)
                raw = await asyncio.wait_for(coro, timeout=self._tool_timeout(name))
                text = tool_result_text(raw)
                if looks_injecting(text):
                    self._emit("check", level="warn",
                               text=f"{name} returned instruction-like text; treating it as untrusted data.")
                failed = bool(getattr(raw, "is_error", False))
                observation = ("ERROR: " if failed else "") + text
                structured = dict(
                    getattr(raw, "structured_content", {}) or {})
                spec = self._known.get(name) or {}
                step = Step(
                    "tool", name, params, observation, ok=not failed,
                    structured=structured,
                    mutates=is_mutation(name, action, params, spec),
                    verification=evidence_for(
                        name, params, structured, not failed, call_id),
                )
        except asyncio.TimeoutError:
            step = Step("tool", name, params,
                        f"ERROR: timed out after {self._tool_timeout(name):.0f}s",
                        ok=False)
        except Exception as exc:
            logger.warning(f"[{self.agent_id}] tool {name} failed: {exc}")
            step = Step("tool", name, params,
                        f"ERROR: {type(exc).__name__}: {exc}", ok=False)
        finally:
            tool_context.caller_user_id.reset(user_token)
            tool_context.organization_id.reset(org_token)
            tool_context.run_id.reset(run_token)
            tool_context.workspace.reset(workspace_token)
            tool_context.permission_context.reset(context_token)
        self._emit("tool_end", id=call_id, tool=name, ok=step.ok,
                   ms=int((time.monotonic() - started) * 1000),
                   preview=clip(step.observation, 700))
        return step

    @staticmethod
    def _repeatable_after_mutation(name: str,
                                   params: Dict[str, Any]) -> bool:
        """Verification commands may legitimately run again after an edit."""
        if name in {"shell.run", "vira.verify"}:
            return True
        if name == "workspace.sandbox":
            operation = str((params or {}).get("operation") or "").lower()
            if not operation:
                operation = ("execute"
                             if (params or {}).get("command") is not None
                             else "list")
            return operation in {"execute", "install"}
        return False

    async def _execute(self, calls: List[ToolCall]) -> List[Step]:
        seen = getattr(self, "_seen", set())
        batch_seen: set = set()
        prepared: List[tuple] = []
        repeated: Dict[int, Step] = {}
        for index, call in enumerate(calls):
            real = self._names.real(call.name)
            params = call.arguments or {}
            signature = (real, json.dumps(params, sort_keys=True, default=str))
            if self._repeatable_after_mutation(real, params):
                signature = (*signature, self._mutation_epoch)
            if signature in seen or signature in batch_seen:
                self._emit("check", level="warn",
                           text=f"Skipped a repeated call to {real}; changing approach.")
                repeated[index] = Step(
                    "repeat", real, params,
                    "ERROR: identical call already made. Use its earlier "
                    "result or change the parameters.", ok=False)
                continue
            batch_seen.add(signature)
            prepared.append((index, call, real, params))

        completed: Dict[int, Step] = {}
        if (len(prepared) > 1
                and all(self._safe(real) for _, _, real, _ in prepared)
                and all(self._decision(real, params)[0] is not Decision.ask
                        for _, _, real, params in prepared)):
            limit = max(1, int(self.cfg.max_parallel))
            semaphore = asyncio.Semaphore(limit)

            async def guarded(real: str, params: Dict[str, Any]) -> Step:
                async with semaphore:
                    return await self._call_tool(real, params)

            results = await asyncio.gather(*[
                guarded(real, params) for _, _, real, params in prepared
            ])
            completed = {index: step for (index, _, _, _), step
                         in zip(prepared, results)}
        else:
            for index, _, real, params in prepared:
                completed[index] = await self._call_tool(real, params)

        if any(getattr(step, "mutates", False) and getattr(step, "ok", False)
               for step in completed.values()):
            self._mutation_epoch += 1
        self._seen = seen | batch_seen
        return [completed.get(index) or repeated[index]
                for index in range(len(calls))]

    # ------------------------------------------------------------------- run
    def _assistant_message(self, text: str, calls: List[ToolCall]) -> Dict[str, Any]:
        message: Dict[str, Any] = {"role": "assistant", "content": text}
        if calls:
            message["tool_calls"] = [
                {
                    "id": call.id or f"call_{index}",
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": call.arguments or {},
                    },
                }
                for index, call in enumerate(calls)
            ]
        return message

    def _tool_message(self, call: ToolCall, step: Step) -> Dict[str, Any]:
        return {
            "role": "tool",
            "tool_call_id": call.id or "",
            "tool_name": call.name,
            "content": wrap(
                call.name, clip(step.observation, self.cfg.max_tool_chars),
                limit=self.cfg.max_tool_chars + 200),
        }

    async def _final(self, note: str) -> LoopResult:
        if not getattr(self, "_final_note_added", False):
            self._messages.append({"role": "user", "content": note})
            self._final_note_added = True
        try:
            response = await self._stream(None)
        except NativeToolsUnavailable:
            raise
        except Exception as exc:
            logger.warning("[{}] final answer failed: {}", self.agent_id, exc)
            response = ChatResponse(text="")
        text = (response.text or "").strip()
        if not text:
            good = [step for step in self._steps if step.kind == "tool" and step.ok]
            text = ("I ran out of steps before finishing. Last result: "
                    + clip(good[-1].observation, 800)) if good else \
                "I could not complete this: the tools I tried did not return usable results."
        answer = split_reasoning(text)["answer"] or text
        verification = evaluate_verification(
            self.cfg.verification, self._steps)
        stopped = self._stopped
        if not verification.complete:
            stopped = "unverified"
            note = (" Changes were made, but the required verification was "
                    "not completed, so the task is incomplete.")
            if verification.reason:
                note += f" {verification.reason}"
            answer += note
            self._emit("check", level="warn",
                       text="Task finished without required verification evidence.")
        return LoopResult(text=answer, steps=self._steps, stopped=stopped,
                          verification=verification.to_dict())

    def _tool_specs(self) -> List[Dict[str, Any]]:
        return [
            _function_spec(spec, self._names.wire(spec["name"]))
            for spec in self.specs if spec.get("name")
        ]

    async def run(
        self,
        user_message: str,
        history: Optional[List[Dict]] = None,
        lessons: Optional[List[str]] = None,
        user_id=None,
        device_id=None,
        organization_id=None,
        run_id=None,
        workspace=None,
        conversation_id=None,
        agent_role=None,
        parent_run_id=None,
        delegation_chain=(),
        project_id=None,
        workspace_id=None,
        sandbox_id=None,
        schedule_id=None,
        workflow_id=None,
        workflow_step_id=None,
        proactive=False,
    ) -> LoopResult:
        self._user_id = user_id
        self._device_id = device_id
        self._organization_id = organization_id
        self._run_id = run_id
        self._workspace = workspace
        self._permission_context = PermissionContext(
            principal_id=user_id,
            organization_id=organization_id,
            device_id=device_id,
            agent_id=self.agent_id,
            agent_role=agent_role or self.agent_id,
            conversation_id=conversation_id,
            run_id=run_id,
            parent_run_id=parent_run_id,
            project_id=project_id,
            workspace_id=workspace_id,
            sandbox_id=sandbox_id,
            delegation_chain=tuple(delegation_chain or ()),
            schedule_id=schedule_id,
            workflow_id=workflow_id,
            workflow_step_id=workflow_step_id,
            proactive=bool(proactive),
        )
        self._steps: List[Step] = []
        self._seen: set = set()
        self._mutation_epoch = 0
        self._repeat_streak = 0
        self._messages = self._initial_messages(user_message, history, lessons or [])
        self._stopped = "final"
        self._final_note_added = False
        self._final_note: Optional[Dict[str, Any]] = None
        started = time.monotonic()
        total_tool_chars = 0
        truncated_continuations = 0
        verification_continuations = 0
        reserve = 0
        if self.cfg.verification != "none":
            reserve = 1 + max(0, int(self.cfg.verification_retries))
        total_steps = max(1, self.cfg.max_steps + reserve)

        for index in range(total_steps):
            if cancellation.is_cancelled(self._run_id):
                return self._cancelled_result()
            if time.monotonic() - started > self.cfg.max_seconds:
                self._stopped = "budget"
                self._emit("check", level="warn",
                           text="Time budget reached; writing the best answer so far.")
                break
            if total_tool_chars > self.cfg.max_total_tool_chars:
                self._stopped = "budget"
                self._emit("check", level="warn",
                           text="Tool output budget reached; writing the best answer so far.")
                break
            final_step = index == total_steps - 1
            self._emit("status", label="Writing the final answer" if final_step
                       else "Thinking", step=index + 1)
            if final_step:
                self._final_note = {
                    "role": "user",
                    "content": "Tool step limit reached. Do NOT call tools. Write the "
                               "final answer now using the observations above, and say "
                               "what is still unknown.",
                }
                self._messages.append(self._final_note)
                self._final_note_added = True
            response = await self._stream(
                self._tool_specs() if not final_step else None)
            text = (response.text or "").strip()
            calls = list(response.tool_calls or [])
            truncated = str(response.finish_reason or "").lower() in {
                "length", "max_tokens",
            }
            if truncated:
                self._emit(
                    "check", level="warn",
                    text="Model output was truncated by the output limit.")
                if (not final_step
                        and truncated_continuations
                        < self.cfg.max_output_continuations):
                    truncated_continuations += 1
                    if text:
                        self._messages.append({
                            "role": "assistant", "content": text,
                        })
                    self._messages.append({
                        "role": "user",
                        "content": (
                            "Your previous response was truncated by the output "
                            "limit. Continue with the next concrete step. If you "
                            "were writing a large file, split it into smaller "
                            "tool calls instead of returning a partial final "
                            "answer."),
                    })
                    continue
                self._stopped = "max_tokens"
                break
            if not calls:
                if text:
                    verification = evaluate_verification(
                        self.cfg.verification, self._steps)
                    if not verification.complete:
                        if (not final_step
                                and verification_continuations
                                < self.cfg.verification_retries):
                            verification_continuations += 1
                            self._messages.append({
                                "role": "assistant", "content": text,
                            })
                            self._messages.append({
                                "role": "user",
                                "content": (
                                    "You made changes but have not recorded "
                                    "verification evidence. Verify the work now "
                                    "with an appropriate command, read-back, "
                                    "media probe or source check. For work that "
                                    "cannot be command-verified, call vira.verify "
                                    "with the checks you performed. Do not claim "
                                    "success yet."),
                            })
                            self._emit(
                                "check", level="warn",
                                text="Waiting for required verification.")
                            continue
                        return self._unverified_result(
                            verification,
                            split_reasoning(text)["answer"] or text)
                    self._emit("thought", text=clip(
                        split_reasoning(text)["thought"], 1500))
                    return LoopResult(
                        text=split_reasoning(text)["answer"] or text,
                        steps=self._steps, stopped="final",
                        verification=verification.to_dict())
                self._messages.append({
                    "role": "user",
                    "content": "Your last reply was empty. Answer the request, or call a tool.",
                })
                continue

            if text:
                thought = split_reasoning(text)["thought"] or text
                self._emit("thought", text=clip(thought, 1500))
            self._messages.append(self._assistant_message(text, calls))
            if len(calls) > 1:
                self._emit("status", label=f"Running {len(calls)} tools",
                           step=index + 1)
            steps = await self._execute(calls)
            for call, step in zip(calls, steps):
                self._messages.append(self._tool_message(call, step))
                total_tool_chars += len(step.observation)
            self._steps.extend(steps)
            if any(step.kind == "cancelled" for step in steps):
                return self._cancelled_result()
            if steps and all(step.kind == "repeat" for step in steps):
                self._repeat_streak += 1
            else:
                self._repeat_streak = 0
            if self._repeat_streak >= max(1, self.cfg.max_repeat_streak):
                return self._repeat_result(steps[-1])
            # If the model ended its turn with calls but no follow-up text, it
            # will see the tool results on the next iteration.

        if self._stopped == "max_tokens":
            return self._truncated_result()
        if self._stopped == "final":
            self._stopped = "max_steps"
        self._emit("check", level="warn",
                   text="Step limit reached; writing the best answer from what I found.")
        return await self._final(
            "Tool step limit reached. Do NOT call tools. Write the final answer "
            "now using the observations above, and say what is still unknown."
        )


def _preview(params: Dict[str, Any]) -> Dict[str, Any]:
    return {
        str(key): clip(
            value if isinstance(value, str)
            else json.dumps(value, default=str, ensure_ascii=False), 300)
        for key, value in list((params or {}).items())[:8]
    }
