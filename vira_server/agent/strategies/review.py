"""Answer, review and bounded repair strategy."""

from __future__ import annotations

from vira_server.agent.contracts import TaskResult
from vira_server.agent.reviewer import Reviewer
from vira_server.agent.run_context import RunContext
from vira_server.agent.strategies.strategy import ToolLoopStrategy
from vira_server.integrations.contracts import LLMMessage, LLMRole


class ReviewStrategy(ToolLoopStrategy):
    name = "review"
    max_repairs = 1

    async def run(self, context: RunContext) -> TaskResult:
        response = await self.answer(context)
        if isinstance(response, TaskResult):
            return response
        reviewer = Reviewer(context.runtime.provider)
        attempt = 1
        review = await self._review(context, reviewer, response.text, attempt)
        context.record_review(review)
        if review.passed:
            return context.finish(response)
        if attempt > self.max_repairs:
            return context.fail(self._failure(review))
        context.messages.append(LLMMessage(
            role=LLMRole.SYSTEM,
            content=(
                "The previous answer failed review. Fix only these issues:\n"
                + "\n".join(f"- {item}" for item in review.required_fixes)
            ),
        ))
        repaired = await self.answer(context)
        if isinstance(repaired, TaskResult):
            return repaired
        attempt += 1
        review = await self._review(
            context, reviewer, repaired.text, attempt)
        context.record_review(review)
        if review.passed:
            return context.finish(repaired)
        return context.fail(self._failure(review))

    async def _review(self, context, reviewer, answer, attempt):
        return await reviewer.review(
            context.definition,
            context.request,
            answer,
            steps=context.steps,
            plan=context.runtime.store.latest_plan(context.run_id),
            attempt=attempt,
        )

    @staticmethod
    def _failure(review) -> str:
        detail = "; ".join(review.issues or review.required_fixes)
        return f"review failed: {detail}" if detail else "review failed"
