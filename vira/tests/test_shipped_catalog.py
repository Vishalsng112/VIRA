"""The shipped profile/subagent catalog is loaded and selectable."""
import unittest

from vira.agent.definitions import load_definitions, selectable_profiles


class ShippedCatalogTests(unittest.TestCase):
    def test_builtin_profiles_and_subagents_are_present(self):
        definitions = load_definitions()
        expected = {
            "researcher", "coder", "analyst", "writer", "assistant",
            "explorer", "reviewer", "tester", "summarizer", "critic",
            "planner",
        }
        self.assertTrue(expected <= set(definitions), set(definitions))
        self.assertEqual(definitions["coder"].policy, "coder")
        self.assertEqual(definitions["researcher"].mode, "all")
        self.assertEqual(definitions["explorer"].mode, "subagent")
        self.assertTrue(definitions["researcher"].expose)
        self.assertTrue(definitions["tester"].expose)

    def test_every_shipped_profile_has_unique_name_and_prompt(self):
        definitions = load_definitions()
        self.assertEqual(len(definitions), len(set(definitions)))
        for name, definition in definitions.items():
            self.assertTrue(definition.description, name)
            self.assertTrue(definition.prompt, name)
            self.assertEqual(definition.name, name)

    def test_selectable_profiles_are_the_user_facing_ones(self):
        definitions = load_definitions()
        selected = selectable_profiles(definitions)
        self.assertTrue({
            "researcher", "coder", "analyst", "writer", "assistant",
        } <= set(selected))
        self.assertFalse({"explorer", "reviewer", "tester",
                          "summarizer", "critic", "planner"} & set(selected))


if __name__ == "__main__":
    unittest.main()
