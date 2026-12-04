"""Paper-aligned multi-agent execution topologies."""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from typing import Any, Dict, List, Optional, Sequence

from loguru import logger

from vira.agent.architecture_models import (
    ARCHITECTURE_PROFILES,
    DEBATE_PROMPT,
    ORCHESTRATOR_PROMPT,
    PLAN_TOOL,
    REVIEW_TOOL,
    SYNTHESIS_PROMPT,
    VALIDATION_PROMPT,
    WORKER_PROMPT,
    Architecture,
    ArchitectureRecommendation,
    TaskProfile,
    _clamp_int,
    _format_results,
    recommend_architecture,
)
from vira.agent.base_agent import TaskRequest, TaskResult
from vira.agent.llm_agent import LLMAgent


class ArchitectureAgent(LLMAgent):
    """Common base for the paper's coordination topologies."""

    architecture = Architecture.SINGLE.value

    def __init__(self, runtime, **config: Any):
        super().__init__(runtime, **config)
        merged = dict(config or {})
        self.worker_count = _clamp_int(
            merged.get("worker_count", 3), 1, 8, 3)
        self.max_subtasks = _clamp_int(
            merged.get("max_subtasks", self.worker_count), 1, 8, self.worker_count)
        self.debate_rounds = _clamp_int(
            merged.get("debate_rounds", 1), 0, 3, 1)
        self.validate_outputs = bool(merged.get("validate_outputs", True))
        self.architecture_timeout = float(
            merged.get("architecture_timeout", self.native_config.max_seconds))
        self.worker_prompt = str(merged.get("worker_prompt") or WORKER_PROMPT)
        self.worker_max_tokens = _clamp_int(
            merged.get("worker_max_tokens", 0), 0, 100000, 0)
        self.orchestrator_prompt = str(
            merged.get("orchestrator_prompt") or ORCHESTRATOR_PROMPT)
        self.validation_prompt = str(
            merged.get("validation_prompt") or VALIDATION_PROMPT)
        self.debate_prompt = str(merged.get("debate_prompt") or DEBATE_PROMPT)
        self.synthesis_prompt = str(
            merged.get("synthesis_prompt") or SYNTHESIS_PROMPT)
        # A mutable list is shared by the child tasks created with gather(),
        # unlike an int stored directly in a ContextVar (which is copied).
        self._calls: ContextVar[Optional[List[int]]] = ContextVar(
            f"architecture_calls_{id(self)}", default=None)

    # --------------------------------------------------------------- selection
    @property
    def architecture_kind(self) -> Architecture:
        try:
            return Architecture(self.architecture)
        except ValueError:
            return Architecture.SINGLE

    def recommend(self, request: TaskRequest) -> Optional[ArchitectureRecommendation]:
        """Override to select an architecture dynamically."""
        return None

    def architecture_for(self, request: TaskRequest) -> Architecture:
        recommendation = self.recommend(request)
        return recommendation.architecture if recommendation else self.architecture_kind

    # ------------------------------------------------------------------ prompts
    def _worker_brief(self, task: str, index: int, total: int) -> str:
        return (
            self.worker_prompt.format(
                architecture=self.architecture,
                task=task,
            )
            + f"\n\nYou are worker {index + 1} of {total}."
        )

    def _synthesis_brief(self, task: str,
                         results: Sequence[Dict[str, Any]]) -> str:
        return self.synthesis_prompt.format(
            architecture=self.architecture,
            task=task,
            results=_format_results(results),
        )

    def _debate_brief(self, task: str, results: Sequence[Dict[str, Any]],
                      index: int, total: int, round_no: int) -> str:
        return self.debate_prompt.format(
            peer=index + 1,
            total=total,
            round=round_no,
            task=task,
            answers=_format_results(results),
        )

    # --------------------------------------------------------------------- LLM
    def _worker_tokens(self) -> int:
        if self.worker_max_tokens:
            return self.worker_max_tokens
        # Keep the total multi-agent budget close to a single-agent budget.
        per_worker = max(192, self.max_tokens // max(1, self.worker_count))
        return per_worker

    def _reset_calls(self) -> None:
        self._calls.set([0])

    def _call_total(self) -> int:
        counter = self._calls.get()
        return counter[0] if counter else 0

    async def _llm(self, prompt: str, *, role: str = "worker",
                   max_tokens: Optional[int] = None) -> str:
        counter = self._calls.get()
        if counter is not None:
            counter[0] += 1
        if self.system_prompt:
            prompt = f"System: {self.system_prompt}\n\n{prompt}"
        self.emit_progress("architecture.llm", architecture=self.architecture,
                           role=role)
        try:
            response = await asyncio.wait_for(
                self.ask_llm(
                    prompt,
                    model=self.model,
                    temperature=self.temperature,
                    max_tokens=max_tokens or self._worker_tokens(),
                ),
                timeout=self.architecture_timeout,
            )
        except asyncio.TimeoutError as exc:
            raise TimeoutError(
                f"{self.name}: {role} timed out after "
                f"{self.architecture_timeout:.0f}s") from exc
        return str(response or "").strip()

    async def _structured_llm(self, prompt: str, *, role: str, tool: Dict[str, Any],
                              max_tokens: Optional[int] = None):
        """One native tool-calling turn that must return structured arguments."""
        counter = self._calls.get()
        if counter is not None:
            counter[0] += 1
        messages = []
        if self.system_prompt:
            messages.append({"role": "system", "content": self.system_prompt})
        messages.append({"role": "user", "content": prompt})
        self.emit_progress("architecture.llm", architecture=self.architecture,
                           role=role)
        try:
            return await asyncio.wait_for(
                self.runtime.chat_llm(
                    agent_id=self.agent_id,
                    messages=messages,
                    tools=[tool],
                    model=self.model,
                    temperature=self.temperature,
                    max_tokens=max_tokens or self._worker_tokens(),
                ),
                timeout=self.architecture_timeout,
            )
        except asyncio.TimeoutError as exc:
            raise TimeoutError(
                f"{self.name}: {role} timed out after "
                f"{self.architecture_timeout:.0f}s") from exc

    # ------------------------------------------------------------- worker pools
    async def _run_workers(self, tasks: Sequence[str],
                           request: TaskRequest) -> List[Dict[str, Any]]:
        total = len(tasks)
        prompts = [self._worker_brief(task, index, total)
                   for index, task in enumerate(tasks)]
        results = await asyncio.gather(
            *(self._llm(prompt, role=f"worker-{index + 1}")
              for index, prompt in enumerate(prompts)),
            return_exceptions=True,
        )
        output = []
        for index, value in enumerate(results):
            if isinstance(value, BaseException):
                output.append({
                    "index": index,
                    "role": f"worker-{index + 1}",
                    "task": tasks[index],
                    "output": "",
                    "error": f"{type(value).__name__}: {value}",
                })
            else:
                output.append({
                    "index": index,
                    "role": f"worker-{index + 1}",
                    "task": tasks[index],
                    "output": value,
                    "error": None,
                })
        return output

    async def _synthesize(self, task: str,
                          results: Sequence[Dict[str, Any]],
                          request: TaskRequest) -> str:
        if not any(item.get("output") for item in results):
            details = "; ".join(
                item.get("error", "empty") for item in results) or "no workers"
            raise RuntimeError(f"{self.name}: all workers failed ({details})")
        return await self._llm(
            self._synthesis_brief(task, results),
            role="synthesizer", max_tokens=self.max_tokens)

    # -------------------------------------------------------------- execution
    async def execute(self, request: TaskRequest) -> TaskResult:
        message = request.message
        if not message.strip():
            raise ValueError(f"{self.name} received an empty message")

        recommendation = self.recommend(request)
        kind = (recommendation.architecture if recommendation
                else self.architecture_kind)
        self._reset_calls()
        self.emit_progress("architecture.start", architecture=kind.value,
                           workers=self.worker_count)

        if kind is Architecture.SINGLE:
            result = await super().execute(request)
            result.data["architecture"] = kind.value
            result.data["coordination"] = {
                "architecture": kind.value,
                "workers": 1,
                "rounds": 0,
                "profile": ARCHITECTURE_PROFILES[kind],
                "recommendation": recommendation.as_dict() if recommendation else None,
            }
            return result

        if kind is Architecture.INDEPENDENT:
            data = await self._execute_independent(message, request)
        elif kind is Architecture.CENTRALIZED:
            data = await self._execute_centralized(message, request)
        elif kind is Architecture.DECENTRALIZED:
            data = await self._execute_decentralized(message, request)
        else:
            data = await self._execute_hybrid(message, request)

        data["coordination"]["recommendation"] = (
            recommendation.as_dict() if recommendation else None)
        return TaskResult(
            text=data.pop("text"),
            data={"architecture": kind.value,
                  "coordination": data["coordination"],
                  "workers": data.get("workers", [])},
            steps=data.get("workers", []),
            stopped="final",
        )

    async def _execute_independent(self, message: str,
                                   request: TaskRequest) -> Dict[str, Any]:
        tasks = [message] * self.worker_count
        workers = await self._run_workers(tasks, request)
        final = await self._synthesize(message, workers, request)
        return {
            "text": final,
            "workers": workers,
            "coordination": {
                "architecture": Architecture.INDEPENDENT.value,
                "workers": self.worker_count,
                "rounds": 0,
                "llm_calls": self._call_total(),
                "profile": ARCHITECTURE_PROFILES[Architecture.INDEPENDENT],
            },
        }

    async def _plan(self, message: str, request: TaskRequest) -> List[str]:
        response = await self._structured_llm(
            self.orchestrator_prompt.format(
                max_subtasks=self.max_subtasks, task=message),
            role="orchestrator", tool=PLAN_TOOL,
            max_tokens=min(512, self.max_tokens))
        call = next((call for call in (response.tool_calls or [])
                     if call.name == "submit_plan"), None)
        values = (call.arguments if call else {}).get("subtasks") or []
        subtasks = []
        for value in values if isinstance(values, list) else []:
            text = str(value).strip()
            if text and text not in subtasks:
                subtasks.append(text)
        if not subtasks:
            logger.info("[{}] planner did not submit a plan; using one subtask",
                        self.name)
            subtasks = [message]
        return subtasks[:self.max_subtasks]

    async def _validate(self, task: str, item: Dict[str, Any],
                        request: TaskRequest) -> Dict[str, Any]:
        if not self.validate_outputs:
            return item
        if item.get("error") or not item.get("output"):
            return item
        response = await self._structured_llm(
            self.validation_prompt.format(task=task, output=item["output"]),
            role="validator", tool=REVIEW_TOOL,
            max_tokens=min(512, self.max_tokens))
        call = next((call for call in (response.tool_calls or [])
                     if call.name == "submit_review"), None)
        review = call.arguments if call else {}
        revised = str(review.get("revised") or "").strip()
        ok = review.get("ok")
        failed = ok is False or str(ok).strip().lower() in {"false", "no", "0"}
        if failed and revised:
            updated = dict(item)
            updated["original_output"] = item["output"]
            updated["output"] = revised
            updated["validation_issue"] = str(review.get("issue") or "")
            return updated
        return item

    async def _validate_all(self, tasks: Sequence[str],
                            workers: Sequence[Dict[str, Any]],
                            request: TaskRequest) -> List[Dict[str, Any]]:
        if not self.validate_outputs:
            return list(workers)
        reviewed = await asyncio.gather(
            *(self._validate(tasks[index], item, request)
              for index, item in enumerate(workers)),
            return_exceptions=True,
        )
        output = []
        for index, value in enumerate(reviewed):
            if isinstance(value, BaseException):
                output.append(workers[index])
            else:
                output.append(value)
        return output

    async def _execute_centralized(self, message: str,
                                   request: TaskRequest) -> Dict[str, Any]:
        tasks = await self._plan(message, request)
        self.emit_progress("architecture.plan", architecture=self.architecture,
                           subtasks=len(tasks))
        workers = await self._run_workers(tasks, request)
        workers = await self._validate_all(tasks, workers, request)
        final = await self._synthesize(message, workers, request)
        corrections = sum(1 for item in workers if item.get("validation_issue"))
        return {
            "text": final,
            "workers": workers,
            "coordination": {
                "architecture": Architecture.CENTRALIZED.value,
                "workers": len(tasks),
                "rounds": 1,
                "subtasks": tasks,
                "validated": self.validate_outputs,
                "corrections": corrections,
                "llm_calls": self._call_total(),
                "profile": ARCHITECTURE_PROFILES[Architecture.CENTRALIZED],
            },
        }

    async def _debate(self, message: str, workers: Sequence[Dict[str, Any]],
                      request: TaskRequest, peer_count: int) -> List[Dict[str, Any]]:
        current = [dict(item) for item in workers]
        for round_no in range(1, self.debate_rounds + 1):
            prompts = [
                self._debate_brief(message, current, index, peer_count, round_no)
                for index in range(peer_count)
            ]
            revised = await asyncio.gather(
                *(self._llm(prompt, role=f"peer-{index + 1}")
                  for index, prompt in enumerate(prompts)),
                return_exceptions=True,
            )
            next_round = []
            for index, value in enumerate(revised):
                if isinstance(value, BaseException):
                    next_round.append(current[index])
                else:
                    next_round.append({
                        "index": index,
                        "role": f"peer-{index + 1}",
                        "task": current[index].get("task", message),
                        "output": value,
                        "error": None,
                        "round": round_no,
                    })
            current = next_round
            self.emit_progress("architecture.debate",
                               architecture=self.architecture, round=round_no)
        return current

    async def _execute_decentralized(self, message: str,
                                     request: TaskRequest) -> Dict[str, Any]:
        tasks = [message] * self.worker_count
        workers = await self._run_workers(tasks, request)
        workers = await self._debate(message, workers, request, self.worker_count)
        final = await self._synthesize(message, workers, request)
        return {
            "text": final,
            "workers": workers,
            "coordination": {
                "architecture": Architecture.DECENTRALIZED.value,
                "workers": self.worker_count,
                "rounds": self.debate_rounds,
                "llm_calls": self._call_total(),
                "profile": ARCHITECTURE_PROFILES[Architecture.DECENTRALIZED],
            },
        }

    async def _execute_hybrid(self, message: str,
                              request: TaskRequest) -> Dict[str, Any]:
        tasks = await self._plan(message, request)
        workers = await self._run_workers(tasks, request)
        workers = await self._validate_all(tasks, workers, request)
        corrections = sum(1 for item in workers if item.get("validation_issue"))
        workers = await self._debate(message, workers, request, len(tasks))
        final = await self._synthesize(message, workers, request)
        return {
            "text": final,
            "workers": workers,
            "coordination": {
                "architecture": Architecture.HYBRID.value,
                "workers": len(tasks),
                "rounds": self.debate_rounds,
                "subtasks": tasks,
                "validated": self.validate_outputs,
                "corrections": corrections,
                "llm_calls": self._call_total(),
                "profile": ARCHITECTURE_PROFILES[Architecture.HYBRID],
            },
        }


class SingleAgent(ArchitectureAgent):
    """One reasoning locus; the recommended default."""

    architecture = Architecture.SINGLE.value


class IndependentAgentSystem(ArchitectureAgent):
    """Parallel workers with no inter-agent communication (synthesis only)."""

    architecture = Architecture.INDEPENDENT.value


class CentralizedAgentSystem(ArchitectureAgent):
    """Orchestrator decomposes, validates and synthesizes isolated workers."""

    architecture = Architecture.CENTRALIZED.value


class DecentralizedAgentSystem(ArchitectureAgent):
    """Peer-to-peer debate with a bounded number of rounds."""

    architecture = Architecture.DECENTRALIZED.value


class HybridAgentSystem(ArchitectureAgent):
    """Hierarchical decomposition plus bounded peer review."""

    architecture = Architecture.HYBRID.value


class AdaptiveAgentSystem(ArchitectureAgent):
    """Select an architecture from a task profile at run time.

    Supply the profile in ``request.metadata["task_profile"]`` or in the agent
    config. Without a profile the selector stays on the single-agent default.
    """

    architecture = Architecture.SINGLE.value

    def _profile(self, request: TaskRequest) -> TaskProfile:
        raw = request.metadata.get("task_profile") if request.metadata else None
        if not isinstance(raw, dict):
            raw = self.config.get("task_profile")
        return TaskProfile.from_mapping(raw if isinstance(raw, dict) else None)

    def recommend(self, request: TaskRequest) -> ArchitectureRecommendation:
        return recommend_architecture(self._profile(request))
