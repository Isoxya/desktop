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


class IncognitoCase(unittest.TestCase):
    """A temporary profile library for each test."""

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


class IncognitoProfileTest(IncognitoCase):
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
            self._method_source("runs/session.py", "teardown"))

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


class ScopedIncognitoTest(IncognitoCase):
    """A run can have an Incognito session of its own."""

    def test_a_scoped_name_is_still_incognito(self):
        scoped = profiles.scoped_incognito("run1")
        self.assertEqual(scoped, "Incognito:run1")
        self.assertTrue(profiles.is_incognito(scoped))
        self.assertTrue(profiles.is_incognito("incognito:RUN1"))
        self.assertEqual(profiles.incognito_scope(scoped), "run1")
        self.assertEqual(profiles.incognito_scope("Incognito"), "")
        self.assertEqual(profiles.incognito_scope("Work"), "")
        self.assertEqual(profiles.scoped_incognito(""), "Incognito")
        self.assertFalse(profiles.is_incognito("Incognitos"))

    def test_every_scope_has_its_own_throwaway_directory(self):
        shared = profiles.profile_dirs(profiles.INCOGNITO_PROFILE)[0]
        first = profiles.profile_dirs(profiles.scoped_incognito("a"))[0]
        second = profiles.profile_dirs(profiles.scoped_incognito("b"))[0]
        self.assertEqual(len({shared, first, second}), 3)
        for path in (shared, first, second):
            self.assertTrue(os.path.isdir(path))
            self.assertFalse(path.startswith(profiles.DATA_ROOT))
        self.assertEqual(
            profiles.profile_dirs(profiles.scoped_incognito("a"))[0], first)

    def test_working_copies_are_per_scope_and_never_archived(self):
        one = profiles.prepare_working_dir(profiles.scoped_incognito("a"))
        two = profiles.prepare_working_dir(profiles.scoped_incognito("b"))
        self.assertNotEqual(one, two)
        self.assertEqual(profiles.wsp_path(profiles.scoped_incognito("a")), "")

    def test_resetting_one_run_does_not_wipe_another(self):
        first = profiles.prepare_working_dir(profiles.scoped_incognito("a"))
        second = profiles.prepare_working_dir(profiles.scoped_incognito("b"))
        shared = profiles.prepare_working_dir(profiles.INCOGNITO_PROFILE)
        for root in (first, second, shared):
            with open(os.path.join(root, "cookie"), "w",
                      encoding="utf-8") as handle:
                handle.write("mine")
        profiles.reset_incognito("a")
        self.assertFalse(os.path.exists(first))
        self.assertTrue(os.path.exists(os.path.join(second, "cookie")))
        self.assertTrue(os.path.exists(os.path.join(shared, "cookie")))
        profiles.reset_incognito()
        self.assertFalse(os.path.exists(shared))
        self.assertTrue(os.path.exists(os.path.join(second, "cookie")))

    def test_a_reset_starts_that_scope_afresh(self):
        before = profiles.profile_dirs(profiles.scoped_incognito("a"))[0]
        profiles.reset_incognito("a")
        after = profiles.profile_dirs(profiles.scoped_incognito("a"))[0]
        self.assertNotEqual(before, after)

    def test_forgetting_one_scope_keeps_the_others_sessions(self):
        keys = {}
        for scope in ("a", "b", ""):
            name = profiles.scoped_incognito(scope)
            key = (name, profiles.profile_dirs(name)[0])
            keys[scope] = key
            profile_paths._SESSIONS[key] = object()
        self.addCleanup(lambda: [profile_paths._SESSIONS.pop(k, None)
                                 for k in keys.values()])
        profiles.forget_profile(profiles.scoped_incognito("a"))
        self.assertNotIn(keys["a"], profile_paths._SESSIONS)
        self.assertIn(keys["b"], profile_paths._SESSIONS)
        self.assertIn(keys[""], profile_paths._SESSIONS)

    def test_clearing_a_scoped_profile_resets_only_that_session(self):
        first = profiles.prepare_working_dir(profiles.scoped_incognito("a"))
        shared = profiles.prepare_working_dir(profiles.INCOGNITO_PROFILE)
        profiles.clear_profile_data(profiles.scoped_incognito("a"))
        self.assertFalse(os.path.exists(first))
        self.assertTrue(os.path.isdir(shared))

    def test_cleanup_removes_every_scope(self):
        roots = [profiles.incognito_root(scope=s) for s in ("", "a", "b")]
        profiles.cleanup_incognito()
        self.assertFalse(any(os.path.exists(r) for r in roots))

    def test_a_live_scope_is_not_swept_as_stale(self):
        roots = [profiles.incognito_root(scope=s) for s in ("a", "b")]
        profiles.cleanup_stale_incognito_roots()
        self.assertTrue(all(os.path.isdir(r) for r in roots))

    def test_scoped_names_are_never_listed_as_profiles(self):
        profiles.profile_dirs(profiles.scoped_incognito("a"))
        names = [r["name"] for r in profiles.list_profile_choices()]
        self.assertEqual(names, [profiles.INCOGNITO_PROFILE])
        self.assertEqual(profiles.list_library_profiles(), [])


class HeadlessScopeTest(unittest.TestCase):
    """The hidden browser uses its own Incognito session when given a scope."""

    def window(self, scope="", profile="Incognito"):
        from types import SimpleNamespace
        from webstudio.browser.headless import HeadlessWindow

        fake = SimpleNamespace(
            incognito_scope=scope,
            webdriver_config={"builtin_profile": profile},
            _profile_name="Default")
        fake.scoped_profile_name = (
            lambda name: HeadlessWindow.scoped_profile_name(fake, name))
        fake.selected_profile_name = (
            lambda: HeadlessWindow.selected_profile_name(fake))
        return fake

    def test_incognito_becomes_the_runs_own(self):
        window = self.window("run42")
        self.assertEqual(window.selected_profile_name(), "Incognito:run42")

    def test_a_request_from_an_action_gets_the_runs_session_too(self):
        window = self.window("run42", profile="Work")
        self.assertEqual(
            window.scoped_profile_name("incognito"), "Incognito:run42")

    def test_named_profiles_are_never_scoped(self):
        window = self.window("run42", profile="Work")
        self.assertEqual(window.selected_profile_name(), "Work")
        self.assertEqual(window.scoped_profile_name("Default"), "Default")

    def test_without_a_scope_the_shared_session_is_used(self):
        window = self.window("")
        self.assertEqual(window.selected_profile_name(), "Incognito")

    def test_an_already_scoped_name_is_left_alone(self):
        window = self.window("run42")
        self.assertEqual(
            window.scoped_profile_name("Incognito:other"), "Incognito:other")

    def test_a_session_gives_its_run_id_as_the_scope(self):
        from tests.test_run_session import FakeHeadless, make

        run = make()
        headless = run.prepare()
        self.assertEqual(headless.incognito_scope, run.run_id)
        self.assertIsInstance(headless, FakeHeadless)


if __name__ == "__main__":
    unittest.main()
