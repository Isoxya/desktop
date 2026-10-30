# -*- coding: utf-8 -*-
"""The Windows tray backend and its platform-selection hooks."""

import unittest
from types import SimpleNamespace
from unittest import mock

from webstudio.platform import notifications
from webstudio.platform.windows_tray import NOTIFYICONDATAW, WindowsTray
from webstudio.runs.notices import make_notice


class FakeShell:
    def __init__(self):
        self.calls = []

    def Shell_NotifyIconW(self, action, _pointer):
        self.calls.append(action)
        return True


class FakeApi:
    def __init__(self):
        self.shell32 = FakeShell()


class NotificationFlagsTest(unittest.TestCase):
    def test_windows_selects_the_tray_backend(self):
        with mock.patch.object(notifications, "IS_WINDOWS", True):
            self.assertTrue(notifications.native_notifications_available())
            self.assertTrue(notifications.notifications_available())
            self.assertTrue(notifications.background_available())
            self.assertEqual(notifications.background_mode(), "tray")
            self.assertTrue(
                notifications.background_preference_supported(True))

    def test_linux_keeps_the_portal_backend(self):
        with mock.patch.object(notifications, "IS_WINDOWS", False):
            self.assertFalse(notifications.native_notifications_available())
            self.assertTrue(notifications.notifications_available())
            self.assertEqual(notifications.background_mode(), "portal")


class NativeNotifierTest(unittest.TestCase):
    def test_the_backend_is_created_once_per_application(self):
        app = SimpleNamespace(
            activate=lambda: None, quit_completely=lambda: None,
            _dispatch_to_main_loop=lambda callback: None)
        fake = object()
        with mock.patch.object(
                notifications, "native_notifications_available",
                return_value=True), mock.patch(
                    "webstudio.platform.windows_tray.WindowsTray",
                    return_value=fake) as factory:
            self.assertIs(notifications.get_native_notifier(app), fake)
            self.assertIs(notifications.get_native_notifier(app), fake)
        factory.assert_called_once_with(
            on_open=app.activate, on_quit=app.quit_completely,
            dispatch=app._dispatch_to_main_loop)

    def test_non_windows_has_no_native_notifier(self):
        app = SimpleNamespace()
        with mock.patch.object(
                notifications, "native_notifications_available",
                return_value=False):
            self.assertIsNone(notifications.get_native_notifier(app))


class RunNotifierNativeTest(unittest.TestCase):
    def test_a_flow_notice_goes_through_the_tray(self):
        from webstudio.ui.run_notifier import RunNotifier

        class Registry:
            quiet = False

            def subscribe(self, _callback):
                pass

        app = SimpleNamespace(
            add_action=lambda _action: None,
            get_windows=lambda: [],
            activate=lambda: None,
            quit_completely=lambda: None,
        )
        notifier = RunNotifier(app, Registry())
        tray = SimpleNamespace(notify=mock.Mock(), withdraw=mock.Mock())
        notice = make_notice("flow-1", "Demo", "success", "Done")
        with mock.patch.object(
                notifications, "native_notifications_available",
                return_value=True), mock.patch.object(
                    notifications, "get_native_notifier",
                    return_value=tray):
            self.assertTrue(notifier._send(notice))
            notifier._withdraw(notice.key)
        tray.notify.assert_called_once_with(
            notice.key, notice.title, notice.body, urgent=False)
        tray.withdraw.assert_called_once_with(notice.key)

    def test_flow_buttons_become_tray_menu_actions(self):
        from webstudio.ui.run_notifier import RunNotifier

        class Registry:
            quiet = False

            def __init__(self):
                self.calls = []

            def subscribe(self, _callback):
                pass

            def recover(self, path, retry):
                self.calls.append(("recover", path, retry))

            def stop(self, path):
                self.calls.append(("stop", path))

        app = SimpleNamespace(
            add_action=lambda _action: None,
            get_windows=lambda: [],
            activate=lambda: None,
            quit_completely=lambda: None,
        )
        registry = Registry()
        notifier = RunNotifier(app, registry)
        tray = SimpleNamespace(notify=mock.Mock(return_value=True))
        notice = make_notice(
            "flow-1", "Demo", "attention", "Choose", "/p/demo.webstudio")
        with mock.patch.object(
                notifications, "native_notifications_available",
                return_value=True), mock.patch.object(
                    notifications, "get_native_notifier",
                    return_value=tray):
            self.assertTrue(notifier._send(notice))
        actions = tray.notify.call_args.kwargs["actions"]
        self.assertEqual([label for label, _callback in actions],
                         ["Retry", "Skip"])
        actions[0][1]()
        actions[1][1]()
        self.assertEqual(registry.calls, [
            ("recover", "/p/demo.webstudio", True),
            ("recover", "/p/demo.webstudio", False),
        ])


