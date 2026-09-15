# -*- coding: utf-8 -*-
"""The permanent, never-saved Incognito browser profile."""

import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests.support import PACKAGE_ROOT
from webstudio.browser import profiles
from webstudio.browser.profiles import library as library_module
from webstudio.browser.profiles import paths as profile_paths
from webstudio.browser.profiles import sync as sync_module


class IncognitoProfileTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._old_data = profiles.DATA_ROOT
        self._old_cache = profiles.CACHE_ROOT
        self._old_library = profiles.LIBRARY_ROOT
        profiles.DATA_ROOT = os.path.join(self._tmp.name, "data")
        profiles.CACHE_ROOT = os.path.join(self._tmp.name, "cache")
        profiles.LIBRARY_ROOT = os.path.join(self._tmp.name, "library")
        os.makedirs(profiles.DATA_ROOT, exist_ok=True)
        os.makedirs(profiles.CACHE_ROOT, exist_ok=True)
        os.makedirs(profiles.LIBRARY_ROOT, exist_ok=True)
        profiles.reset_incognito()
        with sync_module._DIRTY_LOCK:
            sync_module._DIRTY.clear()
        with sync_module._FINGERPRINT_LOCK:
            sync_module._LAST_FINGERPRINTS.clear()
        self.addCleanup(self._restore)

    def _restore(self):
        profiles.cleanup_incognito()
        profiles.DATA_ROOT = self._old_data
        profiles.CACHE_ROOT = self._old_cache
        profiles.LIBRARY_ROOT = self._old_library
        with sync_module._DIRTY_LOCK:
            sync_module._DIRTY.clear()
        with sync_module._FINGERPRINT_LOCK:
            sync_module._LAST_FINGERPRINTS.clear()

    def test_incognito_is_always_a_choice_but_never_an_archive(self):
        self.assertEqual(profiles.list_library_profiles(), [])
        choices = profiles.list_profile_choices()
        self.assertEqual([record["name"] for record in choices],
                         [profiles.INCOGNITO_PROFILE])
        self.assertTrue(choices[0]["ephemeral"])

    def test_choices_order_incognito_then_default_then_imported(self):
        profiles.create_profile("Default", profiles.BUILTIN_TOKEN)
        profiles.create_profile("Seller", profiles.BUILTIN_TOKEN)
        names = [record["name"] for record in profiles.list_profile_choices()]
        self.assertEqual(names, ["Incognito", "Default", "Seller"])

    def test_incognito_survives_a_broken_profile_library(self):
        with mock.patch.object(
                library_module, "list_library_profiles",
                side_effect=OSError("library unavailable")):
            choices = profiles.list_profile_choices()
        self.assertEqual([record["name"] for record in choices],
                         [profiles.INCOGNITO_PROFILE])
        self.assertTrue(choices[0]["ephemeral"])

    def test_incognito_uses_a_throwaway_directory_and_is_never_archived(self):
        data_dir, cache_dir = profiles.profile_dirs(profiles.INCOGNITO_PROFILE)
        self.assertFalse(data_dir.startswith(profiles.DATA_ROOT))
        self.assertFalse(cache_dir.startswith(profiles.CACHE_ROOT))
        root = profiles.prepare_working_dir(profiles.INCOGNITO_PROFILE)
        self.assertTrue(os.path.isdir(root))
        self.assertEqual(profiles.wsp_path(profiles.INCOGNITO_PROFILE), "")
        with open(os.path.join(root, "cookie.txt"), "w",
                  encoding="utf-8") as handle:
            handle.write("temporary")
        profiles.mark_dirty(profiles.INCOGNITO_PROFILE)
        profiles.sync_dirty_profiles(include_builtin_sessions=True)
        self.assertEqual(os.listdir(profiles.LIBRARY_ROOT), [])
        self.assertFalse(os.path.exists(os.path.join(
            profiles.LIBRARY_ROOT,
            profiles.wsp_filename(profiles.INCOGNITO_PROFILE))))

    def test_reset_discards_the_directory_and_cached_session(self):
        data_dir, _cache_dir = profiles.profile_dirs(
            profiles.INCOGNITO_PROFILE)
        with open(os.path.join(data_dir, "cookie.txt"), "w",
                  encoding="utf-8") as handle:
            handle.write("temporary")
        fake_session = object()
        with profile_paths._LOCK:
            profile_paths._SESSIONS[
                (profiles.INCOGNITO_PROFILE, data_dir)] = fake_session
            # A project may spell the reserved name differently.
            profile_paths._SESSIONS[
                ("incognito", data_dir)] = fake_session
        profiles.reset_incognito()
        self.assertFalse(os.path.exists(data_dir))
        with profile_paths._LOCK:
            self.assertNotIn(
                (profiles.INCOGNITO_PROFILE, data_dir),
                profile_paths._SESSIONS)
            self.assertNotIn(
                ("incognito", data_dir), profile_paths._SESSIONS)
        new_dir, _new_cache = profiles.profile_dirs(
            profiles.INCOGNITO_PROFILE)
        self.assertNotEqual(new_dir, data_dir)
        self.assertFalse(os.path.exists(os.path.join(new_dir, "cookie.txt")))

    def test_cleanup_removes_a_root_recreated_after_reset(self):
        data_dir, _cache_dir = profiles.profile_dirs("Incognito")
        root = os.path.dirname(data_dir)
        profiles.reset_incognito()
        self.assertFalse(os.path.exists(root))
        # A live WebKit view can recreate its old directory after the reset.
        os.makedirs(data_dir)
        profiles.cleanup_incognito()
        self.assertFalse(os.path.exists(root))

    def test_clear_resets_incognito_instead_of_erroring(self):
        data_dir, _cache_dir = profiles.profile_dirs(
            profiles.INCOGNITO_PROFILE)
        with open(os.path.join(data_dir, "cookie.txt"), "w",
                  encoding="utf-8") as handle:
            handle.write("temporary")
        self.assertTrue(profiles.clear_profile_data(
            profiles.INCOGNITO_PROFILE, profiles.BUILTIN_TOKEN))
        self.assertFalse(os.path.exists(data_dir))

    def test_reserved_operations_are_refused(self):
        name = profiles.INCOGNITO_PROFILE
        with self.assertRaises(ValueError):
            profiles.create_profile(name)
        with self.assertRaises(ValueError):
            profiles.rename_profile(profiles.BUILTIN_TOKEN, name, "Other")
        with self.assertRaises(ValueError):
            profiles.rename_profile(
                profiles.BUILTIN_TOKEN, "Seller", name)
        with self.assertRaises(ValueError):
            profiles.duplicate_profile(
                profiles.BUILTIN_TOKEN, name, "Other")
        with self.assertRaises(ValueError):
            profiles.duplicate_profile(
                profiles.BUILTIN_TOKEN, "Seller", name)
        with self.assertRaises(ValueError):
            profiles.delete_profile(profiles.BUILTIN_TOKEN, name)
        with self.assertRaises(ValueError):
            profiles.export_to_file(
                name, profiles.BUILTIN_TOKEN,
                os.path.join(self._tmp.name, "incognito.wsp"))
        with self.assertRaises(ValueError):
            profiles.export_to_bundle(
                name, profiles.BUILTIN_TOKEN,
                os.path.join(self._tmp.name, "incognito.webstudio"))

    def test_incognito_archive_cannot_be_imported(self):
        profiles.create_profile("Seller", profiles.BUILTIN_TOKEN)
        source = profiles.wsp_path("Seller", profiles.BUILTIN_TOKEN)
        destination = os.path.join(
            self._tmp.name, "Incognito.webstudio.wsp")
        shutil.copy2(source, destination)
        with self.assertRaises(ValueError):
            profiles.import_from_file(destination)

    def test_a_legacy_incognito_archive_is_hidden_from_choices(self):
        profiles.create_profile("Seller", profiles.BUILTIN_TOKEN)
        source = profiles.wsp_path("Seller", profiles.BUILTIN_TOKEN)
        legacy = os.path.join(
            profiles.LIBRARY_ROOT, "Incognito.webstudio.wsp")
        shutil.copy2(source, legacy)

        # The low-level library still records the real archive ...
        self.assertIn("Incognito",
                      [record["name"]
                       for record in profiles.list_library_profiles()])
        # ... but the selector offers exactly one Incognito: the temporary
        # built-in profile, never the stale archive.
        choices = profiles.list_profile_choices()
        incognito = [record for record in choices
                     if profiles.is_incognito(record["name"])]
        self.assertEqual(len(incognito), 1)
        self.assertTrue(incognito[0]["ephemeral"])
        self.assertEqual(profiles.wsp_path("Incognito"), "")

    def test_selection_keeps_default_and_offers_incognito(self):
        from webstudio.browser.selection import profile_names
        self.assertEqual(
            profile_names(profiles.BUILTIN_TOKEN),
            ["Incognito", "Default"])


