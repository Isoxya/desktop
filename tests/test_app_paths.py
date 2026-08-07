# -*- coding: utf-8 -*-
"""XDG application paths and the one-time migration from the old layout."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.support import REPO_ROOT
from webstudio.app import migration, paths


class XdgPathsTest(unittest.TestCase):
    def test_base_directories_follow_the_xdg_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "XDG_CONFIG_HOME": os.path.join(tmp, "config"),
                "XDG_DATA_HOME": os.path.join(tmp, "data"),
                "XDG_CACHE_HOME": os.path.join(tmp, "cache"),
                "XDG_STATE_HOME": os.path.join(tmp, "state"),
                "XDG_RUNTIME_DIR": os.path.join(tmp, "run"),
            }
            with patch.dict(os.environ, env, clear=False):
                self.assertEqual(
                    paths.app_config_dir(),
                    os.path.join(tmp, "config", "webstudio"))
                self.assertEqual(
                    paths.app_data_dir(),
                    os.path.join(tmp, "data", "webstudio"))
                self.assertEqual(
                    paths.app_cache_dir(),
                    os.path.join(tmp, "cache", "webstudio"))
                self.assertEqual(
                    paths.app_state_dir(),
                    os.path.join(tmp, "state", "webstudio"))
                self.assertEqual(
                    paths.app_runtime_dir(),
                    os.path.join(tmp, "run", "webstudio"))

    def test_empty_xdg_values_use_the_standard_fallbacks(self):
        with tempfile.TemporaryDirectory() as home:
            with patch.dict(os.environ, {
                    "HOME": home,
                    "XDG_CONFIG_HOME": "",
                    "XDG_DATA_HOME": "",
                    "XDG_CACHE_HOME": "",
                    "XDG_STATE_HOME": "",
                    "XDG_RUNTIME_DIR": "",
            }, clear=False):
                self.assertEqual(
                    paths.config_home(), os.path.join(home, ".config"))
                self.assertEqual(
                    paths.data_home(), os.path.join(home, ".local", "share"))
                self.assertEqual(
                    paths.cache_home(), os.path.join(home, ".cache"))
                self.assertEqual(
                    paths.state_home(), os.path.join(home, ".local", "state"))
                self.assertEqual(paths.runtime_home(), paths.cache_home())

    def test_relative_xdg_paths_are_ignored(self):
        with tempfile.TemporaryDirectory() as home:
            with patch.dict(os.environ, {
                    "HOME": home,
                    "XDG_CONFIG_HOME": "relative/config",
                    "XDG_DATA_HOME": "relative/data",
                    "XDG_CACHE_HOME": "relative/cache",
                    "XDG_STATE_HOME": "relative/state",
                    "XDG_RUNTIME_DIR": "relative/run",
            }, clear=False):
                self.assertEqual(
                    paths.config_home(), os.path.join(home, ".config"))
                self.assertEqual(
                    paths.data_home(), os.path.join(home, ".local", "share"))
                self.assertEqual(
                    paths.cache_home(), os.path.join(home, ".cache"))
                self.assertEqual(
                    paths.state_home(), os.path.join(home, ".local", "state"))
                self.assertEqual(paths.runtime_home(), paths.cache_home())

    def test_legacy_directory_is_the_old_literal_config_path(self):
        with tempfile.TemporaryDirectory() as home:
            with patch.dict(os.environ, {"HOME": home}, clear=False):
                self.assertEqual(
                    paths.legacy_config_dir(),
                    os.path.join(home, ".config", "webstudio"))

    def test_public_paths_module_reexports_the_helpers(self):
        from webstudio import paths as public_paths
        self.assertIs(public_paths.app_data_dir, paths.app_data_dir)
        self.assertIs(public_paths.legacy_config_dir, paths.legacy_config_dir)

    def test_modules_build_their_paths_at_import_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            environment = dict(os.environ)
            environment.update({
                "HOME": os.path.join(tmp, "home"),
                "XDG_CONFIG_HOME": os.path.join(tmp, "config"),
                "XDG_DATA_HOME": os.path.join(tmp, "data"),
                "XDG_CACHE_HOME": os.path.join(tmp, "cache"),
                "XDG_STATE_HOME": os.path.join(tmp, "state"),
                "XDG_RUNTIME_DIR": os.path.join(tmp, "run"),
                "PYTHONPATH": str(REPO_ROOT),
            })
            script = (
                "import json\n"
                "from webstudio.settings.defaults import APP_SETTINGS_PATH\n"
                "from webstudio.projects.library import DEFAULT_PROJECTS_DIR\n"
                "from webstudio.project.subflows import SUBFLOW_LIBRARY_DIR\n"
                "from webstudio.project.archive import ASSET_ROOT\n"
                "from webstudio.browser.profiles.paths import DATA_ROOT\n"
                "from webstudio.actions.runtime.vfs import VFS_ROOT\n"
                "from webstudio.actions.runtime.execution.report import "
                "REPORTS_DIR\n"
                "from webstudio.actions.runtime.execution.journal import "
                "JOURNAL_DIR\n"
                "print(json.dumps({"
                "'settings': APP_SETTINGS_PATH,"
                "'projects': DEFAULT_PROJECTS_DIR,"
                "'subflows': SUBFLOW_LIBRARY_DIR,"
                "'assets': ASSET_ROOT,"
                "'profiles': DATA_ROOT,"
                "'vfs': VFS_ROOT,"
                "'reports': REPORTS_DIR,"
                "'journals': JOURNAL_DIR"
                "}))\n"
            )
            result = subprocess.run(
                [sys.executable, "-c", script], cwd=REPO_ROOT,
                env=environment, capture_output=True, text=True, timeout=60)
            self.assertEqual(
                result.returncode, 0, result.stdout + result.stderr)
            locations = json.loads(result.stdout)

        self.assertEqual(
            locations["settings"],
            os.path.join(tmp, "config", "webstudio", "app_settings.json"))
        self.assertEqual(
            locations["projects"],
            os.path.join(tmp, "data", "webstudio", "projects"))
        self.assertEqual(
            locations["subflows"],
            os.path.join(tmp, "data", "webstudio", "subflows"))
        self.assertEqual(
            locations["assets"],
            os.path.join(tmp, "cache", "webstudio", "project_assets"))
        self.assertEqual(
            locations["profiles"],
            os.path.join(tmp, "data", "webstudio", "browser_profiles"))
        self.assertEqual(
            locations["vfs"],
            os.path.join(tmp, "run", "webstudio", "run_tmp"))
        self.assertEqual(
            locations["reports"],
            os.path.join(tmp, "state", "webstudio", "reports"))
        self.assertEqual(
            locations["journals"],
            os.path.join(tmp, "state", "webstudio", "journals"))


class LegacyMigrationTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = self.directory.name
        self.source = os.path.join(self.root, "legacy")
        self.config = os.path.join(self.root, "config")
        self.data = os.path.join(self.root, "data")
        self.state = os.path.join(self.root, "state")
        self.destinations = {
            "app_settings.json": os.path.join(
                self.config, "app_settings.json"),
            "projects": os.path.join(self.data, "projects"),
            "subflows": os.path.join(self.data, "subflows"),
            "profile_library": os.path.join(self.data, "profile_library"),
            "journals": os.path.join(self.state, "journals"),
            "reports": os.path.join(self.state, "reports"),
        }

    def write(self, relative, text="data"):
        path = os.path.join(self.source, relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        Path(path).write_text(text, encoding="utf-8")
        return path

    def test_durable_files_are_copied_and_recent_projects_are_rewritten(self):
        project = self.write("projects/demo.webstudio", "{}")
        self.write("projects/other.webstudio", "{}")
        self.write("subflows/shared.webstudio", "{}")
        self.write("profile_library/account.webstudio.wsp")
        self.write("journals/run.json", "{}")
        self.write("reports/run.json", "{}")
        self.write("browser_profiles/Default/cookies", "ignored")
        self.write("run_tmp/scratch", "ignored")
        self.write("app_settings.json", json.dumps({
            "recent_projects": [project],
            "ai_config": {"provider": "google"},
        }))

        migrated = migration.migrate_legacy_data(
            self.source, self.destinations)

        self.assertIn("projects", migrated)
        self.assertIn("app_settings.json", migrated)
        self.assertTrue(Path(project).is_file())
        self.assertTrue(Path(os.path.join(
            self.data, "projects", "demo.webstudio")).is_file())
        self.assertTrue(Path(os.path.join(
            self.data, "subflows", "shared.webstudio")).is_file())
        self.assertTrue(Path(os.path.join(
            self.data, "profile_library", "account.webstudio.wsp")).is_file())
        self.assertTrue(Path(os.path.join(
            self.state, "journals", "run.json")).is_file())
        self.assertTrue(Path(os.path.join(
            self.state, "reports", "run.json")).is_file())
        self.assertFalse(Path(os.path.join(
            self.data, "browser_profiles")).exists())
        self.assertFalse(Path(os.path.join(
            self.data, "run_tmp")).exists())

        settings = json.loads(Path(
            self.destinations["app_settings.json"]).read_text(
                encoding="utf-8"))
        self.assertEqual(
            settings["recent_projects"],
            [os.path.join(self.data, "projects", "demo.webstudio")])
        self.assertEqual(settings["ai_config"], {"provider": "google"})
        self.assertTrue(Path(os.path.join(
            self.config, migration.MIGRATION_MARKER)).is_file())

    def test_existing_newer_files_are_never_overwritten(self):
        self.write("projects/demo.webstudio", "old")
        existing = Path(os.path.join(self.data, "projects", "demo.webstudio"))
        existing.parent.mkdir(parents=True)
        existing.write_text("new", encoding="utf-8")

        migration.migrate_legacy_data(self.source, self.destinations)

        self.assertEqual(existing.read_text(encoding="utf-8"), "new")

    def test_migration_is_idempotent(self):
        self.write("projects/demo.webstudio", "{}")
        migration.migrate_legacy_data(self.source, self.destinations)
        Path(os.path.join(
            self.data, "projects", "demo.webstudio")).unlink()

        self.assertEqual(
            migration.migrate_legacy_data(self.source, self.destinations), [])
        self.assertFalse(Path(os.path.join(
            self.data, "projects", "demo.webstudio")).exists())

    def test_missing_legacy_tree_is_harmless(self):
        self.assertEqual(
            migration.migrate_legacy_data(self.source, self.destinations), [])
        self.assertTrue(Path(os.path.join(
            self.config, migration.MIGRATION_MARKER)).is_file())

if __name__ == "__main__":
    unittest.main()
