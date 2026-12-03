"""Workflow definitions are validated before persistence or execution."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from vira.agent.orchestration.workflow import Workflow, WorkflowEngine, WorkflowStep
from vira.api.routes.workflows import build_workflow_router
from vira.core import errors
from vira.identity.auth import database


def _client(app, user):
    @app.exception_handler(errors.ViraError)
    async def _handle(request: Request, exc: errors.ViraError):
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message,
                     "error": {"code": exc.code, "message": exc.message}},
        )
    return TestClient(app)


def _step(step_id: str, *, depends_on=None, agent_id="chatbot", **extra):
    return WorkflowStep(
        id=step_id, name=step_id, agent_id=agent_id,
        depends_on=list(depends_on or []), **extra)


def _workflow(*steps):
    return Workflow(id="wf-1", name="Test", steps=list(steps))


class WorkflowValidationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db_path = database.DB_PATH
        database.DB_PATH = Path(self.tmp.name) / "workflows.sqlite3"
        database.init_db()
        self.engine = WorkflowEngine(None, None)

    async def asyncTearDown(self):
        database.DB_PATH = self.old_db_path
        self.tmp.cleanup()

    def test_valid_definition_is_persisted(self):
        workflow = _workflow(
            _step("one"),
            _step("two", depends_on=["one"]),
        )
        workflow.validate_definition()
        self.assertEqual([step.id for step in workflow.steps], ["one", "two"])

    async def test_duplicate_and_unknown_dependency_are_rejected(self):
        with self.assertRaises(ValueError):
            _workflow(_step("one"), _step("one")).validate_definition()
        with self.assertRaises(ValueError):
            _workflow(_step("one", depends_on=["missing"])).validate_definition()

    async def test_cycle_and_self_dependency_are_rejected(self):
        with self.assertRaises(ValueError):
            _workflow(_step("one", depends_on=["one"])).validate_definition()
        with self.assertRaises(ValueError):
            _workflow(
                _step("one", depends_on=["two"]),
                _step("two", depends_on=["one"]),
            ).validate_definition()

    async def test_empty_or_invalid_steps_are_rejected(self):
        with self.assertRaises(ValueError):
            Workflow(id="wf", name="Empty", steps=[]).validate_definition()
        with self.assertRaises(ValueError):
            _workflow(_step("one", agent_id="")).validate_definition()
        with self.assertRaises(ValueError):
            _workflow(_step("one", retry_policy={"max_retries": -1})).validate_definition()

    async def test_engine_create_rejects_invalid_definition(self):
        with self.assertRaises(ValueError):
            await self.engine.create(_workflow(_step("one", depends_on=["missing"])))


class WorkflowApiValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db_path = database.DB_PATH
        database.DB_PATH = Path(self.tmp.name) / "workflow-api.sqlite3"
        database.init_db()
        user = SimpleNamespace(user_id=1, username="root", is_admin=True,
                               roles=("admin",))
        kernel = SimpleNamespace(
            workflow_service=SimpleNamespace(engine=WorkflowEngine(None, None)))
        app = FastAPI()
        app.include_router(build_workflow_router(kernel, lambda: user))
        self.client = _client(app, user)

    def tearDown(self):
        database.DB_PATH = self.old_db_path
        self.tmp.cleanup()

    def test_invalid_workflow_returns_422(self):
        response = self.client.post("/api/v1/workflows", json={
            "name": "Broken",
            "steps": [{
                "id": "one", "name": "One", "agent_id": "chatbot",
                "depends_on": ["missing"],
            }],
        })
        self.assertEqual(response.status_code, 422)

    def test_missing_workflow_service_returns_503(self):
        app = FastAPI()
        user = SimpleNamespace(user_id=1, username="root", is_admin=True,
                               roles=("admin",))
        app.include_router(build_workflow_router(
            SimpleNamespace(workflow_service=None), lambda: user))
        client = _client(app, user)
        response = client.post("/api/v1/workflows", json={
            "name": "No engine", "steps": [],
        })
        self.assertEqual(response.status_code, 503)


if __name__ == "__main__":
    unittest.main()
