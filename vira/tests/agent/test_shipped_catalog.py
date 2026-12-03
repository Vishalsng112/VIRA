"""The shipped profile/subagent catalog is loaded and selectable."""
import unittest

from vira.agent.profiles.loader import load_definitions, selectable_profiles


class ShippedCatalogTests(unittest.TestCase):
    def test_builtin_profiles_and_subagents_are_present(self):
        definitions = load_definitions()
        expected = {
            "build", "plan", "researcher", "coder", "analyst", "writer",
            "assistant", "explorer", "reviewer", "tester", "summarizer",
            "critic", "planner",
        }
        self.assertTrue(expected <= set(definitions), set(definitions))
        self.assertEqual(definitions["build"].policy, "coder")
        self.assertEqual(definitions["build"].mode, "primary")
        self.assertEqual(definitions["build"].max_steps, 16)
        self.assertEqual(definitions["build"].max_tokens, 65536)
        self.assertEqual(definitions["build"].verification, "on_write")
        self.assertIn("shell.run", definitions["build"].expose)
        self.assertIn("shell.job", definitions["build"].expose)
        self.assertIn("sandbox.read", definitions["build"].expose)
        self.assertIn("sandbox.write", definitions["build"].expose)
        self.assertIn("vira.verify", definitions["build"].expose)
        self.assertNotIn("workspace.sandbox", definitions["build"].expose)
        self.assertNotIn("project.run", definitions["build"].expose)
        self.assertNotIn("runtime.run", definitions["build"].expose)
        self.assertIn("shell.run", definitions["coder"].expose)
        self.assertIn("sandbox.read", definitions["coder"].expose)
        self.assertNotIn("workspace.sandbox", definitions["coder"].expose)
        self.assertNotIn("project.run", definitions["coder"].expose)
        self.assertNotIn("runtime.run", definitions["coder"].expose)
        self.assertIn("shell.run", definitions["tester"].expose)
        self.assertNotIn("runtime.run", definitions["tester"].expose)
        self.assertEqual(definitions["coder"].policy, "coder")
        self.assertEqual(definitions["plan"].policy, "plan")
        self.assertEqual(definitions["researcher"].mode, "subagent")
        self.assertEqual(definitions["coder"].mode, "subagent")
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
        self.assertEqual(set(selected), {"build", "plan"})
        self.assertFalse({"researcher", "coder", "analyst", "writer",
                          "assistant", "explorer", "reviewer", "tester",
                          "summarizer", "critic", "planner"} & set(selected))


if __name__ == "__main__":
    unittest.main()
