"""Evaluation case, suite and report contracts."""

from __future__ import annotations

from enum import Enum
from typing import Any

from vira_server.core.contracts import StrictModel


class CaseStatus(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    SKIP = "skip"


class CaseResult(StrictModel):
    name: str
    suite: str
    status: CaseStatus
    detail: str = ""
    metrics: dict[str, Any] = {}


class SuiteResult(StrictModel):
    name: str
    cases: list[CaseResult] = []

    @property
    def passed(self) -> bool:
        return all(case.status is not CaseStatus.FAIL for case in self.cases)


class EvaluationReport(StrictModel):
    suites: list[SuiteResult] = []
    generated_at: str = ""

    @property
    def ok(self) -> bool:
        return all(suite.passed for suite in self.suites)