class BackgroundTrayTest(unittest.TestCase):
    def app(self):
        return SimpleNamespace(
            _background=False,
            _held=False,
            _main_window=None,
            _background_portal_enabled=lambda: False,
            hold=mock.Mock(),
            quit=mock.Mock(),
            _on_window_destroyed=mock.Mock(),
            _notify_background=mock.Mock(),
            _follow_runs_in_background=mock.Mock(),
        )

    def test_background_shows_the_tray_before_holding(self):
        try:
            from webstudio.main import WebStudioApp
        except Exception as exc:  # pragma: no cover - host GTK is broken.
            self.skipTest(f"GTK/Adwaita is not importable: {exc}")
        app = self.app()
        tray = SimpleNamespace(show=mock.Mock(return_value=True))
        with mock.patch(
                "webstudio.platform.notifications.get_native_notifier",
                return_value=tray):
            WebStudioApp._enter_background(app)
        tray.show.assert_called_once_with()
        app.hold.assert_called_once_with()
        self.assertTrue(app._background)
        self.assertTrue(app._held)
        app._notify_background.assert_called_once_with()
        app.quit.assert_not_called()

    def test_a_missing_tray_quits_instead_of_hiding_everything(self):
        try:
            from webstudio.main import WebStudioApp
        except Exception as exc:  # pragma: no cover - host GTK is broken.
            self.skipTest(f"GTK/Adwaita is not importable: {exc}")
        app = self.app()
        tray = SimpleNamespace(show=mock.Mock(return_value=False))
        with mock.patch(
                "webstudio.platform.notifications.get_native_notifier",
                return_value=tray):
            WebStudioApp._enter_background(app)
        app.quit.assert_called_once_with()
        app.hold.assert_not_called()
        self.assertFalse(app._background)

    def test_returning_to_a_window_withdraws_the_tray_notices(self):
        try:
            from webstudio.main import WebStudioApp
        except Exception as exc:  # pragma: no cover - host GTK is broken.
            self.skipTest(f"GTK/Adwaita is not importable: {exc}")
        app = self.app()
        app._background = True
        app._unfollow_runs = None
        app.withdraw_notification = mock.Mock()
        app.run_notifier = SimpleNamespace(withdraw_all=mock.Mock())
        tray = SimpleNamespace(hide=mock.Mock())
        with mock.patch(
                "webstudio.platform.notifications.get_native_notifier",
                return_value=tray):
            WebStudioApp._leave_background(app)
        app.run_notifier.withdraw_all.assert_called_once_with()
        app.withdraw_notification.assert_called_once_with("background")
        tray.hide.assert_called_once_with()
        self.assertFalse(app._background)


class TrayNotificationTest(unittest.TestCase):
    def tray(self):
        tray = WindowsTray()
        tray._api = FakeApi()
        tray._nid = NOTIFYICONDATAW()
        tray._icon_shown = True
        tray.start = lambda: True
        return tray

    def test_a_notification_uses_the_info_balloon(self):
        tray = self.tray()
        self.assertTrue(tray.notify("run", "Run finished", "All good"))
        self.assertEqual(tray._api.shell32.calls, [1])
        self.assertEqual(tray._nid.szInfoTitle, "Run finished")
        self.assertEqual(tray._nid.szInfo, "All good")
        self.assertEqual(tray._nid.uFlags, 0x10)
        self.assertEqual(tray._last_key, "run")

    def test_an_urgent_notification_uses_the_warning_icon(self):
        tray = self.tray()
        self.assertTrue(tray.notify("run", "Needs you", "Choose", urgent=True))
        self.assertEqual(tray._nid.dwInfoFlags, 2)

    def test_withdraw_only_clears_the_matching_notification(self):
        tray = self.tray()
        tray.notify("run", "Run", "Body")
        self.assertFalse(tray.withdraw("other"))
        self.assertTrue(tray.withdraw("run"))
        self.assertEqual(tray._nid.szInfo, "")
        self.assertIsNone(tray._last_key)

    def test_showing_the_icon_again_restores_its_flags(self):
        tray = self.tray()
        tray._icon_shown = False
        tray._icon = 77
        tray._nid.uFlags = 0x10
        self.assertTrue(tray.show())
        self.assertEqual(tray._nid.uFlags, 0x07)
        self.assertEqual(tray._nid.hIcon, 77)
        self.assertEqual(tray._nid.szTip, "WebStudio")

    def test_notice_actions_are_kept_for_the_menu(self):
        tray = self.tray()
        callback = mock.Mock()
        tray.notify("run", "Run", "Body", actions=[("Retry", callback)])
        self.assertEqual(tray._actions, [("Retry", callback)])
        self.assertTrue(tray.withdraw("run"))
        self.assertEqual(tray._actions, [])

    def test_a_menu_action_is_dispatched_by_id(self):
        tray = self.tray()
        callback = mock.Mock()
        tray._menu_actions = [("Retry", callback)]
        tray._dispatch = mock.Mock()
        tray._window_proc(
            None, 0x0111, 2000, 0)
        tray._dispatch.assert_called_once_with(callback)

    def test_a_taskbar_restart_re_adds_the_icon(self):
        tray = self.tray()
        tray._taskbar_created = 1234
        self.assertEqual(tray._window_proc(None, 1234, 0, 0), 0)
        self.assertEqual(tray._api.shell32.calls, [0])
        self.assertTrue(tray._icon_shown)

    def test_a_lost_icon_is_added_again_before_retrying(self):
        class FlakyShell(FakeShell):
            def __init__(self):
                super().__init__()
                self.results = [False, True, True]

            def Shell_NotifyIconW(self, action, pointer):
                self.calls.append(action)
                return self.results.pop(0)

        tray = self.tray()
        tray._api.shell32 = FlakyShell()
        self.assertTrue(tray.notify("run", "Run", "Body"))
        self.assertEqual(tray._api.shell32.calls, [1, 0, 1])


if __name__ == "__main__":
    unittest.main()
