# -*- coding: utf-8 -*-
"""Profile exchange uses profile-only ``.webstudio`` bundles."""

import json
import os
import tempfile
import unittest
import zipfile

from webstudio.browser import profiles
from webstudio.project import save_app_state
from webstudio.project.archive import ARCHIVE_FORMAT
from webstudio.settings.defaults import DEFAULT_WEBDRIVER_CONFIG


class ProfileBundleTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._old_data = profiles.DATA_ROOT
        self._old_library = profiles.LIBRARY_ROOT
        profiles.DATA_ROOT = os.path.join(self._tmp.name, "data")
        profiles.LIBRARY_ROOT = os.path.join(self._tmp.name, "library")
        os.makedirs(profiles.DATA_ROOT, exist_ok=True)
        os.makedirs(profiles.LIBRARY_ROOT, exist_ok=True)
        self.addCleanup(self._restore_roots)

    def _restore_roots(self):
        profiles.DATA_ROOT = self._old_data
        profiles.LIBRARY_ROOT = self._old_library

    def _make_profile(self, name="Shared", data="hello"):
        profiles.create_profile(name, profiles.BUILTIN_TOKEN)
        root = profiles.working_root(name, profiles.BUILTIN_TOKEN)
        with open(os.path.join(root, "cookie.txt"), "w",
                  encoding="utf-8") as handle:
            handle.write(data)
        return root

    def test_export_writes_a_profile_only_webstudio_bundle(self):
        self._make_profile()
        destination = os.path.join(self._tmp.name, "Shared.webstudio")
        result = profiles.export_to_bundle(
            "Shared", profiles.BUILTIN_TOKEN, destination)
        self.assertEqual(result, destination)
        self.assertTrue(zipfile.is_zipfile(destination))
        with zipfile.ZipFile(destination) as archive:
            names = archive.namelist()
            self.assertIn("manifest.json", names)
            self.assertIn("profile/Shared.webstudio.wsp", names)
            self.assertNotIn("project.json", names)
            self.assertFalse(
                any(name.startswith("subflows/") for name in names))
            self.assertEqual(
                len([name for name in names if name.startswith("profile/")]),
                1)
            manifest = json.loads(archive.read("manifest.json"))
        self.assertEqual(manifest["format"], ARCHIVE_FORMAT)
        self.assertEqual(manifest["kind"], "profile")
        self.assertIsNone(manifest["project"])
        self.assertEqual(manifest["subflows"], [])
        self.assertEqual(manifest["profile"], "Shared.webstudio.wsp")

    def test_import_restores_a_profile_from_a_webstudio_bundle(self):
        self._make_profile(data="saved cookie")
        destination = os.path.join(self._tmp.name, "Shared.webstudio")
        profiles.export_to_bundle(
            "Shared", profiles.BUILTIN_TOKEN, destination)
        profiles.delete_profile(profiles.BUILTIN_TOKEN, "Shared")
        self.assertFalse(
            os.path.exists(profiles.wsp_path("Shared", profiles.BUILTIN_TOKEN)))

        record = profiles.import_from_bundle(destination)
        self.assertEqual(record["name"], "Shared")
        self.assertEqual(record["token"], profiles.BUILTIN_TOKEN)
        restored = profiles.prepare_working_dir(
            "Shared", profiles.BUILTIN_TOKEN)
        with open(os.path.join(restored, "cookie.txt"),
                  encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "saved cookie")

    def test_import_rejects_a_project_bundle_without_a_profile(self):
        project = os.path.join(self._tmp.name, "project.webstudio")
        save_app_state(project, [], {}, DEFAULT_WEBDRIVER_CONFIG)
        with self.assertRaisesRegex(ValueError, "no browser profile"):
            profiles.import_from_bundle(project)

    def test_import_still_accepts_a_legacy_wsp_file(self):
        self._make_profile(name="Legacy")
        legacy = os.path.join(self._tmp.name, "Legacy.webstudio.wsp")
        profiles.export_to_file(
            "Legacy", profiles.BUILTIN_TOKEN, legacy)
        profiles.delete_profile(profiles.BUILTIN_TOKEN, "Legacy")
        record = profiles.import_from_bundle(legacy)
        self.assertEqual(record["name"], "Legacy")
        self.assertEqual(record["token"], profiles.BUILTIN_TOKEN)


if __name__ == "__main__":
    unittest.main()
