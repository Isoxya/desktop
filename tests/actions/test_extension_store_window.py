# -*- coding: utf-8 -*-
"""The Browse view of the Extensions page.  Opt in with ISOXYA_GTK_TESTS=1."""

import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from tests.support import require_gtk
from tests.actions.test_extensions import section, write
from tests.graph.test_graph_view import _run_in_window, _spin


class FakeMessageDialog:
    """A MessageDialog stand-in that answers immediately."""

    answer = "cancel"

    def __init__(self, **_kwargs):
        self.response = None

    def add_response(self, _key, _label):
        pass

    def set_response_appearance(self, *_args):
        pass

    def set_default_response(self, _key):
        pass

    def set_close_response(self, _key):
        pass

    def connect(self, _signal, callback):
        self.response = callback

    def present(self):
        self.response(self, self.answer)


@unittest.skipUnless(os.environ.get("ISOXYA_GTK_TESTS") == "1",
                     "opt-in GTK test")
class ExtensionStoreWindowTest(unittest.TestCase):
    @require_gtk
    def test_browse_search_install_danger_and_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            _run_in_window(lambda window: self._checks(window, directory))

    @require_gtk
    def test_the_header_switcher_switches_between_installed_and_browse(self):
        with tempfile.TemporaryDirectory() as directory:
            _run_in_window(
                lambda window: self._switcher_checks(window, directory))

    def _switcher_checks(self, window, directory):
        from gi.repository import Gtk

        from isoxya.extensions.store import ExtensionStore
        from isoxya.ui.settings.pages.extensions import ExtensionsPage

        class FakeBrowse:
            def __init__(self):
                self.refreshes = 0
                self.page = Gtk.Box()

            def build_page(self):
                return self.page

            def refresh(self):
                self.refreshes += 1

        fake_browse = FakeBrowse()
        with mock.patch(
                "isoxya.ui.settings.pages.extensions.ExtensionStorePage",
                return_value=fake_browse):
            page = ExtensionsPage(window, None)
            page.store = ExtensionStore(
                os.path.join(directory, "installed"),
                os.path.join(directory, "state.json"))
            page.build_page()
            bar = page.build_bottom_bar()

        self.assertTrue(page.header_widget.has_css_class("view-switcher"))
        self.assertEqual(
            page.stack.get_visible_child_name(), page.PAGE_INSTALLED)
        self.assertTrue(bar.get_visible())

        page._view_buttons[page.PAGE_BROWSE].set_active(True)
        self.assertEqual(
            page.stack.get_visible_child_name(), page.PAGE_BROWSE)
        self.assertFalse(bar.get_visible())
        self.assertEqual(fake_browse.refreshes, 1)

        page._view_buttons[page.PAGE_INSTALLED].set_active(True)
        self.assertEqual(
            page.stack.get_visible_child_name(), page.PAGE_INSTALLED)
        self.assertTrue(bar.get_visible())

    def _checks(self, window, directory):
        from types import SimpleNamespace

        from isoxya.actions import registry
        from isoxya.extensions.catalog import Catalog, CatalogEntry
        from isoxya.extensions.store import ExtensionStore
        from isoxya.projects.core.local_subflows import local_record
        from isoxya.ui.settings.pages.extension_store import ExtensionStorePage

        safe_path = write(os.path.join(directory, "safe.isy"))
        danger_record = local_record(
            "Run", [{"name": "Run_Python_Code", "code": "x = 1"}], {})
        danger_path = write(
            os.path.join(directory, "danger.isy"),
            records=[danger_record],
            extension=section(
                id="danger", name="Danger Tools",
                actions=[{"id": "Run", "subflow": "Run"}]))
        sources = {
            "acme": safe_path,
            "danger": danger_path,
            "broken": os.path.join(directory, "broken.isy"),
        }

        def fake_download(entry, destination):
            if entry.id == "broken":
                raise OSError("download failed")
            shutil.copyfile(sources[entry.id], destination)

        entries = (
            CatalogEntry(
                id="acme", name="ACME Tools", version="1.2.0",
                author="Ann", description="Helpers.",
                download_url="https://example.com/acme.isy",
                sha256="a" * 64, size=1),
            CatalogEntry(
                id="danger", name="Danger Tools", version="1.0.0",
                author="Ann", description="Runs code.",
                download_url="https://example.com/danger.isy",
                sha256="b" * 64, size=1),
            CatalogEntry(
                id="unique", name="Unique Extension", version="2.0.0",
                author="Bob", description="Something else.",
                download_url="https://example.com/unique.isy",
                sha256="c" * 64, size=1),
            CatalogEntry(
                id="broken", name="Broken Download", version="1.0.0",
                author="Ann", description="Fails.",
                download_url="https://example.com/broken.isy",
                sha256="d" * 64, size=1),
        )
        catalog = Catalog(1, entries, updated_at=time.time())

        store = ExtensionStore(
            os.path.join(directory, "installed"),
            os.path.join(directory, "state.json"))
        self.addCleanup(
            lambda: [registry.unregister_extension(item)
                     for item in list(store.extensions)])
        page = ExtensionStorePage(
            window, None, store=store,
            catalog_fetcher=lambda: catalog,
            extension_downloader=fake_download)
        page.build_page()
        page.refresh()
        _spin(500)
        self.assertEqual(len(page._rows), 4)

        page.search_entry.set_text("danger")
        self.assertEqual(len(page._rows), 1)
        self.assertEqual(page._rows[0].get_title(), "Danger Tools")
        page.search_entry.set_text("")
        self.assertEqual(len(page._rows), 4)

        installed_page = mock.Mock()
        page.settings_window = SimpleNamespace(_extensions_page=installed_page)
        rebuild = mock.Mock()
        with mock.patch.object(window, "rebuild_list_box", rebuild):
            page._start_install(entries[0])
            _spin(700)
        self.assertIn("acme", store.extensions)
        self.assertIn("ACME Tools", [row.get_title() for row in page._rows])
        installed_page.refresh.assert_called_once()
        rebuild.assert_called_once()

        with mock.patch(
                "isoxya.ui.settings.pages.extension_store.Adw.MessageDialog",
                FakeMessageDialog):
            FakeMessageDialog.answer = "cancel"
            page._start_install(entries[1])
            _spin(700)
        self.assertNotIn("danger", store.extensions)

        with mock.patch(
                "isoxya.ui.settings.pages.extension_store.Adw.MessageDialog",
                FakeMessageDialog):
            FakeMessageDialog.answer = "install"
            page._start_install(entries[1])
            _spin(700)
        self.assertIn("danger", store.extensions)

        page._show_error = mock.Mock()
        page._start_install(entries[3])
        _spin(700)
        page._show_error.assert_called_once()
        self.assertNotIn("broken", store.extensions)


if __name__ == "__main__":
    unittest.main()
