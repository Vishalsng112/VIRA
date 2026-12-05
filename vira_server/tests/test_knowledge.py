"""Knowledge, memory, document and API tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.knowledge.contracts import (
    DocumentCreateRequest,
    DocumentRef,
    KnowledgeCreateRequest,
    KnowledgeKind,
    KnowledgeQuery,
    KnowledgeScope,
    KnowledgeWriteRequest,
    MemoryCreateRequest,
    MemoryType,
)
from vira_server.knowledge.service import KnowledgeService
from vira_server.knowledge.store import DocumentStore, KnowledgeStore, MemoryStore
from vira_server.platform.settings import ServerSettings


class KnowledgeServiceTests(unittest.TestCase):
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

    def test_write_and_search_knowledge(self):
        item = self.service.write(
            KnowledgeCreateRequest(
                content="My favourite editor is Vim",
                kind=KnowledgeKind.PREFERENCE,
            ),
            user_id=1,
        )
        results = self.service.search(KnowledgeQuery(
            text="favourite editor",
            scopes=(KnowledgeScope.PERSONAL,),
            user_id=1,
        ))
        self.assertTrue(results)
        self.assertEqual(results[0].item.item_id, item.item_id)
        self.assertEqual(results[0].origin, "knowledge")

    def test_search_is_scoped_to_user(self):
        self.service.write(
            KnowledgeCreateRequest(content="Project deadline is December"),
            user_id=1,
        )
        results = self.service.search(KnowledgeQuery(
            text="deadline",
            scopes=(KnowledgeScope.PERSONAL,),
            user_id=2,
        ))
        self.assertEqual(results, [])

    def test_organization_knowledge_is_visible_to_peers(self):
        item = self.store.write(KnowledgeWriteRequest(
            content="Organization refund policy is thirty days",
            scope=KnowledgeScope.ORGANIZATION,
            kind=KnowledgeKind.FACT,
            user_id=1,
            organization_id="org-1",
        ))
        same_org = self.service.search(KnowledgeQuery(
            text="refund policy",
            scopes=(KnowledgeScope.ORGANIZATION,),
            user_id=2,
            organization_id="org-1",
        ))
        other_org = self.service.search(KnowledgeQuery(
            text="refund policy",
            scopes=(KnowledgeScope.ORGANIZATION,),
            user_id=2,
            organization_id="org-2",
        ))
        self.assertEqual([result.item.item_id for result in same_org], [item.item_id])
        self.assertEqual(other_org, [])

    def test_global_knowledge_is_visible_to_other_users(self):
        item = self.store.write(KnowledgeWriteRequest(
            content="Global release policy",
            scope=KnowledgeScope.GLOBAL,
            kind=KnowledgeKind.FACT,
            user_id=1,
        ))
        results = self.store.search(KnowledgeQuery(
            text="release policy",
            scopes=(KnowledgeScope.GLOBAL,),
            user_id=2,
        ))
        self.assertEqual([result.item.item_id for result in results], [item.item_id])

    def test_system_knowledge_requires_admin(self):
        self.store.write(KnowledgeWriteRequest(
            content="System deployment region is local",
            scope=KnowledgeScope.SYSTEM,
            kind=KnowledgeKind.FACT,
            user_id=1,
        ))
        user_results = self.store.search(KnowledgeQuery(
            text="deployment region",
            scopes=(KnowledgeScope.SYSTEM,),
            user_id=2,
        ))
        admin_results = self.store.search(KnowledgeQuery(
            text="deployment region",
            scopes=(KnowledgeScope.SYSTEM,),
            user_id=2,
            is_admin=True,
        ))
        self.assertEqual(user_results, [])
        self.assertEqual(len(admin_results), 1)

    def test_deprecated_and_muted_items_are_excluded(self):
        deprecated = self.store.write(KnowledgeWriteRequest(
            content="Old refund policy is thirty days",
            scope=KnowledgeScope.PERSONAL,
            kind=KnowledgeKind.FACT,
            user_id=1,
        ))
        muted = self.store.write(KnowledgeWriteRequest(
            content="Muted refund policy is fourteen days",
            scope=KnowledgeScope.PERSONAL,
            kind=KnowledgeKind.FACT,
            user_id=1,
        ))
        self.store.deprecate(deprecated.item_id, 1)
        self.store.record_feedback(muted.item_id, 1, useful=False, muted=True)
        results = self.store.search(KnowledgeQuery(
            text="refund policy",
            scopes=(KnowledgeScope.PERSONAL,),
            user_id=1,
        ))
        self.assertNotIn(deprecated.item_id, [result.item.item_id for result in results])
        self.assertNotIn(muted.item_id, [result.item.item_id for result in results])

    def test_deprecate_item(self):
        item = self.service.write(
            KnowledgeCreateRequest(content="durable fact"),
            user_id=1,
        )
        self.assertTrue(self.service.deprecate(item.item_id, 1))
        self.assertFalse(self.service.deprecate(item.item_id, 2))

    def test_memory_store_and_retrieve(self):
        self.service.store_memory(
            MemoryCreateRequest(content="I use zsh", memory_type=MemoryType.PREFERENCE),
            user_id=1,
        )
        results = self.service.retrieve_memory("terminal zsh", user_id=1)
        self.assertEqual(results[0].content, "I use zsh")

    def test_document_ingest_search_and_delete(self):
        content = "Refund policy: refunds are available within thirty days. " * 40
        document = self.service.ingest_document(
            DocumentCreateRequest(
                title="Refund policy",
                source="notes",
                content=content,
            ),
            user_id=1,
        )
        results = self.service.documents.search("refund policy", user_id=1)
        self.assertTrue(results)
        self.assertEqual(results[0].origin, "document")
        self.assertTrue(self.service.delete_document(document.document_id, 1))
        self.assertFalse(self.service.delete_document(document.document_id, 1))


class KnowledgeApiTests(unittest.TestCase):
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

    def test_knowledge_write_search_and_items(self):
        written = self.client.post("/api/v1/knowledge/write", json={
            "content": "My preferred terminal is zsh",
            "kind": "preference",
        })
        self.assertEqual(written.status_code, 200)
        created = written.json()
        self.assertTrue(created["created_at"])
        self.assertEqual(created["created_at"], created["updated_at"])
        search = self.client.post("/api/v1/knowledge/search", json={
            "text": "terminal",
            "scopes": ["personal"],
        })
        self.assertEqual(search.status_code, 200)
        self.assertEqual(search.json()[0]["origin"], "knowledge")
        items = self.client.get("/api/v1/knowledge/items")
        self.assertEqual(items.status_code, 200)
        self.assertEqual(len(items.json()), 1)
        self.assertEqual(items.json()[0]["created_at"], created["created_at"])
        self.assertEqual(items.json()[0]["updated_at"], created["updated_at"])

    def test_memory_routes(self):
        stored = self.client.post("/api/v1/memories", json={
            "content": "I use Vim",
            "memory_type": "preference",
        })
        self.assertEqual(stored.status_code, 200)
        listed = self.client.get("/api/v1/memories")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()), 1)
        searched = self.client.get("/api/v1/memories", params={"query": "Vim"})
        self.assertEqual(searched.status_code, 200)
        self.assertEqual(searched.json()[0]["content"], "I use Vim")

    def test_document_routes(self):
        uploaded = self.client.post("/api/v1/rag/documents", json={
            "title": "Policy",
            "content": "Refunds are available within thirty days.",
            "source": "manual",
        })
        self.assertEqual(uploaded.status_code, 200)
        document_id = uploaded.json()["document_id"]
        listed = self.client.get("/api/v1/rag/documents")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()[0]["document_id"], document_id)
        deleted = self.client.delete(f"/api/v1/rag/documents/{document_id}")
        self.assertEqual(deleted.status_code, 200)
        self.assertTrue(deleted.json()["deleted"])

    def test_knowledge_requires_authentication(self):
        self.client.post("/api/v1/auth/logout")
        response = self.client.get("/api/v1/knowledge/items")
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