class IncognitoLifecycleHooksTest(unittest.TestCase):
    """The reset is wired into every place that starts or ends a run."""

    def _method_source(self, relative, method):
        source = (PACKAGE_ROOT / relative).read_text(encoding="utf-8")
        start = source.index(f"def {method}")
        rest = source[start + len(method):]
        next_def = rest.find("\n    def ")
        return rest if next_def < 0 else rest[:next_def]

    def test_editor_resets_at_run_start_and_run_end(self):
        self.assertIn(
            "_reset_incognito_profile",
            self._method_source("ui/shell/runner.py", "_begin_new_run"))
        self.assertIn(
            "_reset_incognito_profile",
            self._method_source("ui/shell/runner.py", "_exit_run_mode"))

    def test_headless_resets_at_run_start_and_run_end(self):
        self.assertIn(
            "_reset_incognito_session",
            self._method_source("browser/headless.py", "start"))
        self.assertIn(
            "reset_incognito",
            self._method_source("browser/headless.py", "stop"))

    def test_project_manager_closes_headless_tabs_at_run_end(self):
        self.assertIn(
            "reset_incognito_session",
            self._method_source("projects/ui/run_view.py", "_teardown_run"))

    def test_closing_the_editor_ends_the_incognito_session(self):
        self.assertIn(
            "cleanup_incognito",
            self._method_source("main.py", "_on_window_destroyed"))

    def test_cli_configures_the_profile_before_starting_and_resets(self):
        source = (PACKAGE_ROOT / "cli.py").read_text(encoding="utf-8")
        self.assertLess(
            source.index("window.webdriver_config = config"),
            source.index("window.start()"))
        self.assertIn("window.reset_incognito_session()", source)


if __name__ == "__main__":
    unittest.main()
