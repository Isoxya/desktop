# -*- coding: utf-8 -*-
"""Repeated saves must not grow the project archive without bound."""

import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from isoxya.projects.core import archive as archive_module
from isoxya.projects.core import load_app_state, save_app_state
from isoxya.projects.core.chat_archive import CHAT_MEMBER
from isoxya.settings.defaults import DEFAULT_VARIABLES
from tests.support import DEFAULT_WEBDRIVER_CONFIG
from isoxya.variables import folder_from_path


def contents(chat):
    return [message["content"] for message in chat]


def long_chat(turns, marker=""):
    return [{"role": "tool" if index % 2 else "assistant",
             "content": f"{marker} message {index} " + "x" * 400}
            for index in range(turns)]


class ArchiveCompactionTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = os.path.join(self.directory.name, "project.isy")
        patcher = mock.patch.multiple(
            archive_module, COMPACT_MIN_BYTES=20_000, COMPACT_RATIO=0.25)
        patcher.start()
        self.addCleanup(patcher.stop)

    def save(self, chat, variables=None, actions=None):
        return save_app_state(
            self.path, actions or [], variables or {},
            DEFAULT_WEBDRIVER_CONFIG, chat=chat)

    def members(self):
        with zipfile.ZipFile(self.path) as archive:
            return archive.namelist()

    def load(self):
        return load_app_state(
            self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)

    def test_many_saves_keep_the_file_small(self):
        sizes = []
        for turn in range(60):
            self.assertTrue(self.save(long_chat(30, f"v{turn}")))
            sizes.append(os.path.getsize(self.path))
        live = os.path.getsize(self.path)
        # Without compaction 60 rewritten transcripts would pile up.
        self.assertLess(max(sizes), 150_000)
        self.assertLess(live, 150_000)
        names = self.members()
        self.assertLess(names.count(CHAT_MEMBER), 30)
        self.assertEqual(
            contents(self.load()[4]), contents(long_chat(30, "v59")))

    def test_compaction_leaves_one_copy_of_each_member(self):
        for turn in range(40):
            self.save(long_chat(30, f"v{turn}"))
        archive_module.COMPACT_MIN_BYTES = 0
        archive_module.COMPACT_RATIO = 0.0
        self.save(long_chat(30, "final"))
        names = self.members()
        self.assertEqual(names.count("project.json"), 1)
        self.assertEqual(names.count("manifest.json"), 1)
        self.assertEqual(names.count(CHAT_MEMBER), 1)
        self.assertEqual(
            contents(self.load()[4]), contents(long_chat(30, "final")))

    def test_file_members_survive_compaction_unchanged(self):
        source = Path(self.directory.name) / "assets"
        source.mkdir()
        (source / "item.txt").write_text("asset body", encoding="utf-8")
        (source / "other.bin").write_bytes(bytes(range(256)) * 40)
        variables = {"folder": folder_from_path(source)}
        self.save(long_chat(5, "first"), variables)
        loaded = self.load()
        variables = {"folder": loaded[1]["folder"]}
        for turn in range(40):
            self.save(long_chat(30, f"v{turn}"), variables)
        archive_module.COMPACT_MIN_BYTES = 0
        archive_module.COMPACT_RATIO = 0.0
        self.save(long_chat(30, "after"), variables)
        names = self.members()
        blobs = [name for name in names if name.startswith("files/")]
        self.assertEqual(len(blobs), 2)
        self.assertEqual(len(blobs), len(set(blobs)))
        restored = self.load()[1]["folder"]
        self.assertEqual(restored["item.txt"].text(), "asset body")
        self.assertEqual(restored["other.bin"].read_bytes(),
                         bytes(range(256)) * 40)

    def test_a_saved_project_still_loads_actions_and_chat(self):
        actions = [{"id": "a1", "name": "Wait", "seconds": 1,
                    "children": None}]
        for turn in range(40):
            self.save(long_chat(30, f"v{turn}"), actions=actions)
        loaded = self.load()
        self.assertEqual(loaded[0][0]["name"], "Wait")
        with zipfile.ZipFile(self.path) as archive:
            manifest = json.loads(archive.read("manifest.json"))
        self.assertTrue(manifest["has_chat"])


if __name__ == "__main__":
    unittest.main()
