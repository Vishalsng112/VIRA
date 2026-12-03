"""Self-improvement: turn mistakes the loop made into reusable procedures.

No extra LLM call is needed (cheap for local models): lessons are derived from
the run trace. Most valuable is the "recovery" lesson - a tool call that failed
and was later fixed - because it records exactly which params work.

Lessons are stored as ``procedure`` knowledge in the stable agent-role scope,
so they survive runtime agent-id changes and remain isolated per user and role.
"""
from typing import Any, Dict, List, Optional

from vira.agent.loop_result import LoopResult
from vira.agent.tooling.toolcalls import clip

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger(__name__)

LESSON_KIND = "procedure"
LESSON_SCOPE = "agent"


def _brief(params: Dict[str, Any]) -> str:
    return "{" + ", ".join(f"{k}={clip(str(v), 80)!r}" for k, v in list(params.items())[:4]) + "}"


def derive_lessons(user_message: str, result: LoopResult, max_lessons: int = 3) -> List[str]:
    lessons: List[str] = []
    steps = result.steps
    for i, s in enumerate(steps):
        if s.kind == "tool" and not s.ok:
            err = clip(s.observation.removeprefix("ERROR: "), 140)
            fix = next((t for t in steps[i + 1:] if t.kind == "tool" and t.ok and t.tool == s.tool), None)
            if fix:
                lessons.append(f"Tool '{s.tool}' failed with \"{err}\" for {_brief(s.params)}; "
                               f"it worked with {_brief(fix.params)}.")
            else:
                lessons.append(f"Tool '{s.tool}' failed with \"{err}\" for {_brief(s.params)}; "
                               "adjust the params or use another approach.")
    if result.stopped == "max_steps":
        lessons.append(f"Ran out of steps on a task like \"{clip(user_message, 80)}\"; "
                       "use fewer, more targeted tool calls and answer sooner.")
    unique = list(dict.fromkeys(lessons))
    return unique[:max_lessons]


class LessonStore:
    def __init__(self, agent, enabled: bool = True, recall_limit: int = 3):
        self._agent = agent
        self.runtime = agent.runtime
        self.enabled, self.recall_limit = enabled, recall_limit

    @property
    def agent_id(self) -> str:
        return self._agent.agent_id

    @property
    def agent_role(self) -> str:
        return str(getattr(self._agent, "role", None)
                   or getattr(self._agent, "profile_name", None)
                   or getattr(self._agent, "name", "agent"))

    async def recall(self, user_id: Optional[int], query: str) -> List[str]:
        if not self.enabled or user_id is None:
            return []
        try:
            items = await self.runtime.knowledge_search(
                self.agent_id,
                query,
                user_id=user_id,
                agent_role=self.agent_role,
                scopes=[LESSON_SCOPE],
                kinds=[LESSON_KIND],
                limit=self.recall_limit,
            )
            return [str(item.get("content") or "") for item in (items or [])
                    if item.get("content")][: self.recall_limit]
        except Exception as exc:  # knowledge must never break a chat turn
            logger.debug(f"lesson recall skipped: {exc}")
            return []

    async def learn(self, user_id: Optional[int], conversation_id: Optional[str],
                    user_message: str, result: LoopResult, known: Optional[List[str]] = None) -> int:
        if not self.enabled or user_id is None:
            return 0
        known = known or []
        stored = 0
        for lesson in derive_lessons(user_message, result):
            if any(lesson[:60] == k[:60] for k in known):
                continue  # already learned
            try:
                await self.runtime.knowledge_write(
                    self.agent_id, lesson,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    agent_role=self.agent_role,
                    scope=LESSON_SCOPE,
                    kind=LESSON_KIND,
                    metadata={"type": "agent_lesson", "stopped": result.stopped},
                    confidence=0.6,
                    importance=0.6,
                )
                stored += 1
            except Exception as exc:
                logger.debug(f"lesson store skipped: {exc}")
        return stored
