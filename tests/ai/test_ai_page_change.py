# -*- coding: utf-8 -*-
"""AI page-change detection for editor runs."""

import unittest
from types import SimpleNamespace

from isoxya.ai.runtime.page_token import PageToken

try:
    from isoxya.ui.ai.run import AIRunMixin
except Exception as exc:  # The page-token tests need the UI mixin only.
    AIRunMixin = None
    _AI_IMPORT_ERROR = str(exc)
else:
    _AI_IMPORT_ERROR = ""


class PageTokenTest(unittest.TestCase):
    def test_matching_fields_are_compared(self):
        token = PageToken(
            url="https://example.test", tab="tab-1", frame="main")
        self.assertTrue(token.matches(
            "https://example.test", "tab-1", "main"))
        self.assertFalse(token.matches("https://other.test", "tab-1", "main"))
        self.assertFalse(token.matches(
            "https://example.test", "tab-2", "main"))
        self.assertFalse(token.matches(
            "https://example.test", "tab-1", "checkout"))

    def test_empty_fields_are_wildcards(self):
        token = PageToken(url="https://example.test")
        self.assertTrue(token.matches("https://example.test", "any", "any"))


class _View:
    def __init__(self, url="https://example.test"):
        self.url = url
        self.loading = False
        self._ws_ai_tab_id = "tab-1"

    def get_uri(self):
        return self.url

    def is_loading(self):
        return self.loading


class _Page:
    def __init__(self, view):
        self.view = view

    def get_child(self):
        return self.view


class _TabView:
    def __init__(self, page):
        self.page = page

    def get_selected_page(self):
        return self.page

    def get_n_pages(self):
        return 1

    def get_nth_page(self, _index):
        return self.page


_HostBase = AIRunMixin if AIRunMixin is not None else object


class _Host(_HostBase):
    def __init__(self, page, frame=()):
        self.browser_tab_view = _TabView(page)
        self.active_driver = SimpleNamespace(_frame_path=list(frame))


@unittest.skipIf(AIRunMixin is None,
                 f"The UI mixin is unavailable: {_AI_IMPORT_ERROR}")
class PageChangeTest(unittest.TestCase):
    def _host(self, url="https://example.test", frame=()):
        view = _View(url)
        return _Host(_Page(view), frame=frame), view

    def test_a_user_page_change_is_reported_as_stale_state(self):
        host, view = self._host(frame=("main",))
        host._ai_start_page_guard("run-1")
        view.url = "https://other.test"
        message = host._ai_page_conflict("run-1")
        self.assertIn("page changed", message)
        # The AI's own navigation is accepted after the page is synced.
        host._ai_sync_run_page()
        self.assertEqual(host._ai_page_conflict("run-1"), "")

    def test_a_tab_change_is_reported(self):
        host, view = self._host()
        host._ai_start_page_guard("run-1")
        view._ws_ai_tab_id = "tab-2"
        self.assertIn("page changed", host._ai_page_conflict("run-1"))

    def test_a_frame_change_is_reported(self):
        host, _view = self._host(frame=("main",))
        host._ai_start_page_guard("run-1")
        host.active_driver._frame_path = ["main", "checkout"]
        self.assertIn("page changed", host._ai_page_conflict("run-1"))

    def test_a_loading_page_is_not_a_change_and_is_not_synced(self):
        host, view = self._host()
        host._ai_start_page_guard("run-1")
        view.loading = True
        view.url = "https://other.test"
        self.assertEqual(host._ai_page_conflict("run-1"), "")
        host._ai_sync_run_page()
        view.loading = False
        self.assertIn("page changed", host._ai_page_conflict("run-1"))

    def test_a_run_without_a_browser_has_no_page_conflict(self):
        host = _Host.__new__(_Host)
        host.browser_tab_view = None
        host._ai_start_page_guard("run-1")
        self.assertEqual(host._ai_page_conflict("run-1"), "")

    def test_a_different_run_does_not_see_the_previous_token(self):
        host, _view = self._host()
        host._ai_start_page_guard("run-1")
        self.assertEqual(host._ai_page_conflict("run-2"), "")

    def test_clearing_the_guard_stops_page_checks(self):
        host, view = self._host()
        host._ai_start_page_guard("run-1")
        host._ai_clear_page_guard("run-1")
        view.url = "https://other.test"
        self.assertEqual(host._ai_page_conflict("run-1"), "")


if __name__ == "__main__":
    unittest.main()
