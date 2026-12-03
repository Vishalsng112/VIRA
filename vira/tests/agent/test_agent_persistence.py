"""Persisted agent definitions can survive a kernel restart."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import yaml

from vira.agent import versioning
from vira.agent.profiles.loader import merge_agent_sources
from vira.identity.auth import database
from vira.api.kernel_host import KernelHost

ROOT = Path(__file__).resolve().parents[3]


CONFIG_AGENT = {
    "name": "Chatbot",
    "module": "vira.agent.builtin.chat_agent",
    "class": "ChatAgent",
    "agent_id": "chatbot",
    "enabled": True,
    "config": {"system_prompt": "config prompt"},
}


def persisted(prompt: str = "database prompt", **overrides):
    item = {
        "agent_id": "chatbot",
        "name": "Chatbot",
        "version": "2.0.0",
        "module": "vira.agent.builtin.chat_agent",
        "class_name": "ChatAgent",
        "description": "Default chat agent",
        "capabilities": [],
        "subscribed_events": ["user.message"],
        "config": {"system_prompt": prompt},
        "enabled": True,
        "updated_at": "2026-12-03T00:00:00+00:00",
    }
    item.update(overrides)
    return item


class MergeAgentSourcesTests(unittest.TestCase):
    def test_disabled_flag_keeps_configuration_authoritative(self):
        merged = merge_agent_sources(
            [CONFIG_AGENT], [persisted()], load_persisted=False)
        self.assertEqual(merged, [CONFIG_AGENT])

    def test_persisted_definition_overrides_same_agent_id(self):
        merged = merge_agent_sources(
            [CONFIG_AGENT], [persisted()], load_persisted=True)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["agent_id"], "chatbot")
        self.assertEqual(merged[0]["config"]["system_prompt"],
                         "database prompt")

    def test_persisted_definition_overrides_same_identity(self):
        config = dict(CONFIG_AGENT)
        config.pop("agent_id")
        merged = merge_agent_sources(
            [config], [persisted()], load_persisted=True)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["agent_id"], "chatbot")

    def test_config_only_agent_is_kept(self):
        other = {
            "name": "Other", "module": "vira.agent.SomeAgent",
            "class": "SomeAgent", "agent_id": "other", "enabled": True,
        }
        merged = merge_agent_sources(
            [CONFIG_AGENT, other], [persisted()], load_persisted=True)
        self.assertEqual({item["agent_id"] for item in merged},
                         {"chatbot", "other"})

    def test_disabled_persisted_definition_stays_disabled(self):
        merged = merge_agent_sources(
            [CONFIG_AGENT], [persisted(enabled=False)], load_persisted=True)
        self.assertEqual(merged, [])

    def test_newest_persisted_definition_wins(self):
        older = persisted("older", updated_at="2026-12-01T00:00:00+00:00")
        newer = persisted("newer", updated_at="2026-12-03T00:00:00+00:00")
        merged = merge_agent_sources(
            [CONFIG_AGENT], [older, newer], load_persisted=True)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["config"]["system_prompt"], "newer")


class PersistedAgentBootTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.old_db_path = database.DB_PATH
        database.DB_PATH = self.root / "vira.sqlite3"
        config = yaml.safe_load((ROOT / "config.yaml").read_text(
            encoding="utf-8"))
        config["kernel"]["checkpoint_dir"] = str(self.root / "checkpoints")
        config["kernel"]["logs_dir"] = str(self.root / "logs")
        config["kernel"]["plugins_dir"] = str(self.root / "plugins")
        config["tools"]["workspace_root"] = str(self.root / "workspace")
        config["workspace"]["root"] = str(self.root / "workspaces")
        config["agent_scheduler"]["enabled"] = False
        config["agent_policy"]["load_persisted_agents"] = True
        config["sensors"] = []
        config["agents"] = [config["agents"][0]]
        self.config_prompt = config["agents"][0]["config"]["system_prompt"]
        self.config_path = self.root / "config.yaml"
        self.config_path.write_text(
            yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
        self.hosts = []

    async def asyncTearDown(self):
        for host in self.hosts:
            if host.is_running():
                await host.shutdown()
        database.DB_PATH = self.old_db_path
        self.tmp.cleanup()

    async def _boot(self):
        host = KernelHost(str(self.config_path))
        self.hosts.append(host)
        await host.boot()
        return host

    async def test_saved_prompt_survives_restart_without_duplicates(self):
        first = await self._boot()
        instance = await first.agent_service.get_instance("chatbot")
        self.assertEqual(instance.name, "Chatbot")
        self.assertEqual(instance.config["system_prompt"], self.config_prompt)

        record = database.get_agent_definition("chatbot")
        record["version"] = "2.0.0"
        record["config"] = {**record["config"],
                            "system_prompt": "durable prompt"}
        versioning.save_definition(record)
        await first.shutdown()

        second = await self._boot()
        loaded = await second.agent_service.list_agents()
        ids = [item.agent_id for item in loaded]
        self.assertIn("chatbot", ids)
        self.assertEqual(ids.count("chatbot"), 1)
        instance = await second.agent_service.get_instance("chatbot")
        self.assertEqual(instance.name, "Chatbot")
        self.assertEqual(instance.version, "2.0.0")
        self.assertEqual(instance.config["system_prompt"], "durable prompt")

    async def test_flag_off_restores_configuration_prompt(self):
        first = await self._boot()
        record = database.get_agent_definition("chatbot")
        record["config"] = {**record["config"],
                            "system_prompt": "database prompt"}
        versioning.save_definition(record)
        await first.shutdown()

        config = yaml.safe_load(self.config_path.read_text(encoding="utf-8"))
        config["agent_policy"]["load_persisted_agents"] = False
        self.config_path.write_text(
            yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

        second = await self._boot()
        instance = await second.agent_service.get_instance("chatbot")
        self.assertEqual(instance.config["system_prompt"],
                         self.config_prompt)


if __name__ == "__main__":
    unittest.main()
