"""Durable agent mailbox: targeting, broadcast, polling and request/reply."""
import asyncio
import tempfile
import unittest
from pathlib import Path

from vira.agent.orchestration import mailbox_store
from vira.agent.orchestration.mailbox import AgentMailbox
from vira.agent.orchestration.message_bus import AgentMessageBus
from vira.identity.auth import database
from vira.agent.plane.directory import AgentRecord
from vira.agent.plane.scheduler import AgentScheduler
from vira.core.component_manifest import Manifest


class AgentMailboxTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_path = database.DB_PATH
        database.DB_PATH = Path(self.tmp.name) / "mailbox.sqlite3"
        database.init_db()
        self.bus = AgentMessageBus()
        self.mailbox = AgentMailbox(self.bus, poll_interval=0.05)
        self.records = []
        self.mailbox.set_target_resolver(
            lambda event_type: [
                record for record in self.records
                if event_type in record["events"] or "*" in record["events"]
            ])

    def tearDown(self):
        database.DB_PATH = self.old_path
        self.tmp.cleanup()

    def record(self, agent_id, *events):
        self.records.append({"agent_id": agent_id, "events": events})

    async def test_targeted_send_persists_and_can_be_acked(self):
        self.record("b", "agent.task")
        self.mailbox.set_local_agents(lambda: ["a", "b"])
        message = await self.mailbox.send(
            sender_agent_id="a", event_type="agent.task", data={"value": 1},
            target_agent_ids=["b"])
        inbox = self.mailbox.inbox("b")
        self.assertEqual(len(inbox), 1)
        self.assertEqual(inbox[0].message_id, message.message_id)
        self.assertEqual(inbox[0].data, {"value": 1})
        self.assertEqual(inbox[0].status, "delivered")
        self.assertTrue(self.mailbox.ack(message.message_id, "b"))
        self.assertEqual(self.mailbox.inbox("b", status="acked")[0].status,
                         "acked")

    async def test_broadcast_resolves_subscribers_and_excludes_sender(self):
        self.record("a", "agent.notice")
        self.record("b", "agent.notice")
        self.record("c", "other.event")
        self.mailbox.set_local_agents(lambda: ["a", "b", "c"])
        message = await self.mailbox.send(
            sender_agent_id="a", event_type="agent.notice", data={"x": 1})
        self.assertEqual(message.target_agent_ids, ["b"])
        self.assertEqual([item.message_id for item in self.mailbox.inbox("b")],
                         [message.message_id])
        self.assertEqual(self.mailbox.inbox("a"), [])

    async def test_remote_delivery_is_picked_up_by_poller(self):
        seen = []

        async def handler(message):
            seen.append(message.message_id)

        await self.bus.subscribe("agent.task", handler)
        self.mailbox.set_local_agents(lambda: [])
        message = await self.mailbox.send(
            sender_agent_id="a", event_type="agent.task", data={},
            target_agent_ids=["b"])
        self.assertEqual(seen, [])
        self.mailbox.set_local_agents(lambda: ["b"])
        self.assertEqual(await self.mailbox.deliver_pending(), 1)
        await asyncio.sleep(0)
        self.assertEqual(seen, [message.message_id])
        self.assertEqual(self.mailbox.inbox("b")[0].status, "delivered")

    async def test_scheduler_acknowledges_after_handling(self):
        self.mailbox.set_local_agents(lambda: ["b"])
        handled = []

        class Agent:
            async def handle(self, message):
                handled.append(message.message_id)

        record = AgentRecord(
            agent_id="b", component_id="agent.b", name="B", version="1",
            agent=Agent(), manifest=Manifest(id="agent.b", kind="agent"),
        )
        message = await self.mailbox.send(
            sender_agent_id="a", event_type="agent.task", data={},
            target_agent_ids=["b"])
        scheduler = AgentScheduler(mailbox=self.mailbox)
        scheduler.submit(record, message)
        for _ in range(50):
            if handled:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(handled, [message.message_id])
        self.assertEqual(self.mailbox.inbox("b", status="acked")[0].status,
                         "acked")

    async def test_export_delete_and_retention_are_user_scoped(self):
        self.mailbox.set_local_agents(lambda: ["b"])
        message = await self.mailbox.send(
            sender_agent_id="a", event_type="agent.task", data={"x": 1},
            target_agent_ids=["b"], actor_user_id=1, device_id="dev-1")
        exported = mailbox_store.export_user(1)
        self.assertEqual([row["message_id"] for row in exported],
                         [message.message_id])
        self.assertEqual(mailbox_store.export_user(2), [])
        self.assertEqual(mailbox_store.delete_for_user(1), 1)
        self.assertEqual(mailbox_store.export_user(1), [])

        old = await self.mailbox.send(
            sender_agent_id="a", event_type="agent.task", data={},
            target_agent_ids=["b"], actor_user_id=2)
        with database.transaction() as conn:
            conn.execute(
                "UPDATE agent_messages SET created_at = ? WHERE message_id = ?",
                ("2000-01-01T00:00:00+00:00", old.message_id))
        self.assertEqual(mailbox_store.purge_older_than(7), 1)
        self.assertEqual(mailbox_store.export_user(2), [])

    async def test_request_receives_a_reply(self):
        self.record("b", "agent.ask")
        self.mailbox.set_local_agents(lambda: ["a", "b"])

        async def responder():
            for _ in range(100):
                inbox = self.mailbox.inbox("b")
                if inbox:
                    await self.mailbox.send(
                        sender_agent_id="b", event_type="agent.answer",
                        data={"ok": True}, target_agent_ids=["a"],
                        reply_to=inbox[0].message_id)
                    return
                await asyncio.sleep(0.02)

        task = asyncio.create_task(responder())
        reply = await self.mailbox.request(
            sender_agent_id="a", event_type="agent.ask", data={},
            target_agent_ids=["b"], timeout=2)
        await task
        self.assertIsNotNone(reply)
        self.assertEqual(reply.data, {"ok": True})


if __name__ == "__main__":
    unittest.main()
