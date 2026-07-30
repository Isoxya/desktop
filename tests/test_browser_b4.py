# -*- coding: utf-8 -*-
"""B4: approved upload sources and the backend-neutral upload helper."""

import os
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace

from webstudio.actions.registry import ACTION_SCHEMA
from webstudio.actions.runtime.vfs import cleanup_run, for_run
from webstudio.actions.web.interactions.upload_file import _approved_source


class FakeUploadContext:
    def __init__(self, vfs, state_file_path=None):
        self.vfs = vfs
        self.runtime_vars = {"file": "vfs:///upload.txt"}
        self.pw = SimpleNamespace(state_file_path=state_file_path)


class UploadSourceTest(unittest.TestCase):
    def test_upload_is_registered_as_a_browser_action(self):
        self.assertEqual(ACTION_SCHEMA["Upload_File"].group,
                         "Browser - Page Interactions")

    def test_download_actions_and_screenshot_regions_are_registered(self):
        for name in ("Wait_for_Download", "Save_Download"):
            self.assertEqual(
                ACTION_SCHEMA[name].group, "Browser - Extraction & Waits")
        regions = ACTION_SCHEMA["Take_Screenshot"].param("region")
        self.assertEqual(
            list(regions.options), ["Visible Viewport", "Full Page", "Element"])

    def test_builtin_profiles_use_distinct_data_and_cookie_stores(self):
        from webstudio.browser.profiles import paths
        from webstudio.browser.ui import session

        old = (paths.DATA_ROOT, paths.CACHE_ROOT, paths.LIBRARY_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            paths.DATA_ROOT = os.path.join(tmp, "data")
            paths.CACHE_ROOT = os.path.join(tmp, "cache")
            paths.LIBRARY_ROOT = os.path.join(tmp, "library")
            try:
                first = session.session_paths("First")
                second = session.session_paths("Second")
                self.assertNotEqual(first[0], second[0])
                self.assertNotEqual(first[1], second[1])
                self.assertNotEqual(first[2], second[2])
                self.assertEqual(first[2],
                                 os.path.join(first[0], "cookies.sqlite"))
                self.assertEqual(second[2],
                                 os.path.join(second[0], "cookies.sqlite"))
            finally:
                paths.DATA_ROOT, paths.CACHE_ROOT, paths.LIBRARY_ROOT = old

    def setUp(self):
        self.run_id = "test-b4-%s" % uuid.uuid4().hex
        self.vfs = for_run(self.run_id)
        self.ctx = FakeUploadContext(self.vfs)

    def tearDown(self):
        cleanup_run(self.run_id)

    def test_vfs_variable_is_resolved_to_a_real_path(self):
        self.vfs.write_text("vfs:///upload.txt", "hello")
        resolved = _approved_source(self.ctx, "@file")
        self.assertEqual(Path(resolved).read_text(encoding="utf-8"), "hello")
        self.assertEqual(os.path.dirname(resolved), self.vfs.root)

    def test_plain_relative_name_is_treated_as_a_run_path(self):
        self.vfs.write_text("vfs:///nested/upload.txt", "nested")
        self.ctx.runtime_vars["file"] = "nested/upload.txt"
        resolved = _approved_source(self.ctx, "@file")
        self.assertEqual(Path(resolved).read_text(encoding="utf-8"), "nested")

    def test_absolute_run_path_is_accepted(self):
        self.vfs.write_text("vfs:///upload.txt", "hello")
        real = self.vfs.local("vfs:///upload.txt")
        self.ctx.runtime_vars["file"] = real
        self.assertEqual(_approved_source(self.ctx, "@file"), real)

    def test_paths_outside_the_run_and_project_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "secret.txt"
            outside.write_text("secret", encoding="utf-8")
            self.ctx.runtime_vars["file"] = str(outside)
            with self.assertRaises(ValueError) as caught:
                _approved_source(self.ctx, "@file")
        self.assertIn("run or the current project's assets", str(caught.exception))

    def test_missing_vfs_file_fails_before_the_browser_runs(self):
        with self.assertRaises(FileNotFoundError):
            _approved_source(self.ctx, "@file")

    def test_empty_variable_is_rejected(self):
        self.ctx.runtime_vars["file"] = ""
        with self.assertRaises(ValueError) as caught:
            _approved_source(self.ctx, "@file")
        self.assertIn("needs a file path", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
