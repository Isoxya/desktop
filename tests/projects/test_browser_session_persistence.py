# -*- coding: utf-8 -*-
"""Projects remember their open browser tabs and ask before exporting them."""

import copy
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from isoxya.browser.session_state import (
    DEFAULT_BROWSER_PAGE, MAX_BROWSER_TABS, empty_browser_session,
    normalize_browser_page, normalize_browser_session,
    restore_browser_session,
)
from isoxya.projects.core import load_app_state, save_app_state
from isoxya.projects.core.bundle import export_bundle
from tests.support import DEFAULT_WEBDRIVER_CONFIG


class BrowserPageTest(unittest.TestCase):
    def test_only_web_pages_and_blank_tabs_are_kept(self):
        self.assertEqual(normalize_browser_page("https://example.com/a"),
                         "https://example.com/a")
        self.assertEqual(normalize_browser_page("HTTP://example.com"),
                         "HTTP://example.com")
        self.assertEqual(normalize_browser_page("about:blank"),
                         "about:blank")
        for value in ("javascript:alert(1)", "data:text/html,x", "",
                      None, 42, "file:///etc/passwd"):
            self.assertEqual(normalize_browser_page(value), "", value)
        self.assertEqual(normalize_browser_page("https://x.test/\n"),
                         "https://x.test/")


class BrowserSessionTest(unittest.TestCase):
    def test_tabs_and_selected_index_are_normalized(self):
        session = normalize_browser_session({
            "tabs": ["https://a.test", "javascript:alert(1)",
                     "https://b.test"],
            "selected": 9,
        })
        self.assertEqual(session, {
            "tabs": ["https://a.test", "https://b.test"], "selected": 1,
        })
        self.assertEqual(normalize_browser_session({"tabs": ["bad"]}),
                         empty_browser_session())
        self.assertEqual(normalize_browser_session(None),
                         empty_browser_session())

    def test_tab_list_is_capped(self):
        urls = [f"https://example.test/{index}"
                for index in range(MAX_BROWSER_TABS + 10)]
        session = normalize_browser_session({"tabs": urls, "selected": 0})
        self.assertEqual(len(session["tabs"]), MAX_BROWSER_TABS)

    def test_an_empty_session_opens_the_default_page(self):
        self.assertEqual(restore_browser_session(None), {
            "tabs": [DEFAULT_BROWSER_PAGE], "selected": 0,
        })
        saved = {"tabs": ["https://a.test", "https://b.test"],
                 "selected": 1}
        self.assertEqual(restore_browser_session(saved), saved)


class BrowserSessionPersistenceTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = os.path.join(self.directory.name, "project.isy")
        self.session = {
            "tabs": ["https://example.com/one", "https://example.com/two"],
            "selected": 1,
        }

    def _load(self):
        return load_app_state(
            self.path, {}, copy.deepcopy(DEFAULT_WEBDRIVER_CONFIG),
            include_browser_session=True)[-1]

    def test_save_and_load_round_trip_the_tabs(self):
        self.assertTrue(save_app_state(
            self.path, [], {}, DEFAULT_WEBDRIVER_CONFIG,
            browser_session=self.session))
        self.assertEqual(self._load(), self.session)
        with zipfile.ZipFile(self.path) as archive:
            project = json.loads(archive.read("project.json"))
        self.assertEqual(project["browser_session"], self.session)

    def test_projects_without_tabs_load_an_empty_session(self):
        self.assertTrue(save_app_state(
            self.path, [], {}, DEFAULT_WEBDRIVER_CONFIG))
        self.assertEqual(self._load(), empty_browser_session())
        with zipfile.ZipFile(self.path) as archive:
            project = json.loads(archive.read("project.json"))
        self.assertNotIn("browser_session", project)

    def test_unsafe_urls_are_not_written(self):
        self.assertTrue(save_app_state(
            self.path, [], {}, DEFAULT_WEBDRIVER_CONFIG,
            browser_session={"tabs": ["javascript:alert(1)"], "selected": 0}))
        self.assertEqual(self._load(), empty_browser_session())

    def test_export_can_include_or_exclude_the_tabs(self):
        self.assertTrue(save_app_state(
            self.path, [], {}, DEFAULT_WEBDRIVER_CONFIG,
            browser_session=self.session))

        included = os.path.join(self.directory.name, "included.isy")
        export_bundle(self.path, included, include_browser_session=True)
        with zipfile.ZipFile(included) as archive:
            project = json.loads(archive.read("project.json"))
            manifest = json.loads(archive.read("manifest.json"))
        self.assertEqual(project["browser_session"], self.session)
        self.assertTrue(manifest["has_browser_session"])

        excluded = os.path.join(self.directory.name, "excluded.isy")
        export_bundle(self.path, excluded, include_browser_session=False)
        with zipfile.ZipFile(excluded) as archive:
            project = json.loads(archive.read("project.json"))
            manifest = json.loads(archive.read("manifest.json"))
        self.assertNotIn("browser_session", project)
        self.assertFalse(manifest["has_browser_session"])


class BrowserSessionUiStructureTest(unittest.TestCase):
    def test_tabs_are_captured_restored_and_offered_on_export(self):
        root = Path(__file__).resolve().parents[2]
        tabs = (root / "isoxya" / "ui" / "browser" / "tabs.py").read_text(
            encoding="utf-8")
        for needle in (
            "def current_browser_session",
            "def _restore_browser_session",
            "def _flush_browser_session_save",
            "_remember_browser_session",
            "profiles.is_incognito",
        ):
            self.assertIn(needle, tabs)

        session = (root / "isoxya" / "ui" / "shell" / "session.py").read_text(
            encoding="utf-8")
        self.assertIn('"browser_session": copy.deepcopy(', session)
        self.assertIn("include_browser_session=True", session)

        export = (root / "isoxya" / "ui" / "projects" /
                  "export_dialog.py").read_text(encoding="utf-8")
        self.assertIn('title="Browser tabs"', export)
        self.assertIn("include_browser_session", export)


if __name__ == "__main__":
    unittest.main()
