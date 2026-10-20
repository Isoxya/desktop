# -*- coding: utf-8 -*-
"""Platform helpers stay small, GTK-free and testable."""

import os
import unittest
from unittest import mock

from webstudio.platform import capabilities, process
from webstudio.platform.paths import downloads_dir


class PlatformTest(unittest.TestCase):
    def test_windows_reports_no_webkit(self):
        with mock.patch.object(capabilities, "IS_WINDOWS", True):
            self.assertFalse(capabilities.webkit_available())
            self.assertEqual(capabilities.browser_backend(), "none")

    def test_windows_process_uses_taskkill(self):
        with mock.patch.object(process, "IS_WINDOWS", True):
            self.assertIsNone(process.current_uid())
            self.assertFalse(process.owns_process_group())
            self.assertNotIn("start_new_session", process.popen_kwargs(
                start_new_session=True))
            self.assertNotIn("pass_fds", process.popen_kwargs(
                pass_fds=(3,)))

    def test_downloads_override_is_honoured(self):
        with mock.patch.dict(
                os.environ, {"WEBSTUDIO_DOWNLOADS_DIR": "~/MyDownloads"}):
            self.assertEqual(downloads_dir(),
                             os.path.abspath(os.path.expanduser(
                                 "~/MyDownloads")))


if __name__ == "__main__":
    unittest.main()
