"""Deterministic subagent selector tests."""

from __future__ import annotations

import unittest

from vira_server.agent.contracts import AgentDefinition, AgentMode
from vira_server.agent.selector import select


def agent(name, description, mode=AgentMode.SUBAGENT, **kwargs):
    return AgentDefinition(
        name=name,
        description=description,
        prompt=description,
        mode=mode,
        **kwargs,
    )


class SelectorTests(unittest.TestCase):
    def test_matches_description_and_tools(self):
        current = agent("supervisor", "routes work", AgentMode.PRIMARY)
        definitions = [
            agent("postgres", "Postgres database health", tools=("database.query",)),
            agent("web", "Web research and browsing", tools=("web.search",)),
        ]
        selected = select(current, "check postgres database", definitions)
        self.assertEqual(selected[0].definition.name, "postgres")
        self.assertTrue(selected[0].reason)

    def test_name_hit_gets_priority(self):
        current = agent("supervisor", "routes work", AgentMode.PRIMARY)
        definitions = [
            agent("alpha", "General helper"),
            agent("beta", "General helper"),
        ]
        selected = select(current, "ask beta for this", definitions)
        self.assertEqual(selected[0].definition.name, "beta")

    def test_primary_hidden_and_supervisor_are_excluded(self):
        current = agent("root", "root", AgentMode.PRIMARY)
        definitions = [
            agent("primary", "primary match", AgentMode.PRIMARY),
            agent("hidden", "hidden match", hidden=True),
            agent("nested", "nested match", strategy="supervisor"),
            agent("usable", "usable match"),
        ]
        selected = select(current, "match", definitions)
        self.assertEqual([item.definition.name for item in selected], ["usable"])

    def test_limit_is_enforced(self):
        current = agent("root", "root", AgentMode.PRIMARY)
        definitions = [
            agent(f"agent{i}", "common match") for i in range(10)
        ]
        self.assertEqual(len(select(current, "match", definitions, limit=3)), 3)

    def test_empty_query_returns_no_candidates(self):
        current = agent("root", "root", AgentMode.PRIMARY)
        self.assertEqual(select(current, "!!!", [agent("a", "match")]), [])


if __name__ == "__main__":
    unittest.main()
