# -*- coding: utf-8 -*-
"""The editor's CEF tab branch creates the GTK host, not a label."""

import sys
import unittest
from unittest import mock

from tests.support import require_gtk


@require_gtk
@unittest.skipUnless(sys.platform == "win32", "Win32 CEF tab test")
class Cef2GtkTabsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw

        Adw.init()
        cls.app = Adw.Application(
            application_id="com.github.allaeddineomc.WebStudio.TabsTest")
        cls.app.register(None)

    def test_cef2gtk_tab_uses_the_host_and_loads_the_url(self):
        from gi.repository import Adw, GObject, Gtk

        from webstudio.browser import backends
        from webstudio.browser.ui.tabs import BrowserTabsMixin

        class FakeSettings:
            def set_enable_developer_extras(self, enabled):
                self.enabled = enabled

        class FakeHost(Gtk.Box):
            __gsignals__ = {
                "load-changed": (
                    GObject.SignalFlags.RUN_FIRST, None, (int,)),
                "new-window-requested": (
                    GObject.SignalFlags.RUN_FIRST, None, (str,)),
                "process-failed": (
                    GObject.SignalFlags.RUN_FIRST, None, (int,)),
                "permission-requested": (
                    GObject.SignalFlags.RUN_FIRST, None, (str, int)),
            }
            uri = GObject.Property(type=str, default="")
            title = GObject.Property(type=str, default="")

            def __init__(self, profile_name=None, **kwargs):
                super().__init__(**kwargs)
                self.profile_name = profile_name
                self._settings = FakeSettings()
                self.navigated = []

            def get_settings(self):
                return self._settings

            def load_uri(self, uri):
                self.uri = uri
                self.navigated.append(uri)

            def get_uri(self):
                return self.uri

            def get_title(self):
                return self.title

            def set_script_message_handler(self, name, callback):
                self.script_handlers = getattr(self, "script_handlers", {})
                self.script_handlers[name] = callback

            def can_go_back(self):
                return False

            def can_go_forward(self):
                return False

        class Window(BrowserTabsMixin):
            def __init__(self):
                self.browser_tab_view = Adw.TabView()
                self.profile = "Default"

            def _mark_tab_event_from_code(self):
                pass

            def builtin_profile_name(self):
                return self.profile

            def sync_browser_active_view(self):
                page = self.browser_tab_view.get_selected_page()
                self.web_view = page.get_child() if page is not None else None

            def on_web_uri_changed(self, _web_view, _pspec):
                pass

            def on_web_load_changed(self, _web_view, _load_event):
                pass

        info = backends.BackendInfo(
            backends.CEF2GTK, backends.CEF2GTK_LABEL, True)
        with mock.patch.object(backends, "select_backend", return_value=info), \
                mock.patch(
                    "webstudio.browser.cef2gtk.host.Cef2GtkHost",
                    FakeHost):
            window = Window()
            page = window.create_browser_tab(
                "https://example.test/", profile_name="Work")
            child = page.get_child()

        self.assertIsInstance(child, FakeHost)
        self.assertEqual(child.profile_name, "Work")
        self.assertEqual(child._ws_profile_name, "Work")
        self.assertEqual(child.navigated, ["https://example.test/"])
        self.assertIs(window.web_view, child)


if __name__ == "__main__":
    unittest.main()
