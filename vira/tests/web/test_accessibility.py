"""Static accessibility smoke checks for the web console shell."""
from __future__ import annotations

import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATIC = ROOT / "vira" / "web" / "static"
SOURCE = ROOT / "vira" / "web" / "frontend" / "src"


class _AuditParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.lang = ""
        self.title = ""
        self.scripts = []
        self._title = False

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "html":
            self.lang = values.get("lang", "")
        if tag == "title":
            self._title = True
        if tag == "script" and values.get("src"):
            self.scripts.append(values["src"])

    def handle_data(self, data):
        if self._title:
            self.title += data

    def handle_endtag(self, tag):
        if tag == "title":
            self._title = False


class AccessibilitySmokeTests(unittest.TestCase):
    def test_console_shell_declares_language_and_title(self):
        parser = _AuditParser()
        parser.feed((STATIC / "app" / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(parser.lang, "en")
        self.assertIn("VIRA", parser.title)
        self.assertTrue(parser.scripts)

    def test_focus_visible_and_reduced_motion_styles_exist(self):
        css = (SOURCE / "styles.css").read_text(encoding="utf-8")
        self.assertIn(":focus", css)
        self.assertIn("outline", css)
        self.assertIn("prefers-reduced-motion", css)

    def test_shell_has_named_navigation_and_landmarks(self):
        app = (SOURCE / "app.tsx").read_text(encoding="utf-8")
        self.assertIn("class=\"sidebar\"", app)
        self.assertIn('aria-label="Main navigation"', app)
        self.assertIn("id=\"main-content\"", app)
        self.assertIn("<main class=\"content\"", app)
        self.assertIn("New chat", app)


if __name__ == "__main__":
    unittest.main()
