"""Reusable LLM + tool-loop agent.

Subclass this instead of reimplementing discovery, prompting, the tool loop,
delegation and lesson learning.  ``ChatAgent`` is a thin subclass that only maps
chat events to responses; a developer can build a research, coding or support
agent the same way by setting a prompt and a tool policy.

Authoring::

    class Researcher(LLMAgent):
        name = "researcher"
        async def execute(self, request):
            result = await super().execute(request)
            result.data["citations"] = ...
            return result
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from loguru import logger

from vira.agent.base_agent import BaseAgent, TaskRequest, TaskResult
from vira.agent.context_assembler import (
    ContextAssembler,
    ContextAssemblyConfig,
)
from vira.agent.profiles.loader import (
    AgentDefinition,
    definitions_version,
    load_definitions,
    profile_expose_config,
)
from vira.agent.lessons import LessonStore
from vira.agent.loop_result import LoopResult
from vira.agent.native_loop import NativeLoop, NativeLoopConfig
from vira.agent.prompt import native_system_prompt, server_instruction_block
from vira.agent.questions import make_question_tool, question_spec
from vira.agent.skills import discover_skills, make_skill_tool, skill_spec
from vira.agent.subagents import (
    SubagentLimits,
    event_sink,
    manager as subagent_manager,
    parent_events_for,
)
from vira.agent.todos import make_todo_tool, todo_spec
from vira.agent.tooling.toolcalls import clip
from vira.agent.tooling.toolbox import ToolPolicy, Toolbox
from vira.tools.core.catalog import ToolCatalog

DELEGATE = "delegate"
SUBAGENT = "subagent"


class LLMAgent(BaseAgent):
    """Prompt + tool loop + optional specialist delegation."""

    def __init__(self, runtime, **config: Any):
        merged = dict(config or {})
        super().__init__(
            name=merged.get("name") or getattr(self, "name", "LLMAgent"),
            description=merged.get("description") or (
                "LLM agent with a multi-step tool loop"),
            runtime=runtime,
            agent_id=merged.get("agent_id"),
            version=merged.get("version", "1.0.0"),
            **{key: value for key, value in merged.items()
               if key not in {"name", "description", "agent_id", "version"}},
        )
        self.config = merged
        self.system_prompt = merged.get("system_prompt") or (
            "You are VIRA, a helpful assistant running on the user's own machine. "
            "Be concise and accurate."
        )
        self.model = merged.get("model")
        self.temperature = float(merged.get("temperature", 0.7))
        self.max_tokens = int(merged.get("max_tokens", 1024))

        self.context_config = ContextAssemblyConfig.from_config(merged)
        self.context_assembler = ContextAssembler(self.context_config)
        self.tool_policy = ToolPolicy.from_config(merged)
        self._toolbox = Toolbox(runtime, self.tool_policy)
        self.pinned_tools = self._toolbox.pinned
        self.instructions = merged.get("instructions") or []

        tool_timeouts = merged.get("tool_timeouts")
        self.tool_timeouts = {
            str(name): float(value) for name, value in tool_timeouts.items()
        } if isinstance(tool_timeouts, dict) else {}
        self.native_config = NativeLoopConfig(
            max_steps=int(merged.get("max_steps", 8)),
            max_output_continuations=int(
                merged.get("max_output_continuations", 2)),
            verification=str(merged.get("verification", "none")),
            verification_retries=int(merged.get("verification_retries", 1)),
            max_repeat_streak=int(merged.get("max_repeat_streak", 2)),
            max_tool_chars=int(merged.get("max_tool_chars", 6000)),
            old_tool_chars=int(merged.get("old_tool_chars", 600)),
            max_prompt_chars=int(merged.get("max_prompt_chars", 16000)),
            max_total_tool_chars=int(merged.get("max_total_tool_chars", 40000)),
            max_seconds=float(merged.get("max_seconds", 240)),
            tool_timeout=float(merged.get("tool_timeout", 90)),
            tool_timeouts=self.tool_timeouts,
            llm_timeout=float(merged.get("llm_timeout", 300)),
            max_parallel=int(merged.get("max_parallel_tools", 4)),
            history_limit=int(merged.get("history_limit", 20)),
            streaming=bool(merged.get("streaming", True)),
            compaction=bool(merged.get("compaction", True)),
            compaction_threshold=float(merged.get("compaction_threshold", 0.7)),
            keep_recent_tokens=int(merged.get("keep_recent_tokens", 1200)),
            max_summary_tokens=int(merged.get("max_summary_tokens", 512)),
            compaction_model=merged.get("compaction_model"),
        )
        self.lessons = LessonStore(
            self,
            enabled=bool(merged.get("learn_lessons", True)),
            recall_limit=int(merged.get("lesson_recall_limit", 3)),
        )
        self._delegation = bool(merged.get("delegation", True))
        self.background_subagents = bool(merged.get("background_subagents", True))
        self.subagent_limits = SubagentLimits(
            max_concurrent=int(merged.get("max_subagents", 3)),
            timeout_seconds=float(merged.get("subagent_timeout_seconds", 300)),
            max_depth=int(merged.get("max_subagent_depth", 1)),
        )
        self.todos_enabled = bool(merged.get("todos", True))
        self.skills_enabled = bool(merged.get("skills", True))
        self.skills_dirs = merged.get("skills_dirs") or []
        self.questions_enabled = bool(merged.get("questions", True))
        self.question_timeout = float(merged.get("question_timeout_seconds", 300))
        self.policy_name = str(merged.get("policy") or "chat")
        self.profile_name = merged.get("profile_name")
        self._definitions_dir = merged.get("definitions_dir")
        self.definitions: Dict[str, AgentDefinition] = self._load_definitions()
        self._tools_version = self._registry_version()
        self._definitions_version = definitions_version()
        logger.info("[{}] ready: {} tools, {} sub-agent(s)", self.name,
                    len(self._toolbox.names), len(self.definitions))
        logger.debug("[{}] tools={} sub-agents={}", self.name,
                     self._toolbox.names, list(self.definitions))

    # ------------------------------------------------------------- public surface
    @property
    def available_tools(self) -> List[Dict[str, Any]]:
        return self._toolbox.specs

    @property
    def tool_catalog(self) -> ToolCatalog:
        return self._toolbox.catalog

    def _load_tools(self) -> List[Dict[str, Any]]:
        self._toolbox.refresh(force=True)
        return self._toolbox.specs

    def describe(self) -> Dict[str, Any]:
        return super().describe()

    def _tool_allowed(self, name: str) -> bool:
        return self.tool_policy.exposes(name)

    def _registry_version(self) -> int:
        try:
            return self._toolbox.registry_version()
        except Exception:
            return 0

    def _refresh_capabilities(self) -> None:
        self._toolbox.refresh()
        if self._delegation or self.profile_name:
            # Re-read definitions at the start of each run so file edits apply
            # to new runs without changing an in-flight prompt.
            self.definitions = self._load_definitions()
            self._definitions_version = definitions_version()
            self._apply_profile()
        self.pinned_tools = self._toolbox.pinned

    def _load_definitions(self) -> Dict[str, AgentDefinition]:
        if not (self._delegation or self.profile_name):
            return {}
        return load_definitions(
            [self._definitions_dir] if self._definitions_dir else [])

    def _apply_profile(self) -> None:
        """Refresh a markdown profile at the start of a new run."""
        if not self.profile_name:
            return
        definition = self.definitions.get(self.profile_name)
        if definition is None:
            return
        self.policy_name = definition.policy or self.policy_name
        if definition.prompt:
            self.system_prompt = definition.prompt
        if definition.description:
            self.description = definition.description
        if definition.model:
            self.model = definition.model
        if definition.temperature is not None:
            self.temperature = definition.temperature
        self.native_config.max_steps = max(1, definition.max_steps)
        if definition.expose is not None:
            self.tool_policy = ToolPolicy.from_config(
                profile_expose_config(definition))
            self._toolbox = Toolbox(self.runtime, self.tool_policy)

    # ------------------------------------------------------------------ prompt
    async def _assemble_context(self, request: TaskRequest, query: str,
                                agent_role: Optional[str]) -> str:
        if self.runtime is None or not self.context_config.enabled:
            return ""
        return await self.context_assembler.assemble(
            self.runtime, self.agent_id,
            query=query,
            user_id=request.user_id,
            agent_role=agent_role,
            conversation_id=request.conversation_id,
            organization_id=request.organization_id,
        )

    def _delegable(self) -> Dict[str, AgentDefinition]:
        """Sub-agents that may be launched from this agent."""
        return {
            name: definition
            for name, definition in self.definitions.items()
            if not definition.hidden and definition.mode != "primary"
        }

    def build_native_prompt(self, message: str,
                            tools: Optional[List[Dict[str, Any]]] = None) -> str:
        """Stable system prompt for native tool calling (no schema dump)."""
        tools = tools if tools is not None else self._toolbox.specs
        names = [tool["name"] for tool in tools]
        return native_system_prompt(
            self.system_prompt,
            workspace=(self.current_request().metadata.get("workspace")
                       if self.current_request() else None),
            model=self.model,
            instructions=self.instructions,
            tool_names=names,
            server_instructions=self._toolbox.server_instructions(names),
        )

    # ------------------------------------------------------------------ tools
    def _progress(self, event: Dict[str, Any]) -> None:
        event_type = str(event.get("type", "event"))
        fields = {key: value for key, value in event.items() if key != "type"}
        self.emit_progress(event_type, **fields)

    def _delegate_spec(self) -> List[Dict[str, Any]]:
        delegable = self._delegable()
        if not delegable:
            return []
        roster = "; ".join(f"{d.name}: {d.description}"
                           for d in delegable.values())
        return [{
            "name": DELEGATE,
            "description": f"Hand a self-contained task to a specialist sub-agent. Available: {roster}",
            "parameters": {
                "type": "object",
                "properties": {
                    "agent": {"type": "string"},
                    "task": {"type": "string"},
                },
                "required": ["agent", "task"],
            },
        }]

    def _subagent_spec(self) -> List[Dict[str, Any]]:
        delegable = self._delegable()
        if not self.background_subagents or not delegable:
            return []
        roster = "; ".join(f"{d.name}: {d.description}"
                           for d in delegable.values())
        return [{
            "name": SUBAGENT,
            "description": (
                "Run a specialist in the background with a fresh context. "
                "action=start returns a run_id immediately; status/wait/cancel "
                f"use that id. Available: {roster}"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["start", "status", "wait", "cancel"],
                    },
                    "agent": {"type": "string"},
                    "task": {"type": "string"},
                    "run_id": {"type": "string"},
                    "timeout": {"type": "number"},
                },
                "required": ["action"],
            },
        }]

    def _make_subagent_tool(self, request: TaskRequest):
        async def run_subagent(params: Dict[str, Any]) -> str:
            action = str(params.get("action") or "start").strip().lower()
            run_id = str(params.get("run_id") or "").strip()
            if action == "start":
                definition = self._delegable().get(str(params.get("agent", "")))
                task = str(params.get("task", "")).strip()
                if definition is None:
                    return f"ERROR: unknown agent. Available: {', '.join(self._delegable())}"
                if not task:
                    return "ERROR: 'task' is required"
                if not request.conversation_id:
                    return "ERROR: a subagent needs an active conversation"
                depth = int(request.metadata.get("subagent_depth", 0) or 0) + 1

                async def runner(child_run_id: str) -> str:
                    child = TaskRequest(
                        input={"message": task},
                        user_id=request.user_id,
                        organization_id=request.organization_id,
                        conversation_id=request.conversation_id,
                        device_id=request.device_id,
                        run_id=child_run_id,
                        metadata={
                            **request.metadata,
                            "parent_run_id": request.run_id,
                            "subagent_depth": depth,
                        },
                    )
                    result = await self._run_definition(
                        definition, task, child, run_id=child_run_id,
                        on_event=event_sink(child_run_id))
                    return result.text or "(the subagent returned no text)"

                try:
                    started = await subagent_manager.start(
                        runner=runner,
                        definition=definition.name,
                        task=task,
                        user_id=int(request.user_id or 0),
                        conversation_id=request.conversation_id,
                        parent_run_id=request.run_id,
                        depth=depth,
                        limits=self.subagent_limits,
                        parent_event=parent_events_for(request.run_id),
                    )
                except ValueError as exc:
                    return f"ERROR: {exc}"
                return json.dumps(started, ensure_ascii=False)
            if not run_id:
                return "ERROR: 'run_id' is required for status, wait and cancel"
            if not request.user_id:
                return "ERROR: a subagent needs an authenticated user"
            if action == "status":
                status = subagent_manager.status(run_id, int(request.user_id))
                if status is None:
                    return "ERROR: subagent run not found"
                return json.dumps(status, default=str, ensure_ascii=False)
            if action == "wait":
                try:
                    timeout = float(params.get("timeout") or 120)
                except (TypeError, ValueError):
                    timeout = 120
                timeout = min(max(1.0, timeout), self.subagent_limits.timeout_seconds)
                status = await subagent_manager.wait(run_id, int(request.user_id), timeout)
                if status is None:
                    return "ERROR: subagent run not found"
                return json.dumps(status, default=str, ensure_ascii=False)
            if action == "cancel":
                ok = subagent_manager.cancel(run_id, int(request.user_id))
                if not ok:
                    return "ERROR: subagent run not found or already finished"
                return json.dumps({"run_id": run_id, "status": "cancelled"})
            return f"ERROR: unknown action '{action}'"
        return run_subagent

    def _definition_tools(self, definition: AgentDefinition) -> List[Dict[str, Any]]:
        allowed = definition.expose
        return [tool for tool in self._toolbox.specs
                if allowed is None or tool["name"] in allowed]

    async def _run_definition(
        self,
        definition: AgentDefinition,
        task: str,
        request: TaskRequest,
        *,
        run_id: Optional[str] = None,
        on_event=None,
    ) -> LoopResult:
        """Run one markdown specialist with a fresh context."""
        tools = self._definition_tools(definition)
        catalog = ToolCatalog(tools)
        selected = catalog.select(task, limit=8)
        emit = on_event or self._progress
        child_run_id = run_id if run_id is not None else request.run_id

        context_text = await self._assemble_context(
            request, task, definition.name)
        system_prompt = definition.prompt
        server_note = server_instruction_block(
            self._toolbox.server_instructions(
                [tool["name"] for tool in selected]))
        if server_note:
            system_prompt += "\n\n" + server_note
        if context_text:
            system_prompt += "\n\n" + context_text
        loop = NativeLoop(
            self.runtime, self.agent_id, system_prompt, selected,
            NativeLoopConfig(
                max_steps=definition.max_steps,
                max_tool_chars=self.native_config.max_tool_chars,
                max_prompt_chars=self.native_config.max_prompt_chars,
                old_tool_chars=self.native_config.old_tool_chars,
                tool_timeout=self.native_config.tool_timeout,
                llm_timeout=self.native_config.llm_timeout,
                streaming=self.native_config.streaming,
                compaction=self.native_config.compaction,
                compaction_threshold=self.native_config.compaction_threshold,
                keep_recent_tokens=self.native_config.keep_recent_tokens,
                max_summary_tokens=self.native_config.max_summary_tokens,
                compaction_model=self.native_config.compaction_model,
                max_output_continuations=(
                    self.native_config.max_output_continuations),
                verification=definition.verification,
                verification_retries=self.native_config.verification_retries,
                max_repeat_streak=self.native_config.max_repeat_streak,
            ),
            model=definition.model or self.model,
            temperature=(definition.temperature
                         if definition.temperature is not None else self.temperature),
            max_tokens=definition.max_tokens or self.max_tokens,
            on_event=emit, source=definition.name,
            resolve_specs=tools, catalog=catalog,
        )
        chain = tuple(request.metadata.get("delegation_chain") or ())
        if self.name and self.name not in chain:
            chain += (self.name,)
        return await loop.run(
            task, user_id=request.user_id, device_id=request.device_id,
            organization_id=request.organization_id, run_id=child_run_id,
            workspace=request.metadata.get("workspace"),
            conversation_id=request.conversation_id,
            agent_role=definition.name,
            parent_run_id=request.run_id,
            delegation_chain=chain + (definition.name,),
            project_id=request.metadata.get("project_id"),
            workspace_id=request.metadata.get("workspace_id"),
            sandbox_id=request.metadata.get("sandbox_id"),
            schedule_id=request.metadata.get("schedule_id"),
            workflow_id=request.metadata.get("workflow_id"),
            workflow_step_id=request.metadata.get("workflow_step_id"),
            proactive=bool(request.metadata.get("proactive")),
        )

    async def delegate(self, params: Dict[str, Any], request: TaskRequest) -> str:
        """Run a markdown-defined specialist with a fresh, small context."""
        definition = self._delegable().get(str(params.get("agent", "")))
        task = str(params.get("task", "")).strip()
        if definition is None:
            return f"ERROR: unknown agent. Available: {', '.join(self._delegable())}"
        if not task:
            return "ERROR: 'task' is required"
        result = await self._run_definition(definition, task, request)
        return clip(result.text, 2500)

    def _framework_tools(self, request: TaskRequest):
        """Extra tools owned by the agent framework, not the domain packs."""
        extra_tools: Dict[str, Any] = {}
        extra_specs: List[Dict[str, Any]] = []

        async def delegate(params: Dict[str, Any]) -> str:
            return await self.delegate(params, request)

        if self._delegable():
            extra_tools[DELEGATE] = delegate
            extra_specs += self._delegate_spec()
        if self._subagent_spec():
            extra_tools[SUBAGENT] = self._make_subagent_tool(request)
            extra_specs += self._subagent_spec()
        if self.todos_enabled:
            extra_tools["todo"] = make_todo_tool()
            extra_specs.append(todo_spec())
        if self.skills_enabled:
            skills = discover_skills(
                self.skills_dirs, request.metadata.get("workspace"))
            if skills:
                extra_tools["skill"] = make_skill_tool(skills)
                extra_specs += skill_spec(skills)
        if self.questions_enabled:
            extra_tools["question"] = make_question_tool(self.question_timeout)
            extra_specs.append(question_spec())
        return extra_tools, extra_specs

    def _make_native_loop(self, message: str, request: TaskRequest,
                          history: List[Dict[str, Any]],
                          lessons: List[str], *, context_text: str = "") -> NativeLoop:
        selected = self._toolbox.select(message, limit=10)
        extra_tools, extra_specs = self._framework_tools(request)
        system_prompt = self.build_native_prompt(message, selected)
        if context_text:
            system_prompt += "\n\n" + context_text

        return NativeLoop(
            self.runtime, self.agent_id, system_prompt, selected,
            self.native_config,
            model=self.model, temperature=self.temperature,
            max_tokens=self.max_tokens,
            extra_tools=extra_tools or None,
            extra_specs=extra_specs,
            on_event=self._progress, resolve_specs=self._toolbox.specs,
            catalog=self._toolbox.catalog,
        )

    async def _run_engine(self, message: str, request: TaskRequest,
                          history: List[Dict[str, Any]],
                          lessons: List[str], *, context_text: str = "") -> LoopResult:
        """Run the native tool-calling engine."""
        loop = self._make_native_loop(
            message, request, history, lessons, context_text=context_text)
        return await loop.run(
            message, history, lessons, request.user_id, request.device_id,
            request.organization_id, run_id=request.run_id,
            workspace=request.metadata.get("workspace"),
            conversation_id=request.conversation_id,
            agent_role=self.role or self.profile_name or self.name,
            parent_run_id=request.metadata.get("parent_run_id"),
            delegation_chain=request.metadata.get("delegation_chain") or (),
            project_id=request.metadata.get("project_id"),
            workspace_id=request.metadata.get("workspace_id"),
            sandbox_id=request.metadata.get("sandbox_id"),
            schedule_id=request.metadata.get("schedule_id"),
            workflow_id=request.metadata.get("workflow_id"),
            workflow_step_id=request.metadata.get("workflow_step_id"),
            proactive=bool(request.metadata.get("proactive")),
        )

    @staticmethod
    def _n_calls(result: LoopResult) -> int:
        calls = getattr(result, "tool_calls", 0)
        return calls if isinstance(calls, int) else len(calls or [])

    async def execute(self, request: TaskRequest) -> TaskResult:
        message = request.message
        if not message.strip():
            raise ValueError(f"{self.name} received an empty message")
        self._refresh_capabilities()
        history = request.history or []
        lessons = await self.lessons.recall(request.user_id, message)
        context_text = await self._assemble_context(
            request, message, self.role or self.profile_name or self.name)

        result = await self._run_engine(
            message, request, history, lessons, context_text=context_text)

        text = (result.text or "").strip()
        if not text:
            text = ("I couldn't produce an answer for that. Please rephrase, "
                    "or tell me which tool/source to use.")
        logger.info("[{}] done: stopped={} tool_calls={}",
                    self.name, result.stopped, result.tool_calls)
        return TaskResult(
            text=text,
            data={"conversation_id": request.conversation_id},
            steps=result.steps,
            tool_calls=self._n_calls(result),
            stopped=result.stopped,
            verification=dict(getattr(result, "verification", {}) or {}),
            raw=result,
        )

    async def after_run(self, request: TaskRequest, result: TaskResult) -> None:
        raw = result.raw
        if isinstance(raw, LoopResult) and request.user_id is not None:
            await self.lessons.learn(
                request.user_id, request.conversation_id,
                request.message, raw)
