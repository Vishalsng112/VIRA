"""Knowledge correction, feedback, ingestion, consolidation and observability tests."""

from __future__ import annotations

import asyncio
import base64
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.core.contracts import ForbiddenError
from vira_server.knowledge.contracts import (
    DocumentCreateRequest,
    DocumentFileRequest,
    KnowledgeCorrectRequest,
    KnowledgeCreateRequest,
    KnowledgeFeedbackRequest,
    KnowledgeKind,
    KnowledgePromoteRequest,
    KnowledgeScope,
    KnowledgeWriteRequest,
    MemoryCreateRequest,
    MemoryType,
)
from vira_server.knowledge.service import KnowledgeService
from vira_server.knowledge.store import DocumentStore, KnowledgeStore, MemoryStore
from vira_server.platform.settings import ServerSettings


class KnowledgeParityServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        database = database_from_settings(self.settings)
        registry = build_ownership_registry()
        self.store = KnowledgeStore(database, registry)
        self.memory = MemoryStore(database, registry)
        self.documents = DocumentStore(database, registry)
        self.service = KnowledgeService(self.store, self.memory, self.documents)

    def tearDown(self):
        self.tmp.cleanup()

    def test_correction_revision_and_rollback(self):
        item = self.service.write(KnowledgeCreateRequest(content="original fact"), user_id=1)
        corrected = self.service.correct(
            item.item_id,
            KnowledgeCorrectRequest(content="corrected fact"),
            1,
        )
        self.assertEqual(corrected.content, "corrected fact")
        revisions = self.service.revisions(item.item_id, 1)
        self.assertEqual([revision.version for revision in revisions], [1, 2])
        rolled = self.service.rollback(item.item_id, 1, 1)
        self.assertEqual(rolled.content, "original fact")
        self.assertEqual(self.service.revisions(item.item_id, 1)[-1].content, "original fact")

    def test_feedback_promotion_and_supersede(self):
        original = self.service.write(KnowledgeCreateRequest(content="obsolete"), user_id=1)
        replacement = self.service.write(KnowledgeCreateRequest(content="current"), user_id=1)
        self.assertTrue(self.service.record_feedback(
            original.item_id,
            KnowledgeFeedbackRequest(useful=True, note="used"),
            1,
        ))
        self.assertTrue(self.service.promote(
            original.item_id,
            KnowledgePromoteRequest(target_scope=KnowledgeScope.ORGANIZATION),
            1,
            organization_id="org-1",
        ))
        self.assertEqual(
            self.store.get(original.item_id, 1).scope,
            KnowledgeScope.ORGANIZATION,
        )
        self.assertTrue(self.service.supersede(original.item_id, replacement.item_id, 1))
        superseded = self.store.get(original.item_id, 1)
        self.assertEqual(superseded.status.value, "deprecated")
        self.assertEqual(superseded.metadata["superseded_by"], replacement.item_id)
        self.assertFalse(self.service.record_feedback("missing", KnowledgeFeedbackRequest(), 1))

    def test_file_ingestion_and_org_scope(self):
        payload = base64.b64encode(b"Quarterly report: revenue grew by ten percent.").decode()
        document = self.service.ingest_document_file(
            DocumentFileRequest(
                filename="report.txt",
                content_base64=payload,
                organization_id="org-1",
            ),
            user_id=1,
        )
        self.assertEqual(document.title, "report.txt")
        scoped = self.documents.search(
            "revenue", user_id=1, organization_id="org-1"
        )
        self.assertTrue(scoped)
        self.assertEqual(scoped[0].origin, "document")

    def test_memory_compaction_summary_and_reindex(self):
        for index in range(5):
            self.service.store_memory(
                MemoryCreateRequest(content=f"memory {index}", memory_type=MemoryType.FACT),
                user_id=1,
            )
        summary = self.service.summarize_memory(1)
        self.assertIn("memory", summary)
        result = self.service.consolidate_memory(1, keep=2)
        self.assertEqual(result["compacted"], 3)
        self.assertEqual(self.memory.count(), 2)
        content = "Refund policy applies within thirty days. " * 40
        self.service.ingest_document(
            DocumentCreateRequest(title="Policy", content=content),
            user_id=1,
        )
        self.assertGreater(self.service.reindex_documents(is_admin=True)["chunks"], 0)

    def test_non_admin_cannot_write_shared_scopes(self):
        for scope in (KnowledgeScope.GLOBAL, KnowledgeScope.SYSTEM):
            with self.assertRaises(ForbiddenError):
                self.service.write(
                    KnowledgeCreateRequest(content="shared", scope=scope),
                    user_id=1,
                )

    def test_admin_can_write_global_knowledge(self):
        item = self.service.write(
            KnowledgeCreateRequest(content="global fact", scope=KnowledgeScope.GLOBAL),
            user_id=1,
            is_admin=True,
        )
        self.assertEqual(item.scope, KnowledgeScope.GLOBAL)

    def test_non_owner_cannot_mutate_knowledge(self):
        item = self.service.write(
            KnowledgeCreateRequest(content="private note"),
            user_id=1,
        )
        self.assertIsNone(self.service.correct(
            item.item_id, KnowledgeCorrectRequest(content="changed"), 2))
        self.assertFalse(self.service.deprecate(item.item_id, 2))
        self.assertFalse(self.service.record_feedback(
            item.item_id, KnowledgeFeedbackRequest(useful=True), 2))
        self.assertFalse(self.service.promote(
            item.item_id,
            KnowledgePromoteRequest(target_scope=KnowledgeScope.GLOBAL),
            2,
        ))

    def test_org_peer_cannot_mutate_but_owner_can(self):
        item = self.store.write(KnowledgeWriteRequest(
            content="shared org fact",
            scope=KnowledgeScope.ORGANIZATION,
            kind=KnowledgeKind.FACT,
            user_id=1,
            organization_id="org-1",
        ))
        self.assertIsNone(self.service.correct(
            item.item_id,
            KnowledgeCorrectRequest(content="peer edit"),
            2,
            organization_id="org-1",
        ))
        corrected = self.service.correct(
            item.item_id,
            KnowledgeCorrectRequest(content="owner edit"),
            1,
            organization_id="org-1",
        )
        self.assertEqual(corrected.content, "owner edit")

    def test_promotion_requires_scope_authority(self):
        item = self.service.write(
            KnowledgeCreateRequest(content="promote me"),
            user_id=1,
        )
        self.assertFalse(self.service.promote(
            item.item_id,
            KnowledgePromoteRequest(target_scope=KnowledgeScope.GLOBAL),
            1,
        ))
        self.assertTrue(self.service.promote(
            item.item_id,
            KnowledgePromoteRequest(target_scope=KnowledgeScope.ORGANIZATION),
            1,
            organization_id="org-1",
        ))
        self.assertEqual(self.store.get(item.item_id, 1).organization_id, "org-1")

    def test_mutations_record_audit_events(self):
        item = self.service.write(
            KnowledgeCreateRequest(content="audited"),
            user_id=1,
        )
        self.service.correct(
            item.item_id, KnowledgeCorrectRequest(content="audited again"), 1)
        self.service.record_feedback(
            item.item_id, KnowledgeFeedbackRequest(useful=True), 1)
        self.service.deprecate(item.item_id, 1)
        events = self.store.events(item.item_id)
        types = [event["event_type"] for event in events]
        self.assertIn("knowledge.written", types)
        self.assertIn("knowledge.corrected", types)
        self.assertIn("knowledge.feedback", types)
        self.assertIn("knowledge.deprecated", types)

    def test_embedding_backup_restore_and_health(self):
        item = self.service.write(KnowledgeCreateRequest(content="durable fact"), user_id=1)
        exported = self.service.export_embeddings(is_admin=True)
        self.assertTrue(exported["vectors"])
        self.service.delete_user_data(1)
        self.assertEqual(self.store.vectors.count(), 0)
        imported = self.service.import_embeddings(
            exported["vectors"], replace=True, is_admin=True)
        self.assertEqual(imported["imported"], len(exported["vectors"]))
        self.assertIsNotNone(self.store.vectors.vector(item.item_id))
        health = self.service.health()
        self.assertEqual(health["status"], "ok")
        self.assertGreater(health["embeddings"], 0)


class KnowledgeParityApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        self.client_context = TestClient(create_app(self.settings))
        self.client = self.client_context.__enter__()
        self.client.post("/api/v1/auth/setup", json={
            "username": "admin",
            "password": "password123",
        })
        self.client.post("/api/v1/auth/login", json={
            "username": "admin",
            "password": "password123",
        })

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_correction_feedback_and_revisions(self):
        written = self.client.post("/api/v1/knowledge/write", json={"content": "initial"})
        item_id = written.json()["item_id"]
        corrected = self.client.post(f"/api/v1/knowledge/items/{item_id}/correct", json={
            "content": "updated",
        })
        self.assertEqual(corrected.status_code, 200)
        self.assertEqual(corrected.json()["content"], "updated")
        revisions = self.client.get(f"/api/v1/knowledge/items/{item_id}/revisions")
        self.assertEqual(len(revisions.json()), 2)
        rolled = self.client.post(f"/api/v1/knowledge/items/{item_id}/rollback/1")
        self.assertEqual(rolled.json()["content"], "initial")
        feedback = self.client.post(f"/api/v1/knowledge/items/{item_id}/feedback", json={
            "useful": True,
        })
        self.assertTrue(feedback.json()["recorded"])
        promoted = self.client.post(f"/api/v1/knowledge/items/{item_id}/promote", json={
            "target_scope": "org",
        })
        self.assertTrue(promoted.json()["promoted"])

    def test_file_upload_health_and_embeddings(self):
        payload = base64.b64encode(b"Refunds are available within thirty days.").decode()
        uploaded = self.client.post("/api/v1/rag/documents/file", json={
            "filename": "policy.txt",
            "content_base64": payload,
        })
        self.assertEqual(uploaded.status_code, 200)
        jobs = self.client.app.state.host.module("operations").jobs
        asyncio.run(jobs.run_once("test-worker"))
        health = self.client.get("/api/v1/knowledge/health")
        self.assertEqual(health.json()["status"], "ok")
        exported = self.client.get("/api/v1/knowledge/embeddings/export")
        self.assertTrue(exported.json()["vectors"])
        imported = self.client.post("/api/v1/knowledge/embeddings/import", json={
            "vectors": exported.json()["vectors"],
            "replace": True,
        })
        self.assertEqual(imported.status_code, 200)
        self.assertEqual(self.client.post("/api/v1/rag/reindex").status_code, 200)

    def test_streaming_upload_endpoint(self):
        uploaded = self.client.post(
            "/api/v1/rag/documents/upload",
            files={"file": ("policy.txt", b"Refunds within thirty days.", "text/plain")},
            params={"title": "Streamed policy"},
        )
        self.assertEqual(uploaded.status_code, 200)
        jobs = self.client.app.state.host.module("operations").jobs
        asyncio.run(jobs.run_once("test-worker"))
        results = self.client.get(
            "/api/v1/rag/documents", params={"limit": 10})
        self.assertEqual(results.status_code, 200)
        self.assertTrue(any(
            item["title"] == "Streamed policy" for item in results.json()
        ))

    def create_member(self):
        created = self.client.post("/api/v1/admin/users", json={
            "username": "member",
            "password": "password123",
            "role": "user",
        })
        self.assertEqual(created.status_code, 200)
        return created.json()["user_id"]

    def login(self, username, password):
        self.client.post("/api/v1/auth/logout")
        response = self.client.post("/api/v1/auth/login", json={
            "username": username,
            "password": password,
        })
        self.assertEqual(response.status_code, 200)

    def test_non_admin_cannot_write_shared_scopes(self):
        self.create_member()
        self.login("member", "password123")
        for scope in ("global", "system"):
            response = self.client.post("/api/v1/knowledge/write", json={
                "content": "shared",
                "scope": scope,
            })
            self.assertEqual(response.status_code, 403)

    def test_evaluation_and_inventory_routes(self):
        item = self.client.post("/api/v1/knowledge/write", json={
            "content": "Refunds are available within thirty days",
        }).json()
        evaluated = self.client.post("/api/v1/knowledge/admin/evaluate", json={
            "k": 5,
            "cases": [{
                "query_id": "refund",
                "text": "refund policy",
                "expected_item_ids": [item["item_id"]],
            }],
        })
        self.assertEqual(evaluated.status_code, 200)
        self.assertEqual(evaluated.json()["recall_at_k"], 1.0)
        self.assertEqual(
            self.client.get("/api/v1/knowledge/admin/embedding-inventory").status_code,
            200,
        )
        self.assertEqual(
            self.client.get("/api/v1/knowledge/admin/evaluations").status_code,
            200,
        )
        self.create_member()
        self.login("member", "password123")
        self.assertEqual(
            self.client.post("/api/v1/knowledge/admin/evaluate", json={
                "cases": [],
            }).status_code,
            403,
        )
        self.assertEqual(
            self.client.get("/api/v1/knowledge/admin/embedding-inventory").status_code,
            403,
        )

    def test_vector_export_import_and_reindex_require_admin(self):
        self.assertEqual(
            self.client.get("/api/v1/knowledge/embeddings/export").status_code, 200)
        self.assertEqual(
            self.client.post("/api/v1/rag/reindex").status_code, 200)
        self.create_member()
        self.login("member", "password123")
        self.assertEqual(
            self.client.get("/api/v1/knowledge/embeddings/export").status_code, 403)
        self.assertEqual(
            self.client.post("/api/v1/knowledge/embeddings/import", json={
                "vectors": [], "replace": False,
            }).status_code, 403)
        self.assertEqual(
            self.client.post("/api/v1/rag/reindex").status_code, 403)
        self.assertEqual(
            self.client.post("/api/v1/knowledge/admin/reindex-embeddings").status_code, 403)

    def test_org_write_requires_membership(self):
        member_id = self.create_member()
        organization = self.client.post("/api/v1/organizations", json={
            "name": "Knowledge Org",
            "slug": "knowledge-org",
        })
        self.assertEqual(organization.status_code, 200)
        organization_id = organization.json()["organization_id"]
        self.login("member", "password123")
        denied = self.client.post("/api/v1/knowledge/write", json={
            "content": "org note",
            "scope": "org",
            "organization_id": organization_id,
        })
        self.assertEqual(denied.status_code, 403)
        self.login("admin", "password123")
        added = self.client.post(
            f"/api/v1/organizations/{organization_id}/members",
            json={"user_id": member_id, "role": "member"},
        )
        self.assertEqual(added.status_code, 200)
        self.login("member", "password123")
        allowed = self.client.post("/api/v1/knowledge/write", json={
            "content": "org note",
            "scope": "org",
            "organization_id": organization_id,
        })
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.json()["organization_id"], organization_id)

    def test_org_search_and_promote_require_membership(self):
        member_id = self.create_member()
        organization = self.client.post("/api/v1/organizations", json={
            "name": "Private Knowledge Org",
            "slug": "private-knowledge-org",
        })
        self.assertEqual(organization.status_code, 200)
        organization_id = organization.json()["organization_id"]
        written = self.client.post("/api/v1/knowledge/write", json={
            "content": "ORG-PRIVATE-MARKER",
            "scope": "org",
            "organization_id": organization_id,
        })
        self.assertEqual(written.status_code, 200)

        self.login("member", "password123")
        self.assertEqual(self.client.post("/api/v1/knowledge/search", json={
            "text": "ORG-PRIVATE-MARKER",
            "scopes": ["org"],
            "organization_id": organization_id,
        }).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/knowledge/search", params={
            "q": "ORG-PRIVATE-MARKER",
            "organization_id": organization_id,
        }).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/search", params={
            "q": "ORG-PRIVATE-MARKER",
            "organization_id": organization_id,
        }).status_code, 403)
        self.assertEqual(self.client.post("/app/v1/knowledge/items", json={
            "content": "BYPASS",
            "scope": "org",
            "organization_id": organization_id,
        }).status_code, 403)
        self.assertEqual(self.client.post(
            "/api/v1/tools/knowledge.search/invoke",
            json={
                "arguments": {"text": "ORG-PRIVATE-MARKER"},
                "organization_id": organization_id,
            },
        ).status_code, 403)
        personal = self.client.post("/api/v1/knowledge/write", json={
            "content": "PROMOTION-MARKER",
        }).json()
        self.assertEqual(self.client.post(
            f"/app/v1/knowledge/items/{personal['item_id']}/promote",
            json={"target_scope": "org", "organization_id": organization_id},
        ).status_code, 403)

        self.login("admin", "password123")
        self.assertEqual(self.client.post(
            f"/api/v1/organizations/{organization_id}/members",
            json={"user_id": member_id, "role": "member"},
        ).status_code, 200)
        self.login("member", "password123")
        allowed = self.client.post("/api/v1/knowledge/search", json={
            "text": "ORG-PRIVATE-MARKER",
            "scopes": ["org"],
            "organization_id": organization_id,
        })
        self.assertEqual(allowed.status_code, 200)
        self.assertTrue(allowed.json())

    def test_memory_consolidation_routes(self):
        for index in range(3):
            self.client.post("/api/v1/memories", json={"content": f"item {index}"})
        compacted = self.client.post("/api/v1/memories/compact", params={"keep": 1})
        self.assertEqual(compacted.json()["compacted"], 2)
        summary = self.client.get("/api/v1/memories/summary")
        self.assertEqual(summary.status_code, 200)


if __name__ == "__main__":
    unittest.main()
