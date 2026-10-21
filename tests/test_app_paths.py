# -*- coding: utf-8 -*-
"""XDG application paths."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests.support import REPO_ROOT
from webstudio.app import paths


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
            with patch.dict(os.environ, env, clear=False), \
                    patch.object(paths, "IS_WINDOWS", False):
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
                    "USERPROFILE": home,
                    "XDG_CONFIG_HOME": "",
                    "XDG_DATA_HOME": "",
                    "XDG_CACHE_HOME": "",
                    "XDG_STATE_HOME": "",
                    "XDG_RUNTIME_DIR": "",
            }, clear=False), patch.object(paths, "IS_WINDOWS", False):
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
                    "USERPROFILE": home,
                    "XDG_CONFIG_HOME": "relative/config",
                    "XDG_DATA_HOME": "relative/data",
                    "XDG_CACHE_HOME": "relative/cache",
                    "XDG_STATE_HOME": "relative/state",
                    "XDG_RUNTIME_DIR": "relative/run",
            }, clear=False), patch.object(paths, "IS_WINDOWS", False):
                self.assertEqual(
                    paths.config_home(), os.path.join(home, ".config"))
                self.assertEqual(
                    paths.data_home(), os.path.join(home, ".local", "share"))
                self.assertEqual(
                    paths.cache_home(), os.path.join(home, ".cache"))
                self.assertEqual(
                    paths.state_home(), os.path.join(home, ".local", "state"))
                self.assertEqual(paths.runtime_home(), paths.cache_home())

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
                "import sys\n"
                f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
                "import json\n"
                "from webstudio.app import paths as app_paths\n"
                "app_paths.IS_WINDOWS = False\n"
                "from webstudio.settings.defaults import APP_SETTINGS_PATH\n"
                "from webstudio.projects.library import DEFAULT_PROJECTS_DIR\n"
                "from webstudio.browser.profiles.paths import DATA_ROOT\n"
                "from webstudio.actions.runtime.vfs import VFS_ROOT\n"
                "from webstudio.actions.runtime.execution.report import "
                "REPORTS_DIR\n"
                "from webstudio.actions.runtime.execution.journal import "
                "JOURNAL_DIR\n"
                "print(json.dumps({"
                "'settings': APP_SETTINGS_PATH,"
                "'projects': DEFAULT_PROJECTS_DIR,"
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



if __name__ == "__main__":
    unittest.main()
