# -*- coding: utf-8 -*-
"""Reset Application to Defaults backs up, then deletes every app root."""

import os
import tempfile
import unittest
import zipfile
from unittest import mock

from webstudio.app import paths
from webstudio.app import reset
from webstudio.secrets import MemorySecretStore, set_secret_store


class ResetTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = self.temp.name
        self.homes = {
            "config_home": os.path.join(root, "config"),
            "data_home": os.path.join(root, "data"),
            "cache_home": os.path.join(root, "cache"),
            "state_home": os.path.join(root, "state"),
            "runtime_home": os.path.join(root, "runtime"),
        }
        for name, value in self.homes.items():
            patcher = mock.patch.object(paths, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.downloads = os.path.join(root, "Downloads")

    def _make_data(self):
        files = {
            os.path.join(
                paths.app_config_dir(), "app_settings.json"): "{}",
            os.path.join(
                paths.app_data_dir(), "subflows", "Add.webstudio"): "subflow",
            os.path.join(
                paths.app_data_dir(), "projects", "Demo.webstudio"): "project",
            os.path.join(
                paths.app_data_dir(), "browser_profiles", "Default",
                "cookie"): "cookie",
            os.path.join(
                paths.app_state_dir(), "journals", "run.json"): "{}",
            os.path.join(
                paths.app_cache_dir(), "browser_profiles", "Default",
                "cache"): "cache",
            os.path.join(
                paths.app_runtime_dir(), "run_tmp", "scratch"): "scratch",
        }
        for path, text in files.items():
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
        return files

    def test_reset_backs_up_durable_data_and_deletes_every_root(self):
        self._make_data()
        result = reset.reset_app_data(
            destination_dir=self.downloads, secrets=False)

        self.assertTrue(result.backup)
        self.assertTrue(os.path.isfile(result.backup))
        self.assertTrue(result.backup.startswith(self.downloads + os.sep))
        self.assertEqual(result.errors, [])

        for directory in (
                paths.app_data_dir(), paths.app_cache_dir(),
                paths.app_state_dir(), paths.app_runtime_dir()):
            self.assertFalse(os.path.exists(directory), directory)
        self.assertFalse(os.path.exists(paths.app_config_dir()))

        with zipfile.ZipFile(result.backup) as bundle:
            names = bundle.namelist()
        self.assertIn("config/app_settings.json", names)
        self.assertIn("data/subflows/Add.webstudio", names)
        self.assertIn("data/projects/Demo.webstudio", names)
        self.assertIn("data/browser_profiles/Default/cookie", names)
        self.assertIn("state/journals/run.json", names)
        # Cache and runtime are disposable, so they are deleted but not kept.
        self.assertNotIn("cache/browser_profiles/Default/cache", names)
        self.assertNotIn("runtime/run_tmp/scratch", names)

    def test_backup_failure_aborts_before_anything_is_deleted(self):
        self._make_data()
        blocker = os.path.join(self.temp.name, "not-a-folder")
        with open(blocker, "w", encoding="utf-8") as handle:
            handle.write("x")

        with self.assertRaises(OSError):
            reset.reset_app_data(destination_dir=blocker, secrets=False)

        self.assertTrue(os.path.isfile(os.path.join(
            paths.app_config_dir(), "app_settings.json")))
        self.assertTrue(os.path.isfile(os.path.join(
            paths.app_data_dir(), "subflows", "Add.webstudio")))

    def test_reset_clears_saved_secrets(self):
        store = MemorySecretStore({"api_key": "sk-live-value"})
        previous = set_secret_store(store)
        self.addCleanup(set_secret_store, previous)

        result = reset.reset_app_data(
            destination_dir=self.downloads, secrets=True)

        self.assertTrue(result.secrets_cleared)
        self.assertEqual(store.values, {})

    def test_downloads_dir_honours_the_xdg_setting(self):
        environ = {
            "HOME": "/home/alice",
            "XDG_DOWNLOAD_DIR": "$HOME/My Downloads",
        }
        self.assertEqual(
            reset.downloads_dir(environ), "/home/alice/My Downloads")

    def test_downloads_dir_falls_back_to_the_home_folder(self):
        environ = {"HOME": "/home/alice"}
        self.assertEqual(
            reset.downloads_dir(environ), "/home/alice/Downloads")

    def test_delete_refuses_a_path_outside_the_app(self):
        outside = os.path.join(self.temp.name, "other")
        os.makedirs(outside)
        removed, errors = reset.delete_app_data([("config", outside)])
        self.assertEqual(removed, [])
        self.assertEqual(len(errors), 1)
        self.assertTrue(os.path.isdir(outside))

    def test_reset_without_data_still_reports_no_backup(self):
        result = reset.reset_app_data(
            destination_dir=self.downloads, secrets=False)
        self.assertEqual(result.backup, "")
        self.assertEqual(result.removed, [])
        self.assertEqual(result.errors, [])


if __name__ == "__main__":
    unittest.main()
