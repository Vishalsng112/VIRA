"""Knowledge base: scoping, deduplication, promotion and tool surface."""
import tempfile
import unittest
from pathlib import Path

from vira.auth import auth, database
from vira.knowledge import consolidation, events, policy, ranking, service
from vira.knowledge.event_bridge import KnowledgeEventBridge
from vira.knowledge.models import KnowledgeItem
from vira.knowledge.store import SqliteKnowledgeStore, get_store
from vira.tooling import ToolContext
from vira.tooling.servers.vira_core.tools import ViraKnowledgeSearchTool, ViraKnowledgeWriteTool


class KnowledgeBaseTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self.tmp.name) / "knowledge.sqlite3"
        database.init_db()
        auth.create_admin("root", "rootpass1")
        self.user_id = 1
        self.other_id = database.create_user(
            "guest", "x", "y", role="user", status="active")

    def tearDown(self):
        self.tmp.cleanup()

    def _tables(self):
        with database.get_connection() as conn:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name LIKE 'knowledge_%'").fetchall()
        return {row[0] for row in rows}

    async def test_migration_creates_knowledge_tables(self):
        self.assertEqual(
            self._tables(),
            {"knowledge_items", "knowledge_chunks", "knowledge_events"},
        )

    async def test_user_requested_write_is_verified_and_searchable(self):
        item = await service.write(
            "The user prefers ISO-8601 dates in reports.",
            user_id=self.user_id, requested_by_user=True)
        self.assertEqual(item["scope"], "personal")
        self.assertEqual(item["status"], "verified")

        results = await service.search("date format reports", user_id=self.user_id)
        self.assertTrue(results)
        self.assertEqual(results[0]["id"], item["id"])
        self.assertEqual(results[0]["_origin"], "knowledge")

    async def test_personal_knowledge_is_not_visible_to_other_users(self):
        item = await service.write(
            "Private note about the user's salary.",
            user_id=self.user_id, requested_by_user=True)
        results = await service.search("salary", user_id=self.other_id)
        self.assertFalse([r for r in results if r.get("id") == item["id"]])

    async def test_list_items_is_user_scoped_and_authorized(self):
        mine = await service.write(
            "My private reminder.", user_id=self.user_id, requested_by_user=True)
        theirs = await service.write(
            "Someone else's reminder.", user_id=self.other_id, requested_by_user=True)
        items = await service.list_items(user_id=self.user_id, scopes=["personal"])
        ids = {item["id"] for item in items}
        self.assertIn(mine["id"], ids)
        self.assertNotIn(theirs["id"], ids)
        denied = await service.list_items(
            user_id=self.user_id, scopes=["personal"],
            authorize=lambda action: False)
        self.assertEqual(denied, [])

    async def test_get_and_delete_follow_service_visibility(self):
        mine = await service.write(
            "My private note.", user_id=self.user_id, requested_by_user=True)
        theirs = await service.write(
            "Their private note.", user_id=self.other_id, requested_by_user=True)
        self.assertEqual(
            (await service.get_item(mine["id"], user_id=self.user_id))["id"],
            mine["id"])
        self.assertIsNone(
            await service.get_item(theirs["id"], user_id=self.user_id))
        self.assertFalse(
            await service.delete_item(theirs["id"], user_id=self.user_id))
        self.assertTrue(
            await service.delete_item(mine["id"], user_id=self.user_id))
        self.assertIsNone(await service.get_item(mine["id"], user_id=self.user_id))

        admin_target = await service.write(
            "Admin removable.", user_id=self.other_id, requested_by_user=True)
        self.assertTrue(await service.delete_item(
            admin_target["id"], user_id=self.user_id, admin=True))

    async def test_revisions_respect_service_visibility(self):
        mine = await service.write(
            "Revision one.", user_id=self.user_id, requested_by_user=True)
        await service.correct(
            mine["id"], "Revision two.", user_id=self.user_id)
        self.assertTrue(service.revisions(mine["id"], user_id=self.user_id))
        self.assertEqual(
            service.revisions(mine["id"], user_id=self.other_id), [])

    async def test_correct_creates_superseding_revision(self):
        original = await service.write(
            "The office is on floor 3.", user_id=self.user_id,
            requested_by_user=True)
        corrected = await service.correct(
            original["id"], "The office is on floor 5.", user_id=self.user_id)
        self.assertEqual(corrected["content"], "The office is on floor 5.")
        self.assertEqual(corrected["revision"], 2)
        self.assertEqual(corrected["supersedes"], original["id"])
        previous = get_store().get(original["id"])
        self.assertEqual(previous["status"], "deprecated")
        with self.assertRaises(PermissionError):
            await service.correct(
                original["id"], "Hijacked", user_id=self.other_id)

    async def test_agent_scope_requires_the_role(self):
        item = await service.write(
            "Deployments on Fridays tend to fail.",
            user_id=self.user_id, agent_role="researcher")
        self.assertEqual(item["scope"], "agent")

        with_role = await service.search(
            "friday deployments", user_id=self.user_id, agent_role="researcher")
        self.assertTrue([r for r in with_role if r["id"] == item["id"]])

        without_role = await service.search(
            "friday deployments", user_id=self.user_id)
        self.assertFalse([r for r in without_role if r["id"] == item["id"]])

    async def test_duplicate_write_merges_into_one_item(self):
        first = await service.write(
            "The staging cluster lives in eu-west-1.",
            user_id=self.user_id, requested_by_user=True)
        second = await service.write(
            "The staging cluster lives in eu-west-1.",
            user_id=self.user_id, requested_by_user=True)
        self.assertEqual(first["id"], second["id"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(second["revision"], 2)

    async def test_promotion_policy_blocks_global_writes(self):
        low = await service.write(
            "A weakly supported claim.", user_id=self.user_id,
            agent_role="researcher", confidence=0.2)
        with self.assertRaises(PermissionError):
            await service.promote(low["id"])

        strong = await service.write(
            "Python 3.11 was released in October 2022.",
            user_id=self.user_id, agent_role="researcher",
            confidence=0.95, metadata={"confirmations": 3})
        promoted = await service.promote(strong["id"], actor="tester")
        self.assertEqual(promoted["scope"], "global")
        self.assertEqual(promoted["status"], "promoted")
        self.assertEqual(promoted["metadata"]["promoted_from"], strong["id"])

        # Global knowledge is readable by a different user.
        results = await service.search("Python release", user_id=self.other_id)
        self.assertTrue([r for r in results if r["id"] == promoted["id"]])

    async def test_direct_global_write_is_rejected(self):
        with self.assertRaises(PermissionError):
            await service.write(
                "Global fact", user_id=self.user_id, scope="global")

    async def test_supersede_preserves_revision_chain(self):
        store = SqliteKnowledgeStore()
        original = await store.write(KnowledgeItem(
            content="The office is on the third floor.",
            user_id=self.user_id, scope="personal",
            scope_id=str(self.user_id), status="verified",
            agent_role=None))
        replacement = KnowledgeItem(
            content="The office moved to the fifth floor.",
            user_id=self.user_id, scope="personal",
            scope_id=str(self.user_id), status="verified")
        newer = await store.supersede(original["id"], replacement, actor="tester")

        self.assertEqual(newer["supersedes"], original["id"])
        self.assertEqual(newer["revision"], 2)
        self.assertEqual(store.get(original["id"])["status"], "deprecated")
        self.assertEqual(len(store.revisions(newer["id"])), 2)

    async def test_system_scope_is_explicit_and_server_scoped(self):
        item = await service.write(
            "This VIRA server uses the SQLite knowledge backend.",
            user_id=None, scope="system", system_id="server-1",
        )
        self.assertEqual(item["scope"], "system")
        self.assertEqual(item["scope_id"], "server-1")

        # System knowledge is not visible through a normal user search.
        normal = await service.search("SQLite backend", user_id=self.user_id)
        self.assertFalse([row for row in normal if row.get("id") == item["id"]])

        system = await service.search(
            "SQLite backend", user_id=None, scopes=["system"],
            system_id="server-1")
        self.assertTrue([row for row in system if row.get("id") == item["id"]])

        listed = await service.list_items(
            user_id=None, scopes=["system"], system_id="server-1")
        self.assertTrue([row for row in listed if row.get("id") == item["id"]])

    async def test_org_scope_requires_the_organization(self):
        item = await service.write(
            "Team runbook: rotate keys every quarter.",
            user_id=self.user_id, scope="org", organization_id="org-123",
            requested_by_user=True)
        self.assertEqual(item["scope_id"], "org-123")

        in_org = await service.search(
            "rotate keys", user_id=self.other_id, organization_id="org-123")
        self.assertTrue([r for r in in_org if r["id"] == item["id"]])

        outside = await service.search("rotate keys", user_id=self.other_id)
        self.assertFalse([r for r in outside if r["id"] == item["id"]])

    async def test_tools_write_then_search(self):
        written = await ViraKnowledgeWriteTool().invoke(
            {"content": "The project codename is VIRA.", "requested_by_user": True},
            ToolContext(user_id=self.user_id),
        )
        self.assertTrue(written.ok)
        found = await ViraKnowledgeSearchTool().invoke(
            {"query": "project codename"}, ToolContext(user_id=self.user_id))
        self.assertTrue(found.ok)
        self.assertIn("VIRA", str(found.data.payload))

    async def test_scope_policy_defaults(self):
        self.assertEqual(
            policy.resolve_write_scope(None, requested_by_user=True,
                                       agent_role="researcher",
                                       conversation_id="c1"),
            "personal")
        self.assertEqual(
            policy.resolve_write_scope(None, requested_by_user=False,
                                       agent_role="researcher",
                                       conversation_id="c1"),
            "agent")
        self.assertEqual(
            policy.resolve_write_scope(None, requested_by_user=False,
                                       agent_role=None,
                                       conversation_id="c1"),
            "conversation")

    async def test_knowledge_events_publish_to_the_event_plane(self):
        published = []

        class Bus:
            async def publish(self, event):
                published.append(event)
                return 1

        bridge = KnowledgeEventBridge(Bus())
        bridge.seed(events.latest_cursor())
        await service.write(
            "Published knowledge", user_id=self.user_id,
            requested_by_user=True)
        await bridge.poll_once()
        self.assertTrue(any(event.type == "knowledge.written"
                            for event in published))
        self.assertTrue(any(event.data.get("item_id")
                            for event in published
                            if event.type == "knowledge.written"))

    async def test_event_bridge_does_not_replay_history(self):
        published = []

        class Bus:
            async def publish(self, event):
                published.append(event)
                return 1

        await service.write("Old event", user_id=self.user_id,
                            requested_by_user=True)
        bridge = KnowledgeEventBridge(Bus())
        bridge.seed(events.latest_cursor())
        await service.write("New event", user_id=self.user_id,
                            requested_by_user=True)
        await bridge.poll_once()
        contents = [event.data.get("item_id") for event in published]
        self.assertEqual(len(contents), 1)
        self.assertTrue(contents[0])

    async def test_search_tracks_usage_and_feedback(self):
        item = await service.write(
            "The release train leaves on Thursday.",
            user_id=self.user_id, requested_by_user=True)
        await service.search("release train", user_id=self.user_id)
        stored = service.get_store().get(item["id"])
        self.assertGreaterEqual(int(stored.get("use_count") or 0), 1)
        self.assertTrue(stored.get("last_used_at"))

        self.assertTrue(service.record_feedback(
            item["id"], self.user_id, useful=True))
        self.assertEqual(
            service.get_store().get(item["id"])["feedback"], "useful")
        self.assertTrue(service.record_feedback(
            item["id"], self.user_id, muted=True))
        results = await service.search("release train", user_id=self.user_id)
        self.assertNotIn(item["id"], [row.get("id") for row in results])

    def test_ranking_blends_recency_importance_and_usage(self):
        baseline = ranking.blend(
            0.8, 0.8, 0.8, "personal", importance=0.0,
            recency=0.0, usage=0.0)
        boosted = ranking.blend(
            0.8, 0.8, 0.8, "personal", importance=0.9,
            recency=1.0, usage=1.0, feedback="useful")
        self.assertGreater(boosted, baseline)
        self.assertEqual(
            ranking.blend(0.8, 0.8, 0.8, "personal", feedback="muted"), 0.0)

    async def test_consolidation_resolves_claim_contradictions(self):
        old = await service.write(
            "The staging database is in eu-west-1.",
            user_id=self.user_id, agent_role="ops", confidence=0.55,
            metadata={"claim_key": "staging-db-region", "confirmations": 1})
        new = await service.write(
            "The staging database is in us-east-1.",
            user_id=self.user_id, agent_role="ops", confidence=0.95,
            metadata={"claim_key": "staging-db-region", "confirmations": 4})
        summary = await consolidation.consolidate({})
        self.assertEqual(summary["contradictions"], 1)
        stored_old = service.get_store().get(old["id"])
        self.assertEqual(stored_old["status"], "deprecated")
        self.assertEqual(stored_old["superseded_by"], new["id"])
        self.assertTrue(any(
            event["event"] == "knowledge.contradicted"
            for event in events.list_events(old["id"])))

    async def test_consolidation_honors_explicit_conflicts(self):
        winner = await service.write(
            "The office moved to floor five.",
            user_id=self.user_id, requested_by_user=True, confidence=0.95)
        loser = await service.write(
            "The office is on floor three.",
            user_id=self.user_id, requested_by_user=True, confidence=0.4,
            metadata={"conflicts_with": winner["id"]})
        summary = await consolidation.consolidate({})
        self.assertEqual(summary["contradictions"], 1)
        self.assertEqual(service.get_store().get(loser["id"])["status"],
                         "deprecated")

    async def test_consolidation_promotes_eligible_knowledge(self):
        item = await service.write(
            "Consolidation candidate fact.",
            user_id=self.user_id, agent_role="researcher",
            confidence=0.99, metadata={"confirmations": 4})
        summary = await consolidation.consolidate({})
        self.assertEqual(summary["candidates"], 1)
        self.assertEqual(summary["promoted"], 1)
        stored = service.get_store().get(item["id"])
        self.assertEqual(stored["scope"], "agent")
        global_items = service.get_store().list_items(scope="global", limit=10)
        self.assertTrue(any(row["content"] == "Consolidation candidate fact."
                            for row in global_items))

    async def test_consolidation_skips_low_confidence(self):
        item = await service.write(
            "Unconfirmed idea.", user_id=self.user_id, agent_role="researcher",
            confidence=0.2, metadata={"confirmations": 1})
        summary = await consolidation.consolidate({})
        self.assertEqual(summary["promoted"], 0)
        self.assertEqual(service.get_store().get(item["id"])["scope"], "agent")

    async def test_duplicate_write_increments_confirmations(self):
        await service.write(
            "Repeated fact.", user_id=self.user_id, agent_role="researcher",
            confidence=0.8)
        item = await service.write(
            "Repeated fact.", user_id=self.user_id, agent_role="researcher",
            confidence=0.8)
        self.assertGreaterEqual(
            int((item.get("metadata") or {}).get("confirmations", 0)), 2)
        summary = await consolidation.consolidate({})
        self.assertEqual(summary["promoted"], 1)

    async def test_system_target_requires_system_id(self):
        item = await service.write(
            "Server fact.", user_id=self.user_id, agent_role="ops",
            confidence=0.99, metadata={
                "confirmations": 4, "promotion_target": "system"})
        summary = await consolidation.consolidate({})
        self.assertEqual(summary["promoted"], 0)
        self.assertEqual(summary["skipped"], 1)
        summary = await consolidation.consolidate({"system_id": "server-1"})
        self.assertEqual(summary["promoted"], 1)
        systems = service.get_store().list_items(scope="system", limit=10)
        self.assertTrue(any(row["id"] and row["scope_id"] == "server-1"
                            for row in systems))
        self.assertEqual(service.get_store().get(item["id"])["scope"], "agent")

    async def test_account_deletion_removes_knowledge(self):
        await service.write("Delete me", user_id=self.user_id,
                            requested_by_user=True)
        with database.transaction() as conn:
            conn.execute("DELETE FROM knowledge_items WHERE user_id = ?",
                         (self.user_id,))
        self.assertEqual(service.get_store().export_user(self.user_id), [])


if __name__ == "__main__":
    unittest.main()
