"""Run-scoped interactive questions."""
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from vira.identity.auth import database


class QuestionAnswer(BaseModel):
    answer: Any
    note: Optional[str] = None


def build_question_router(user_dep) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    def _owned(run_id: str, user) -> dict:
        run = database.get_run(run_id, user.user_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        return run

    @router.get("/runs/{run_id}/questions")
    async def list_run_questions(run_id: str, status: Optional[str] = None,
                                 user=Depends(user_dep)):
        _owned(run_id, user)
        database.expire_questions()
        return {"questions": database.list_questions(
            run_id, user.user_id, status=status or None)}

    @router.post("/runs/{run_id}/questions/{question_id}")
    async def answer_run_question(run_id: str, question_id: str,
                                  body: QuestionAnswer, user=Depends(user_dep)):
        _owned(run_id, user)
        database.expire_questions()
        question = database.get_question(question_id)
        if (question is None or question.get("run_id") != run_id
                or question.get("user_id") != user.user_id):
            raise HTTPException(status_code=404, detail="Question not found")
        if question.get("status") != "pending":
            raise HTTPException(
                status_code=409,
                detail=f"Question is already {question.get('status')}",
            )
        updated = database.answer_question(
            question_id, user.user_id, body.answer)
        if updated is None:
            raise HTTPException(
                status_code=409, detail="Question expired or was answered elsewhere")
        return {"question": updated}

    return router
