# -*- coding: utf-8 -*-
"""Platform helpers stay small, GTK-free and testable."""

import os
import unittest
from unittest import mock

from webstudio.platform import capabilities, notifications, paths, process, shell
from webstudio.platform.paths import downloads_dir, normalize_user_path


class PlatformTest(unittest.TestCase):
    def test_windows_reports_no_webkit(self):
        with mock.patch.object(capabilities, "IS_WINDOWS", True), \
                mock.patch.object(
                    capabilities, "cef2gtk_available", return_value=False), \
                mock.patch.object(
                    capabilities, "webview2_available", return_value=False):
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

    def test_windows_stop_taskkills_the_process_tree(self):
        proc = mock.Mock(pid=4242)
        with mock.patch.object(process, "IS_WINDOWS", True):
            with mock.patch.object(
                    process.subprocess, "call", return_value=0) as call:
                process.stop_process(proc)
            self.assertEqual(
                call.call_args.args[0],
                ["taskkill", "/PID", "4242", "/T"])
            proc.terminate.assert_not_called()
            with mock.patch.object(
                    process.subprocess, "call", return_value=0) as call:
                process.stop_process(proc, force=True)
            self.assertEqual(
                call.call_args.args[0],
                ["taskkill", "/PID", "4242", "/T", "/F"])

    def test_windows_stop_falls_back_when_taskkill_fails(self):
        proc = mock.Mock(pid=4242)
        with mock.patch.object(process, "IS_WINDOWS", True):
            with mock.patch.object(
                    process.subprocess, "call", return_value=1):
                process.stop_process(proc)
        proc.terminate.assert_called_once_with()

    def test_windows_process_alive_uses_tasklist(self):
        alive = mock.Mock(
            returncode=0,
            stdout='"python.exe","4242","Console","1","10,000 K"\n')
        dead = mock.Mock(
            returncode=0,
            stdout="INFO: No tasks are running which match the specified "
                   "criteria.\n")
        with mock.patch.object(process, "IS_WINDOWS", True):
            with mock.patch.object(
                    process.subprocess, "run", return_value=alive) as run:
                self.assertTrue(process.process_alive(4242))
            command = run.call_args.args[0]
            self.assertEqual(command[0], "tasklist")
            self.assertIn("PID eq 4242", command)
            self.assertNotIn("kill", command)
            with mock.patch.object(
                    process.subprocess, "run", return_value=dead):
                self.assertFalse(process.process_alive(4242))

    def test_windows_process_alive_fails_safe(self):
        with mock.patch.object(process, "IS_WINDOWS", True):
            with mock.patch.object(
                    process.subprocess, "run", side_effect=OSError):
                self.assertTrue(process.process_alive(4242))

    def test_posix_command_line_splitting(self):
        with mock.patch.object(shell, "IS_WINDOWS", False):
            self.assertEqual(
                shell.split_command('echo "two words"'),
                ["echo", "two words"])

    @unittest.skipUnless(os.name == "nt", "Windows command-line semantics")
    def test_windows_command_line_splitting(self):
        self.assertEqual(
            shell.split_command(
                r'"C:\Program Files\WebStudio\app.exe" --flag "a b"'),
            [r"C:\Program Files\WebStudio\app.exe", "--flag", "a b"])
        # Single quotes are ordinary characters to CommandLineToArgvW.
        self.assertEqual(
            shell.split_command("echo 'one two'"),
            ["echo", "'one", "two'"])

    def test_windows_uses_the_tray_notification_backend(self):
        with mock.patch.object(notifications, "IS_WINDOWS", True):
            self.assertTrue(notifications.native_notifications_available())
            self.assertTrue(notifications.notifications_available())
            self.assertTrue(notifications.background_available())
            self.assertEqual(notifications.background_mode(), "tray")
            self.assertTrue(
                notifications.background_preference_supported(True))
            self.assertFalse(
                notifications.background_preference_supported(False))

    def test_linux_uses_the_background_portal(self):
        with mock.patch.object(notifications, "IS_WINDOWS", False):
            self.assertFalse(notifications.native_notifications_available())
            self.assertTrue(notifications.notifications_available())
            self.assertTrue(notifications.background_available())
            self.assertEqual(notifications.background_mode(), "portal")
            self.assertTrue(
                notifications.background_preference_supported(True))
            self.assertFalse(
                notifications.background_preference_supported(False))

    def test_palette_windows_paths_use_forward_slashes(self):
        with mock.patch.object(paths, "IS_WINDOWS", True):
            self.assertEqual(
                normalize_user_path("c/users/alice/Desktop"),
                "C:\\users\\alice\\Desktop")
            self.assertEqual(
                normalize_user_path("C:/Users/alice/Desktop"),
                "C:\\Users\\alice\\Desktop")
            self.assertEqual(
                normalize_user_path("Documents/report.csv"),
                "Documents/report.csv")
            self.assertEqual(
                normalize_user_path("/Documents/report.csv"),
                "/Documents/report.csv")
        with mock.patch.object(paths, "IS_WINDOWS", False):
            self.assertEqual(
                normalize_user_path("c/users/alice"), "c/users/alice")

    @unittest.skipUnless(os.name == "nt", "Windows drive path")
    def test_palette_windows_path_reaches_the_home_directory(self):
        from webstudio.actions import registry  # noqa: F401
        from webstudio.actions.runtime.vfs import home_path
        from webstudio.actions.scripting.run_shell_command import (
            _working_directory,
        )

        home = os.path.realpath(os.path.expanduser("~"))
        drive, tail = os.path.splitdrive(home)
        if not drive or drive.startswith("\\\\"):
            self.skipTest("home is not on a drive-letter path")
        parts = [part for part in tail.replace("/", "\\").split("\\") if part]
        written = "/".join([drive.rstrip(":"), *parts, "Desktop"])
        expected = os.path.join(home, "Desktop")
        self.assertEqual(home_path(written), expected)

        class Context:
            @staticmethod
            def resolve_path(value):
                return value

        self.assertEqual(_working_directory(Context(), written), expected)

    def test_downloads_override_is_honoured(self):
        with mock.patch.dict(
                os.environ, {"WEBSTUDIO_DOWNLOADS_DIR": "~/MyDownloads"}):
            self.assertEqual(downloads_dir(),
                             os.path.abspath(os.path.expanduser(
                                 "~/MyDownloads")))


if __name__ == "__main__":
    unittest.main()
