# -*- coding: utf-8 -*-
"""Profile snapshots skip an unchanged working tree."""

import os
import tempfile
import unittest
from unittest import mock

from webstudio.browser import profiles
from webstudio.browser.profiles import sync as sync_module


class ProfileSyncTest(unittest.TestCase):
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
        with sync_module._DIRTY_LOCK:
            sync_module._DIRTY.clear()
        with sync_module._FINGERPRINT_LOCK:
            sync_module._LAST_FINGERPRINTS.clear()

    def _restore_roots(self):
        profiles.DATA_ROOT = self._old_data
        profiles.LIBRARY_ROOT = self._old_library
        with sync_module._DIRTY_LOCK:
            sync_module._DIRTY.clear()
        with sync_module._FINGERPRINT_LOCK:
            sync_module._LAST_FINGERPRINTS.clear()

    def _make_profile(self, name="Shared", data="hello"):
        profiles.create_profile(name, profiles.BUILTIN_TOKEN)
        root = profiles.working_root(name, profiles.BUILTIN_TOKEN)
        with open(os.path.join(root, "cookie.txt"), "w",
                  encoding="utf-8") as handle:
            handle.write(data)
        return root

    def test_unchanged_profile_is_not_rezipped(self):
        self._make_profile()
        with mock.patch.object(
                sync_module, "zip_working_dir",
                wraps=sync_module.zip_working_dir) as zipped:
            self.assertTrue(sync_module._sync_one(
                "Shared", profiles.BUILTIN_TOKEN))
            self.assertEqual(zipped.call_count, 1)
            self.assertTrue(sync_module._sync_one(
                "Shared", profiles.BUILTIN_TOKEN))
            self.assertEqual(zipped.call_count, 1)

    def test_a_changed_profile_is_rezipped(self):
        root = self._make_profile()
        with mock.patch.object(
                sync_module, "zip_working_dir",
                wraps=sync_module.zip_working_dir) as zipped:
            self.assertTrue(sync_module._sync_one(
                "Shared", profiles.BUILTIN_TOKEN))
            with open(os.path.join(root, "cookie.txt"), "w",
                      encoding="utf-8") as handle:
                handle.write("changed")
            self.assertTrue(sync_module._sync_one(
                "Shared", profiles.BUILTIN_TOKEN))
            self.assertEqual(zipped.call_count, 2)

    def test_cache_files_do_not_force_a_rezip(self):
        root = self._make_profile()
        cache = os.path.join(root, "Cache")
        os.makedirs(cache, exist_ok=True)
        with open(os.path.join(cache, "data"), "w", encoding="utf-8") as handle:
            handle.write("cache")
        with mock.patch.object(
                sync_module, "zip_working_dir",
                wraps=sync_module.zip_working_dir) as zipped:
            self.assertTrue(sync_module._sync_one(
                "Shared", profiles.BUILTIN_TOKEN))
            with open(os.path.join(cache, "data"), "w",
                      encoding="utf-8") as handle:
                handle.write("new cache")
            self.assertTrue(sync_module._sync_one(
                "Shared", profiles.BUILTIN_TOKEN))
            self.assertEqual(zipped.call_count, 1)

    def test_forgetting_a_profile_drops_its_fingerprint(self):
        root = self._make_profile()
        self.assertTrue(sync_module._sync_one(
            "Shared", profiles.BUILTIN_TOKEN))
        key = (os.path.abspath(root), profiles.BUILTIN_TOKEN)
        with sync_module._FINGERPRINT_LOCK:
            self.assertIn(key, sync_module._LAST_FINGERPRINTS)
        profiles.forget_profile("Shared", profiles.BUILTIN_TOKEN)
        with sync_module._FINGERPRINT_LOCK:
            self.assertNotIn(key, sync_module._LAST_FINGERPRINTS)


if __name__ == "__main__":
    unittest.main()
