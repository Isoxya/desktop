# -*- coding: utf-8 -*-
"""The AI conversation is a separate archive member and an import option."""

import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from webstudio.project import load_app_state, save_app_state
from webstudio.project.bundle import export_bundle
from webstudio.project.chat_archive import (
    CHAT_MEMBER, project_has_chat, read_project_chat,
)
from webstudio.projects import library
from webstudio.settings.defaults import (
    DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG,
)

CHAT = [
    {"role": "user", "content": "Hello"},
    {"role": "assistant", "content": "Hi there"},
]


class ChatArchiveTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = os.path.join(self.directory.name, "project.webstudio")

    def _save(self, chat=CHAT, path=None):
        return save_app_state(
            path or self.path, [], {}, DEFAULT_WEBDRIVER_CONFIG, chat=chat)

    def _chat(self, path=None):
        return load_app_state(
            path or self.path, DEFAULT_VARIABLES,
            DEFAULT_WEBDRIVER_CONFIG)[4]

    def test_chat_is_stored_outside_project_json(self):
        self.assertTrue(self._save())
        with zipfile.ZipFile(self.path) as archive:
            names = archive.namelist()
            project = json.loads(archive.read("project.json"))
            chat = json.loads(archive.read(CHAT_MEMBER))
            manifest = json.loads(archive.read("manifest.json"))
        self.assertNotIn("chat", project)
        self.assertEqual(chat, CHAT)
        self.assertIn(CHAT_MEMBER, names)
        self.assertTrue(manifest["has_chat"])
        self.assertEqual(self._chat(), CHAT)
        self.assertTrue(project_has_chat(self.path))
        self.assertEqual(read_project_chat(self.path), CHAT)

    def test_unchanged_chat_is_not_appended_on_every_save(self):
        self.assertTrue(self._save())
        self.assertTrue(self._save())
        with zipfile.ZipFile(self.path) as archive:
            names = archive.namelist()
        self.assertEqual(names.count(CHAT_MEMBER), 1)
        self.assertEqual(names.count("project.json"), 2)

        changed = [{"role": "user", "content": "Changed"}]
        self.assertTrue(self._save(changed))
        with zipfile.ZipFile(self.path) as archive:
            names = archive.namelist()
            stored = json.loads(archive.read(CHAT_MEMBER))
        self.assertEqual(names.count(CHAT_MEMBER), 2)
        self.assertEqual(stored, changed)
        self.assertEqual(self._chat(), changed)

    def test_unchanged_chat_is_not_read_back_from_the_archive(self):
        self.assertTrue(self._save())
        with mock.patch.object(
                zipfile.ZipFile, "read",
                side_effect=AssertionError("chat member was read")):
            self.assertTrue(self._save())

    def test_manifest_records_the_chat_digest(self):
        self.assertTrue(self._save())
        with zipfile.ZipFile(self.path) as archive:
            first = json.loads(archive.read("manifest.json"))
        self.assertTrue(first["chat_sha256"])
        self.assertTrue(self._save([{"role": "user", "content": "New"}]))
        with zipfile.ZipFile(self.path) as archive:
            second = json.loads(archive.read("manifest.json"))
        self.assertNotEqual(first["chat_sha256"], second["chat_sha256"])

    def test_export_can_include_or_exclude_the_chat(self):
        self.assertTrue(self._save())

        included = os.path.join(self.directory.name, "included.webstudio")
        export_bundle(self.path, included, include_chat=True)
        with zipfile.ZipFile(included) as archive:
            names = archive.namelist()
            project = json.loads(archive.read("project.json"))
            manifest = json.loads(archive.read("manifest.json"))
        self.assertIn(CHAT_MEMBER, names)
        self.assertNotIn("chat", project)
        self.assertTrue(manifest["has_chat"])
        self.assertEqual(self._chat(included), CHAT)

        excluded = os.path.join(self.directory.name, "excluded.webstudio")
        export_bundle(self.path, excluded, include_chat=False)
        with zipfile.ZipFile(excluded) as archive:
            names = archive.namelist()
            project = json.loads(archive.read("project.json"))
            manifest = json.loads(archive.read("manifest.json"))
        self.assertNotIn(CHAT_MEMBER, names)
        self.assertNotIn("chat", project)
        self.assertFalse(manifest["has_chat"])
        self.assertEqual(self._chat(excluded), [])

    def test_export_moves_a_legacy_project_chat_to_the_separate_member(self):
        legacy = os.path.join(self.directory.name, "legacy.webstudio")
        with zipfile.ZipFile(legacy, "w") as archive:
            archive.writestr("project.json", json.dumps({
                "actions": [], "variables": {},
                "webdriver_config": {}, "chat": CHAT,
            }))
            archive.writestr("manifest.json", json.dumps({
                "format": "webstudio-project", "version": 1,
            }))

        exported = os.path.join(self.directory.name, "exported.webstudio")
        export_bundle(legacy, exported, include_chat=True)
        with zipfile.ZipFile(exported) as archive:
            project = json.loads(archive.read("project.json"))
            chat = json.loads(archive.read(CHAT_MEMBER))
        self.assertNotIn("chat", project)
        self.assertEqual(chat, CHAT)
        self.assertEqual(self._chat(exported), CHAT)

    def test_import_can_drop_or_keep_the_chat(self):
        self.assertTrue(self._save())
        dropped = os.path.join(self.directory.name, "dropped.webstudio")
        library.import_project(
            self.path, dropped, include_chat=False)
        with zipfile.ZipFile(dropped) as archive:
            names = archive.namelist()
            project = json.loads(archive.read("project.json"))
        self.assertNotIn(CHAT_MEMBER, names)
        self.assertNotIn("chat", project)
        self.assertEqual(self._chat(dropped), [])

        kept = os.path.join(self.directory.name, "kept.webstudio")
        library.import_project(self.path, kept, include_chat=True)
        self.assertEqual(self._chat(kept), CHAT)

    def test_import_without_chat_keeps_file_and_folder_assets(self):
        source = Path(self.directory.name) / "data"
        source.mkdir()
        (source / "item.txt").write_text("asset", encoding="utf-8")
        self.assertTrue(save_app_state(
            self.path, [], {"folder": str(source)},
            DEFAULT_WEBDRIVER_CONFIG, chat=CHAT))

        dropped = os.path.join(self.directory.name, "dropped.webstudio")
        library.import_project(self.path, dropped, include_chat=False)
        loaded = load_app_state(
            dropped, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
        restored = loaded[1]["folder"]
        self.assertEqual(restored["item.txt"].text(), "asset")
        self.assertEqual(loaded[4], [])

    def test_import_normalizes_legacy_chat_and_can_still_drop_it(self):
        legacy = os.path.join(self.directory.name, "legacy.webstudio")
        with zipfile.ZipFile(legacy, "w") as archive:
            archive.writestr("project.json", json.dumps({
                "actions": [], "variables": {},
                "webdriver_config": {}, "chat": CHAT,
            }))
            archive.writestr("manifest.json", json.dumps({
                "format": "webstudio-project", "version": 1,
            }))

        kept = os.path.join(self.directory.name, "kept.webstudio")
        library.import_project(legacy, kept, include_chat=True)
        with zipfile.ZipFile(kept) as archive:
            project = json.loads(archive.read("project.json"))
            chat = json.loads(archive.read(CHAT_MEMBER))
        self.assertNotIn("chat", project)
        self.assertEqual(chat, CHAT)

        dropped = os.path.join(self.directory.name, "dropped.webstudio")
        library.import_project(legacy, dropped, include_chat=False)
        with zipfile.ZipFile(dropped) as archive:
            names = archive.namelist()
            project = json.loads(archive.read("project.json"))
        self.assertNotIn(CHAT_MEMBER, names)
        self.assertNotIn("chat", project)
        self.assertEqual(self._chat(dropped), [])

    def test_import_can_drop_chat_from_a_legacy_plain_json_file(self):
        legacy = os.path.join(self.directory.name, "plain.webstudio")
        Path(legacy).write_text(json.dumps({
            "actions": [], "variables": {}, "webdriver_config": {},
            "chat": CHAT,
        }), encoding="utf-8")
        dropped = os.path.join(self.directory.name, "dropped.webstudio")
        library.import_project(legacy, dropped, include_chat=False)
        data = json.loads(Path(dropped).read_text(encoding="utf-8"))
        self.assertNotIn("chat", data)
        self.assertEqual(self._chat(dropped), [])


if __name__ == "__main__":
    unittest.main()
